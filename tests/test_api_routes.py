"""
Offline tests for the FastAPI route handlers (src/api/routes/*.py).

The rest of the suite exercises pure business logic; these tests cover the
HTTP surface with a mocked IBKR client and a throwaway SQLite database, so
no Docker, gateway, MariaDB or network is required.

Requires fastapi, ib_async, sqlalchemy and httpx in the venv.
On hosts without them the whole module skips gracefully so the rest of
the suite still runs (e.g. the twin ib2 checkout before its venv update).
"""

import os
import tempfile
from datetime import datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("ib_async")
pytest.importorskip("httpx")

# Environment must exist before src.config / src.api.database are imported.
os.environ.setdefault("API_KEY", "test-api-key-123")
_TMPDIR = tempfile.mkdtemp(prefix="ibkr-api-tests-")
os.environ.setdefault("DB_URL", f"sqlite:///{_TMPDIR}/test.db")

from fastapi.testclient import TestClient  # noqa: E402

from src.api import app  # noqa: E402
from src.api.database import SessionLocal  # noqa: E402
from src.api.routes.options import (  # noqa: E402
    aggregate_portfolio_greeks,
    select_expiry_warnings,
)
from src.models import MarketCache, OptionSnapshot  # noqa: E402

AUTH = {"X-API-Key": "test-api-key-123"}
WRONG_AUTH = {"X-API-Key": "not-the-key"}


class FakeIB:
    """Minimal stand-in for ib_async.IB covering the calls routes make.

    Live market-data methods raise on purpose: the tests below exercise the
    DB-cache paths, and reaching the gateway from them means the cache logic
    broke.
    """

    def __init__(self):
        self.account_values = []
        self._positions = []
        self.managed_accounts = ["U123"]
        self.pnl_result = []
        self.order_list = []
        self.fill_list = []
        self.contract_details = []
        self.last_details_request = None
        self.wrapper = SimpleNamespace(pnlKey2ReqId={("U123", ""): 1})

    def _no_live_data(self, *args, **kwargs):
        raise AssertionError("live IBKR path reached in an offline test")

    # -- account.py ----------------------------------------------------
    def accountValues(self):
        return self.account_values

    def managedAccounts(self):
        return self.managed_accounts

    def reqPnL(self, account_id):
        pass

    def pnl(self):
        return self.pnl_result

    def positions(self):
        return self._positions

    # -- orders.py -------------------------------------------------------
    async def reqAllOpenOrdersAsync(self):
        return self.order_list

    async def reqExecutionsAsync(self, execution_filter=None):
        return self.fill_list

    def fills(self):
        return list(self.fill_list)

    # -- search.py -------------------------------------------------------
    async def reqContractDetailsAsync(self, contract):
        self.last_details_request = contract
        return self.contract_details

    # -- market.py / options.py ------------------------------------------
    reqMarketDataType = _no_live_data
    reqMktData = _no_live_data
    cancelMktData = _no_live_data
    reqTickersAsync = _no_live_data

    async def qualifyContractsAsync(self, contract):
        # Qualification is resolution, not market data: STK contracts
        # qualify so underlying-qualification code paths can be exercised.
        if getattr(contract, 'secType', 'STK') == 'STK':
            return [SimpleNamespace(
                conId=1, symbol=contract.symbol, secType='STK',
                exchange='SMART', currency=contract.currency,
                localSymbol=contract.symbol)]
        return []

    async def reqSecDefOptParamsAsync(self, symbol, exchange, secType, conId):
        return [SimpleNamespace(
            exchange='SMART', underlyingConId=conId, tradingClass=symbol,
            multiplier='100', expirations=['20270219'],
            strikes=[90.0, 100.0, 110.0])]


def _av(tag, value, currency="BASE"):
    """AccountValue-like row for accountValues()."""
    return SimpleNamespace(tag=tag, currency=currency, value=value)


@pytest.fixture
def client():
    return TestClient(app)


# ---------------------------------------------------------------------------
# Public surface: health + the docs-disabled security regression
# ---------------------------------------------------------------------------

