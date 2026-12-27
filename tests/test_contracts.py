"""
Offline tests for the IBKR qualification helpers in src.api.contracts.

Covers the contract-details fallback that rescues European single-stock
options: direct qualification via qualifyContractsAsync returns "No
security definition" for them (observed live on EUREX/MEFF, even for
listed contracts held in the portfolio), while reqContractDetailsAsync
resolves the full listing reliably.

Requires ib_async in the venv; skips gracefully when missing.
"""

import asyncio
import os
import tempfile
from types import SimpleNamespace

import pytest

pytest.importorskip("ib_async")

# src.api.contracts imports src.config / src.api.database, which require
# API_KEY and DB_URL even when only pure qualification helpers are
# exercised. Set them before that import chain (same pattern as
# test_api_routes.py).
os.environ.setdefault("API_KEY", "test-api-key-123")
_TMPDIR = tempfile.mkdtemp(prefix="ibkr-contracts-tests-")
os.environ.setdefault("DB_URL", f"sqlite:///{_TMPDIR}/test.db")

from ib_async import Option  # noqa: E402

from src.api.contracts import (  # noqa: E402
    _qualify_option_contract,
    _qualify_stock_underlying,
)


class SearchOnlyClient:
    """qualifyContractsAsync fails unless the contract carries a conId
    (mirroring the observed gateway behavior); reqContractDetailsAsync
    returns the full listing."""

    def __init__(self, details):
        self.details = details
        self.requested = []

    async def reqContractDetailsAsync(self, contract):
        return self.details

    async def reqMatchingSymbolsAsync(self, symbol):
        return []

    async def qualifyContractsAsync(self, contract):
        self.requested.append(contract)
        if contract.conId:
            return [contract]
        return []


def _listing(con_id, strike, right='P', multiplier='100',
             exchange='EUREX', currency='EUR'):
    contract = Option(symbol='RMS', lastTradeDateOrContractMonth='20270219',
                      strike=strike, right=right, exchange=exchange,
                      currency=currency, multiplier=multiplier)
    contract.conId = con_id
    return SimpleNamespace(contract=contract)


def test_contract_details_fallback_qualifies_by_con_id():
    client = SearchOnlyClient([_listing(555, 1020.0)])
    result = asyncio.run(_qualify_option_contract(
        client, 'RMS', '20270219', 1020, 'P', 'EUR', 'MONEP'))
    assert result[0].conId == 555
    # The final request must be the conId-based re-qualification.
    assert client.requested[-1].conId == 555


def test_contract_details_fallback_prefers_multiplier_100():
    client = SearchOnlyClient([
        _listing(111, 1020.0, multiplier='10', exchange='MONEP'),
        _listing(222, 1020.0, multiplier='100', exchange='EUREX'),
    ])
    result = asyncio.run(_qualify_option_contract(
        client, 'RMS', '20270219', 1020, 'P', 'EUR', 'SMART'))
    assert result[0].conId == 222


def test_contract_details_fallback_no_strike_match_returns_none():
    client = SearchOnlyClient([_listing(555, 1100.0)])
    result = asyncio.run(_qualify_option_contract(
        client, 'RMS', '20270219', 1020, 'P', 'EUR', 'MONEP'))
    assert result is None


def test_contract_details_fallback_prefers_matching_currency():
    client = SearchOnlyClient([
        _listing(333, 1020.0, currency='USD'),
        _listing(444, 1020.0, currency='EUR'),
    ])
    result = asyncio.run(_qualify_option_contract(
        client, 'RMS', '20270219', 1020, 'P', 'EUR', 'SMART'))
    assert result[0].conId == 444


class PrimaryExchangeOnlyClient:
    """SMART alone fails; qualifying with a primaryExchange hint works."""

    def __init__(self):
        self.primary_exchanges = []

    async def qualifyContractsAsync(self, contract):
        self.primary_exchanges.append(getattr(contract, 'primaryExchange', ''))
        if getattr(contract, 'primaryExchange', ''):
            return [SimpleNamespace(
                conId=7, symbol=contract.symbol, secType='STK',
                exchange='SMART', currency=contract.currency,
                localSymbol=contract.symbol)]
        return []


def test_stock_underlying_falls_back_to_exchange_hint():
    client = PrimaryExchangeOnlyClient()
    underlying = asyncio.run(
        _qualify_stock_underlying(client, 'ITX', 'EUR', 'BM'))
    assert underlying.conId == 7
    # SMART first, then the dot-suffix stock code as the hint.
    assert client.primary_exchanges == ['', 'BM']


def test_stock_underlying_smart_first_without_hint():
    class SmartOkClient:
        def __init__(self):
            self.primary_exchanges = []

        async def qualifyContractsAsync(self, contract):
            self.primary_exchanges.append(getattr(contract, 'primaryExchange', ''))
            return [SimpleNamespace(
                conId=9, symbol=contract.symbol, secType='STK',
                exchange='SMART', currency=contract.currency,
                localSymbol=contract.symbol)]

    client = SmartOkClient()
    underlying = asyncio.run(_qualify_stock_underlying(client, 'SAN', 'EUR', ''))
    assert underlying.conId == 9
    # A single SMART attempt, no primaryExchange ever set.
    assert client.primary_exchanges == ['']


class AlwaysRaisingClient:
    """Every gateway call fails with the same exception, mirroring a
    dropped socket or restarting gateway."""

    def __init__(self, exc):
        self.exc = exc

    async def qualifyContractsAsync(self, contract):
        raise self.exc

    async def reqMatchingSymbolsAsync(self, symbol):
        raise self.exc

    async def reqContractDetailsAsync(self, contract):
        raise self.exc


def test_qualify_reraises_connection_error():
    client = AlwaysRaisingClient(ConnectionError("socket down"))
    with pytest.raises(ConnectionError):
        asyncio.run(_qualify_option_contract(
            client, 'RMS', '20270219', 1020, 'P', 'EUR', 'MONEP'))


def test_qualify_reraises_timeout():
    client = AlwaysRaisingClient(asyncio.TimeoutError())
    with pytest.raises(asyncio.TimeoutError):
        asyncio.run(_qualify_option_contract(
            client, 'RMS', '20270219', 1020, 'P', 'EUR', 'MONEP'))


def test_qualify_returns_none_on_plain_error():
    client = AlwaysRaisingClient(ValueError("no security definition"))
    result = asyncio.run(_qualify_option_contract(
        client, 'RMS', '20270219', 1020, 'P', 'EUR', 'MONEP'))
    assert result is None