def test_health_is_public(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_interactive_docs_disabled(client):
    assert client.get("/docs").status_code == 404
    assert client.get("/redoc").status_code == 404
    assert client.get("/openapi.json").status_code == 404


def test_auth_gate(client):
    assert client.get("/account/summary").status_code == 403
    assert client.get("/account/summary", headers=WRONG_AUTH).status_code == 403


# ---------------------------------------------------------------------------
# /account/summary — safe_float must absorb malformed IBKR values
# ---------------------------------------------------------------------------

def _happy_account_values():
    return [
        _av("NetLiquidation", "1000.00", "USD"),
        _av("NetLiquidationByCurrency", "1000.00"),
        _av("FullAvailableMargin", "900.00"),
        _av("Cushion", "0.5"),
        _av("BuyingPower", "2000.00"),
        _av("ExcessLiquidity", "1500.00"),
        _av("MaintMarginReq", "500.00"),
        _av("EquityWithLoanValue", "1100.00"),
        _av("TotalCashBalance", "800.00"),
        _av("UnrealizedPnL", "10.00"),
        _av("RealizedPnL", "5.00"),
        _av("StockMarketValue", "600.00"),
        _av("CashBalance", "100.00", "EUR"),
        _av("CashBalance", "200.00", "USD"),
    ]


def test_summary_happy_path(client, monkeypatch):
    fake = FakeIB()
    fake.account_values = _happy_account_values()
    fake.pnl_result = [SimpleNamespace(account="U123", dailyPnL=12.5, realizedPnL=1.5)]
    monkeypatch.setattr("src.api.routes.account.get_ib", _fake_get_ib(fake))

    r = client.get("/account/summary", headers=AUTH)
    assert r.status_code == 200
    body = r.json()
    assert body["NetLiquidation"] == 1000.00
    assert body["DailyPnL"] == 12.5
    assert body["EUR"] == 100.00
    assert body["USD"] == 200.00


def test_summary_survives_garbage_values(client, monkeypatch):
    """Empty/non-numeric tags must become 0.0, not an unhandled 500."""
    fake = FakeIB()
    fake.account_values = [
        _av("NetLiquidationByCurrency", ""),
        _av("CashBalance", "", "EUR"),
    ]
    monkeypatch.setattr("src.api.routes.account.get_ib", _fake_get_ib(fake))

    r = client.get("/account/summary", headers=AUTH)
    assert r.status_code == 200
    body = r.json()
    assert body["NetLiquidation"] == 0.0
    assert body["EUR"] == 0.0


# ---------------------------------------------------------------------------
# /account/positions — symbol/prefix mapping
# ---------------------------------------------------------------------------

def test_positions_maps_european_option_underlying(client, monkeypatch):
    stk_contract = SimpleNamespace(
        localSymbol="AAPL", symbol="AAPL", secType="STK", conId=1,
        currency="USD", exchange="NASDAQ", lastTradeDateOrContractMonth="",
        strike=0.0, right="")
    opt_contract = SimpleNamespace(
        localSymbol="MC FCEU  20260220", symbol="FCEU", secType="OPT", conId=2,
        currency="EUR", exchange="MONEP", lastTradeDateOrContractMonth="20260220",
        strike=1900.0, right="C")
    fake = FakeIB()
    fake._positions = [
        SimpleNamespace(contract=stk_contract, position=100, avgCost=150.0),
        SimpleNamespace(contract=opt_contract, position=2, avgCost=12.5),
    ]
    monkeypatch.setattr("src.api.routes.account.get_ib", _fake_get_ib(fake))

    r = client.get("/account/positions", headers=AUTH)
    assert r.status_code == 200
    items = r.json()
    assert len(items) == 2
    opt = next(i for i in items if i["secType"] == "OPT")
    assert opt["underlying"].startswith("EPA:") or opt["underlying"].startswith("MC:")
    assert opt["strike"] == 1900.0


# ---------------------------------------------------------------------------
# /account/orders + /account/trades — dedup by execution id
# ---------------------------------------------------------------------------

def _fill(exec_id):
    return SimpleNamespace(
        execution=SimpleNamespace(execId=exec_id, side="BUY", shares=10,
                                  price=100.0, orderId=7),
        contract=SimpleNamespace(localSymbol="AAPL", symbol="AAPL"),
        commissionReport=None,
        time=datetime(2026, 12, 21, 10, 0, 0))


def test_trades_dedup_by_execution_id(client, monkeypatch):
    fake = FakeIB()
    fake.fill_list = [_fill("0001"), _fill("0001"), _fill("0002")]
    monkeypatch.setattr("src.api.routes.orders.get_ib", _fake_get_ib(fake))

    r = client.get("/account/trades", headers=AUTH)
    assert r.status_code == 200
    trades = r.json()
    assert len(trades) == 2
    assert {t["executionId"] for t in trades} == {"0001", "0002"}


def test_trades_decimal_fields_and_commission(client, monkeypatch):
    # ib_async 3.x reports Decimal quantities/prices; commissionAndFees
    # replaces the old commission field and must survive Decimal -> float.
    fill = _fill("0003")
    fill.execution.shares = Decimal("10")
    fill.execution.price = Decimal("100.5")
    fill.commissionReport = SimpleNamespace(execId="0003",
                                            commissionAndFees=Decimal("1.25"))
    fake = FakeIB()
    fake.fill_list = [fill]
    monkeypatch.setattr("src.api.routes.orders.get_ib", _fake_get_ib(fake))

    r = client.get("/account/trades", headers=AUTH)
    assert r.status_code == 200
    trade = r.json()[0]
    assert trade["shares"] == 10.0
    assert trade["price"] == 100.5
    assert trade["commission"] == 1.25


def test_trades_none_decimal_fields_do_not_500(client, monkeypatch):
    # Unset 3.x fields arrive as None; the endpoint must degrade to 0.0
    # instead of raising inside pydantic validation.
    fill = _fill("0004")
    fill.execution.shares = None
    fill.execution.price = None
    fill.commissionReport = SimpleNamespace(execId="0004",
                                            commissionAndFees=None)
    fake = FakeIB()
    fake.fill_list = [fill]
    monkeypatch.setattr("src.api.routes.orders.get_ib", _fake_get_ib(fake))

    r = client.get("/account/trades", headers=AUTH)
    assert r.status_code == 200
    trade = r.json()[0]
    assert trade["shares"] == 0.0
    assert trade["price"] == 0.0
    assert trade["commission"] is None


def test_safe_float_rejects_nonfinite():
    # 'Infinity' passes float() and isNaN misses it; a bare Infinity in the
    # JSON body breaks strict clients, so safe_float must use isfinite.
    from src.api.routes.account import safe_float
    assert safe_float("Infinity") == 0.0
    assert safe_float(float("inf")) == 0.0
    assert safe_float(float("-inf")) == 0.0
    assert safe_float("NaN") == 0.0
    assert safe_float(None) == 0.0
    assert safe_float(Decimal("1.25")) == 1.25
    assert safe_float("-5") == -5.0


def test_orders_empty(client, monkeypatch):
    fake = FakeIB()
    fake.order_list = []
    monkeypatch.setattr("src.api.routes.orders.get_ib", _fake_get_ib(fake))

    r = client.get("/account/orders", headers=AUTH)
    assert r.status_code == 200
    assert r.json() == []


# ---------------------------------------------------------------------------
# /market/snapshot — fresh DB cache is served without touching the gateway
# ---------------------------------------------------------------------------

def test_market_snapshot_serves_fresh_cache(client, monkeypatch):
    monkeypatch.setattr("src.api.routes.market.get_ib", _fake_get_ib(FakeIB()))
    with SessionLocal() as db:
        db.add(MarketCache(symbol="AAPL", price=337.5, bid=337.4,
                           ask=337.6, updated_at=datetime.now()))
        db.commit()

    r = client.get("/market/snapshot/AAPL", headers=AUTH)
    assert r.status_code == 200
    assert r.json()["price"] == 337.5


# ---------------------------------------------------------------------------
# /option/greeks — DB snapshot served with the market closed, no gateway call
# ---------------------------------------------------------------------------

def test_option_greeks_serves_db_snapshot(client, monkeypatch):
    monkeypatch.setattr("src.api.routes.options._is_market_open",
                        lambda *a, **k: False)
    monkeypatch.setattr("src.api.routes.options.get_ib", _fake_get_ib(FakeIB()))
    with SessionLocal() as db:
        db.add(OptionSnapshot(
            symbol="AAPL 20261219 300 C", conId=12345,
            delta=0.5, gamma=0.02, theta=-0.1, vega=0.3, implied_vol=0.25,
            underlying_price=337.0, volume=0, open_interest=0,
            updated_at=datetime.now()))
        db.commit()

    r = client.get("/option/greeks", params={
        "underlying": "AAPL", "expiry": "20261219",
        "strike": 300, "right": "C"}, headers=AUTH)
    assert r.status_code == 200
    body = r.json()
    assert body["delta"] == 0.5
    assert body["implied_vol"] == 0.25
    assert body["last_date"] is None      # row has no trade stamp
    assert body["cache_date"] is not None  # row's own write time is exposed


def test_option_greeks_serves_fresh_cache_for_con_id(client, monkeypatch):
    """Bot calls always pass conId: the cache policy must apply to them too."""
    monkeypatch.setattr("src.api.routes.options._is_market_open",
                        lambda *a, **k: True)
    monkeypatch.setattr("src.api.routes.options.get_ib", _fake_get_ib(FakeIB()))
    with SessionLocal() as db:
        db.add(OptionSnapshot(
            symbol="AAPL 20261219 400 C", conId=23456,
            delta=0.5, gamma=0.02, theta=-0.1, vega=0.3, implied_vol=0.25,
            underlying_price=337.0, volume=0, open_interest=0,
            updated_at=datetime.now()))
        db.commit()

    r = client.get("/option/greeks", params={
        "underlying": "AAPL", "expiry": "20261219",
        "strike": 400, "right": "C", "conId": 23456}, headers=AUTH)
    assert r.status_code == 200
    body = r.json()
    assert body["delta"] == 0.5
    assert body["implied_vol"] == 0.25
    assert body["cache_date"] is not None


def test_option_greeks_invalid_right_returns_400(client):
    """Validation errors must surface as 400, not 500 (snap is bound early)."""
    r = client.get("/option/greeks", params={
        "underlying": "AAPL", "expiry": "20261219",
        "strike": 300, "right": "X"}, headers=AUTH)
    assert r.status_code == 400


def test_option_greeks_force_refresh_falls_back_to_stale_cache(client, monkeypatch):
    """Live fetch fails with force_refresh=true: serve the stale snapshot."""
    monkeypatch.setattr("src.api.routes.options._is_market_open",
                        lambda *a, **k: True)
    monkeypatch.setattr("src.api.routes.options.get_ib", _fake_get_ib(FakeIB()))
    with SessionLocal() as db:
        db.add(OptionSnapshot(
            symbol="AAPL 20261219 450 C", conId=34567,
            delta=0.5, gamma=0.02, theta=-0.1, vega=0.3, implied_vol=0.25,
            underlying_price=337.0, volume=0, open_interest=0,
            updated_at=datetime.now() - timedelta(hours=2)))
        db.commit()

    r = client.get("/option/greeks", params={
        "underlying": "AAPL", "expiry": "20261219",
        "strike": 450, "right": "C", "conId": 34567,
        "force_refresh": "true"}, headers=AUTH)
    assert r.status_code == 200
    body = r.json()
    assert body["delta"] == 0.5


# ---------------------------------------------------------------------------
# /contract/search
# ---------------------------------------------------------------------------

def test_contract_search(client, monkeypatch):
    fake = FakeIB()
    fake.contract_details = [SimpleNamespace(
        contract=SimpleNamespace(conId=1, symbol="AAPL", secType="STK",
                                 exchange="NASDAQ", currency="USD",
                                 localSymbol="AAPL"),
        longName="Apple Inc", secIdList=[])]
    monkeypatch.setattr("src.api.routes.search.get_ib", _fake_get_ib(fake))

    r = client.get("/contract/search", params={"symbol": "AAPL"}, headers=AUTH)
    assert r.status_code == 200
    items = r.json()
    assert len(items) == 1
    assert items[0]["longName"] == "Apple Inc"
    assert items[0]["isin"] is None


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _fake_get_ib(fake):
    async def _get_ib():
        return fake
    return _get_ib


def test_contract_search_resolves_colon_prefix(client, monkeypatch):
    fake = FakeIB()
    fake.contract_details = [SimpleNamespace(
        contract=SimpleNamespace(conId=1254605, symbol='RMS', secType='STK',
                                 exchange='SMART', currency='EUR',
                                 localSymbol='RMS'),
        longName='Hermes International', secIdList=[])]
    monkeypatch.setattr("src.api.routes.search.get_ib", _fake_get_ib(fake))

    r = client.get("/contract/search", params={"symbol": "EPA:RMS"}, headers=AUTH)
    assert r.status_code == 200
    assert fake.last_details_request.symbol == "RMS"
    assert fake.last_details_request.exchange == "SMART"
    assert fake.last_details_request.currency == "EUR"
    assert r.json()[0]["longName"] == "Hermes International"


def test_option_chain_qualifies_underlying(client, monkeypatch):
    """Regression: the chain endpoint must work end-to-end after the
    SMART-first underlying refactor (no stray references left behind)."""
    fake = FakeIB()
    monkeypatch.setattr("src.api.routes.options.get_ib", _fake_get_ib(fake))

    r = client.get("/options/chain/AAPL", headers=AUTH)
    assert r.status_code == 200
    items = r.json()
    assert len(items) == 1
    assert items[0]["underlyingConId"] == 1
    assert items[0]["expirations"] == ["20270219"]
    assert items[0]["strikes"] == [90.0, 100.0, 110.0]


# ---------------------------------------------------------------------------
# /options/portfolio-greeks + /options/expiry-warnings
# ---------------------------------------------------------------------------

def _opt_contract(con_id, local_symbol, qty, expiry, strike, right):
    return SimpleNamespace(
        contract=SimpleNamespace(
            secType="OPT", conId=con_id, localSymbol=local_symbol,
            symbol=local_symbol.split(" ")[0],
            lastTradeDateOrContractMonth=expiry, strike=strike, right=right,
            currency="USD", exchange="SMART"),
        position=qty, avgCost=1.0)


def _dte_date(days_ahead):
    return (datetime.now() + timedelta(days=days_ahead)).strftime("%Y%m%d")


def test_aggregate_portfolio_greeks_signs():
    """Short positions must flip greek signs (short put -> positive delta)."""
    positions = [
        {"conId": 1, "secType": "OPT", "symbol": "AAA 20270115 100 C",
         "qty": 2, "underlying": "AAA"},
        {"conId": 2, "secType": "OPT", "symbol": "BBB 20270219 90 P",
         "qty": -1, "underlying": "BBB"},
        {"conId": 3, "secType": "OPT", "symbol": "CCC 20270319 80 C",
         "qty": 5, "underlying": "CCC"},
    ]
    snaps = {
        1: {"delta": 0.5, "gamma": 0.02, "theta": -1.0, "vega": 0.3},
        2: {"delta": -0.2, "gamma": 0.01, "theta": -0.5, "vega": 0.2},
    }

    result = aggregate_portfolio_greeks(positions, snaps)

    assert result["options_without_data"] == ["CCC 20270319 80 C"]
    assert result["totals"]["delta"] == pytest.approx(1.2)
    assert result["totals"]["gamma"] == pytest.approx(0.03)
    assert result["totals"]["theta"] == pytest.approx(-1.5)
    assert result["totals"]["vega"] == pytest.approx(0.4)
    by = {g["underlying"]: g for g in result["by_underlying"]}
    assert by["AAA"]["contracts"] == 2
    assert by["BBB"]["contracts"] == -1
    assert by["BBB"]["delta"] == pytest.approx(0.2)


def test_aggregate_portfolio_greeks_empty():
    result = aggregate_portfolio_greeks([], {})
    assert result["by_underlying"] == []
    assert result["totals"]["delta"] == 0.0
    assert result["options_without_data"] == []


def test_portfolio_greeks_endpoint(client, monkeypatch):
    """Positions without a cached snapshot land in options_without_data."""
    fake = FakeIB()
    fake._positions = [
        _opt_contract(910001, "PORTA 20270115 100 C", 2, "20270115", 100.0, "C"),
        _opt_contract(910002, "PORTB 20270219 90 P", -1, "20270219", 90.0, "P"),
        # European localSymbols start with the right ("C HMI  20270115 1400 M");
        # grouping must use contract.symbol, not the localSymbol prefix.
        SimpleNamespace(
            contract=SimpleNamespace(
                secType="OPT", conId=910003, localSymbol="C HMI  20270115 1400 M",
                symbol="RMS", lastTradeDateOrContractMonth="20270115",
                strike=1400.0, right="C", currency="EUR", exchange="EUREX"),
            position=-1, avgCost=10.0),
    ]
    monkeypatch.setattr("src.api.routes.options.get_ib", _fake_get_ib(fake))
    with SessionLocal() as db:
        db.add(OptionSnapshot(symbol="PORTA 20270115 100 C", conId=910001,
                              delta=0.5, gamma=0.02, theta=-1.0, vega=0.3,
                              updated_at=datetime.now()))
        db.commit()

    r = client.get("/options/portfolio-greeks", headers=AUTH)
    assert r.status_code == 200
    body = r.json()
    assert body["totals"]["delta"] == pytest.approx(1.0)
    assert body["options_without_data"] == ["C HMI  20270115 1400 M", "PORTB 20270219 90 P"]
    assert [g["underlying"] for g in body["by_underlying"]] == ["PORTA"]


def test_portfolio_greeks_groups_europeans_by_contract_symbol(client, monkeypatch):
    """EU options with C/P-prefixed localSymbols must not group as "C"/"P"."""
    fake = FakeIB()
    fake._positions = [
        SimpleNamespace(
            contract=SimpleNamespace(
                secType="OPT", conId=910004, localSymbol="C HMI  20270115 1400 M",
                symbol="RMS", lastTradeDateOrContractMonth="20270115",
                strike=1400.0, right="C", currency="EUR", exchange="EUREX"),
            position=-1, avgCost=10.0),
    ]
    monkeypatch.setattr("src.api.routes.options.get_ib", _fake_get_ib(fake))
    with SessionLocal() as db:
        db.add(OptionSnapshot(symbol="RMS 20270115 C 1400", conId=910004,
                              delta=0.2, updated_at=datetime.now()))
        db.commit()

    r = client.get("/options/portfolio-greeks", headers=AUTH)
    assert r.status_code == 200
    body = r.json()
    assert [g["underlying"] for g in body["by_underlying"]] == ["RMS"]
    assert body["by_underlying"][0]["contracts"] == -1
    assert body["totals"]["delta"] == pytest.approx(-0.2)  # short call -> negative delta
    assert body["options_without_data"] == []


def test_select_expiry_warnings_due_and_pin():
    """T-7/3/1 land in due; pin needs spot within threshold AND DTE <= 5."""
    today = datetime(2027, 1, 10).date()
    positions = [
        {"conId": 1, "symbol": "A 20270117 100 C", "qty": -4,
         "expiry": (today + timedelta(days=7)).strftime("%Y%m%d"),
         "strike": 100.0, "right": "C"},
        {"conId": 2, "symbol": "B 20270219 90 P", "qty": -1,
         "expiry": (today + timedelta(days=10)).strftime("%Y%m%d"),
         "strike": 90.0, "right": "P"},
        {"conId": 3, "symbol": "C 20270113 100 P", "qty": -2,
         "expiry": (today + timedelta(days=3)).strftime("%Y%m%d"),
         "strike": 100.0, "right": "P"},
        {"conId": 4, "symbol": "D 20270111 50 C", "qty": -1,
         "expiry": (today + timedelta(days=1)).strftime("%Y%m%d"),
         "strike": 50.0, "right": "C"},
        {"conId": 5, "symbol": "E bad", "qty": -1,
         "expiry": "garbage", "strike": 10.0, "right": "C"},
        {"conId": 6, "symbol": "F long", "qty": 3,
         "expiry": (today + timedelta(days=3)).strftime("%Y%m%d"),
         "strike": 40.0, "right": "C"},
    ]
    # conId 1 is 0.5% from the strike but 7 DTE -> outside the pin window.
    prices = {1: 100.5, 3: 100.2}

    due, pin = select_expiry_warnings(positions, prices, today)

    assert [e["dte"] for e in due] == [1, 3, 7]
    assert [e["symbol"] for e in pin] == ["C 20270113 100 P"]
    assert pin[0]["distance_pct"] == pytest.approx((100.2 - 100.0) / 100.2)
    assert pin[0]["underlying_price"] == pytest.approx(100.2)


def test_select_expiry_warnings_skips_past_and_invalid():
    today = datetime(2027, 1, 10).date()
    positions = [
        {"conId": 1, "symbol": "PAST 20260101 10 C", "qty": -1,
         "expiry": "20260101", "strike": 10.0, "right": "C"},
        {"conId": 2, "symbol": "BAD 00000000 0 C", "qty": -1,
         "expiry": "20270230", "strike": 10.0, "right": "C"},  # Feb 30
    ]
    due, pin = select_expiry_warnings(positions, {}, today)
    assert due == []
    assert pin == []


def test_expiry_warnings_endpoint(client, monkeypatch):
    fake = FakeIB()
    exp = _dte_date(3)
    fake._positions = [
        _opt_contract(920001, f"PORTE {exp} 100 C", -4, exp, 100.0, "C"),
        _opt_contract(920002, "PORTF 20270219 90 P", -1, "20270219", 90.0, "P"),
    ]
    monkeypatch.setattr("src.api.routes.options.get_ib", _fake_get_ib(fake))
    with SessionLocal() as db:
        db.add(OptionSnapshot(symbol=f"PORTE {exp} 100 C", conId=920001,
                              delta=0.9, underlying_price=100.2,
                              updated_at=datetime.now()))
        db.commit()

    r = client.get("/options/expiry-warnings", params={"days": "3"}, headers=AUTH)
    assert r.status_code == 200
    body = r.json()
    assert len(body["due"]) == 1
    assert body["due"][0]["dte"] == 3
    assert body["due"][0]["strike"] == 100.0
    assert len(body["pin_risk"]) == 1
    assert body["pin_risk"][0]["distance_pct"] == pytest.approx((100.2 - 100.0) / 100.2)


def test_expiry_warnings_bad_days_param(client, monkeypatch):
    fake = FakeIB()
    monkeypatch.setattr("src.api.routes.options.get_ib", _fake_get_ib(fake))
    r = client.get("/options/expiry-warnings", params={"days": "abc"}, headers=AUTH)
    assert r.status_code == 400


# ---------------------------------------------------------------------------
# normalize_cboe_last_trade_time — CBOE reports ET; the stack uses naive local
# ---------------------------------------------------------------------------

def test_cboe_time_naive_eastern_converts_to_local_tz(monkeypatch):
    from src.api.helpers import normalize_cboe_last_trade_time
    from src.config import settings
    monkeypatch.setattr(settings, "TZ", "Europe/Madrid")
    # 6h offset in both DST regimes (EST/CET and EDT/CEST)
    assert normalize_cboe_last_trade_time("2026-12-22 09:45:00") == "2026-12-22 15:45:00"
    assert normalize_cboe_last_trade_time("2026-07-15 09:45:00") == "2026-07-15 15:45:00"


def test_cboe_time_aware_input_converts_from_its_offset(monkeypatch):
    from src.api.helpers import normalize_cboe_last_trade_time
    from src.config import settings
    monkeypatch.setattr(settings, "TZ", "Europe/Madrid")
    assert normalize_cboe_last_trade_time("2026-12-22 09:45:00+05:00") == "2026-12-22 05:45:00"


def test_cboe_time_unparseable_or_empty_returns_raw():
    from src.api.helpers import normalize_cboe_last_trade_time
    assert normalize_cboe_last_trade_time("not-a-date") == "not-a-date"
    assert normalize_cboe_last_trade_time("") == ""
    assert normalize_cboe_last_trade_time(None) is None
