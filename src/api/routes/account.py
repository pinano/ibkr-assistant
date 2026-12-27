import math
import asyncio
import logging
from fastapi import APIRouter, Depends
from typing import List

from src.api.auth import verify_key
from src.api.connection import get_ib
from src.models import AccountSummary, PositionItem, CurrencyItem
from src.parsing import EXCHANGE_PREFIXES

logger = logging.getLogger("ibkr-api")

router = APIRouter()


def safe_float(val, default=0.0):
    """Coerce an IBKR account value to float (AGENTS.md safe_float pattern).

    IBKR can return empty or non-numeric strings for some tags while the
    account snapshot is still loading; plain float() would raise and turn
    the whole endpoint into an unhandled 500. Returns `default` for
    None/NaN/±inf/garbage instead.
    """
    try:
        result = float(val)
    except (TypeError, ValueError):
        return default
    return result if math.isfinite(result) else default


@router.get("/health")
async def health_check():
    """Liveness probe endpoint."""
    return {"status": "ok"}


@router.get("/account/summary", response_model=AccountSummary,
             dependencies=[Depends(verify_key)])
async def get_summary():
    client = await get_ib()
    v = client.accountValues()

    def get_val(tag, currency=None, default="0", fallback_to_base=True):
        # IB Gateway 10.50+ prepends '$LEDGER-' to per-currency account value tags
        matches = [x for x in v if x.tag == tag]
        if not matches:
            matches = [x for x in v if x.tag == f"$LEDGER-{tag}"]
        if not matches:
            return default

        if currency:
            for m in matches:
                if m.currency == currency:
                    return m.value
            if not fallback_to_base:
                return default

        if fallback_to_base:
            for m in matches:
                if m.currency == 'BASE':
                    return m.value
            return matches[0].value

        return default

    net_liq_obj = next(
        (x for x in v if x.tag in ('NetLiquidation', '$LEDGER-NetLiquidation') and x.currency != 'BASE'),
        None)
    if not net_liq_obj:
        net_liq_obj = next((x for x in v if x.tag in ('NetLiquidation', '$LEDGER-NetLiquidation')), None)

    base_curr = net_liq_obj.currency if net_liq_obj else "Unknown"

    # Fetch Daily P&L using the pnl() function
    managed_accounts = client.managedAccounts()
    account_id = managed_accounts[0] if managed_accounts else ""
    daily_pnl = 0.0
    daily_realized = 0.0

    if account_id:
        try:
            wrapper = getattr(client, 'wrapper', None)
            pnl_keys = getattr(wrapper, 'pnlKey2ReqId', None) if wrapper else None
            if pnl_keys is None or (account_id, "") not in pnl_keys:
                client.reqPnL(account_id)
                await asyncio.sleep(0.5)
        except Exception as e:
            logger.debug(f"reqPnL subscription skipped or failed: {e}")

        try:
            pnl_result = client.pnl()
            pnl_data = None

            if isinstance(pnl_result, list):
                for p in pnl_result:
                    if hasattr(p, 'account') and p.account == account_id:
                        pnl_data = p
                        break
                if pnl_data is None and pnl_result:
                    pnl_data = pnl_result[0]
            elif isinstance(pnl_result, dict):
                pnl_data = pnl_result.get(account_id) or (
                    list(pnl_result.values())[0] if pnl_result else None)
            elif hasattr(pnl_result, 'dailyPnL'):
                pnl_data = pnl_result

            if pnl_data:
                if hasattr(pnl_data, 'dailyPnL') and pnl_data.dailyPnL is not None and not math.isnan(
                        pnl_data.dailyPnL):
                    daily_pnl = pnl_data.dailyPnL
                if hasattr(pnl_data, 'realizedPnL') and pnl_data.realizedPnL is not None and not math.isnan(
                        pnl_data.realizedPnL):
                    daily_realized = pnl_data.realizedPnL
        except Exception as e:
            logger.error(f"Error fetching PnL: {e}")
    else:
        daily_pnl = 0.0
        daily_realized = 0.0

    return AccountSummary(
        NetLiquidation=safe_float(get_val('NetLiquidationByCurrency', 'BASE')),
        AvailableMargin=safe_float(get_val('FullAvailableMargin', base_curr)),
        Cushion=safe_float(get_val('Cushion', '')),
        Currency=base_curr,
        BuyingPower=safe_float(get_val('BuyingPower', base_curr)),
        ExcessLiquidity=safe_float(get_val('ExcessLiquidity', base_curr)),
        FullMaintMargin=safe_float(get_val('MaintMarginReq', base_curr)),
        EquityWithLoanValue=safe_float(get_val('EquityWithLoanValue', base_curr)),
        TotalCashValue=safe_float(get_val('TotalCashBalance', 'BASE')),
        UnrealizedPnL=safe_float(get_val('UnrealizedPnL', 'BASE')),
        RealizedPnL=safe_float(get_val('RealizedPnL', 'BASE')),
        DailyPnL=daily_pnl,
        DailyRealizedPnL=daily_realized,
        StockMarketValue=safe_float(get_val('StockMarketValue', 'BASE')),
        EUR=safe_float(get_val('CashBalance', 'EUR', fallback_to_base=False)),
        USD=safe_float(get_val('CashBalance', 'USD', fallback_to_base=False)),
        GBP=safe_float(get_val('CashBalance', 'GBP', fallback_to_base=False)),
        CHF=safe_float(get_val('CashBalance', 'CHF', fallback_to_base=False)),
        SEK=safe_float(get_val('CashBalance', 'SEK', fallback_to_base=False))
    )


@router.get("/account/positions",
             response_model=List[PositionItem], dependencies=[Depends(verify_key)])
async def get_positions():
    client = await get_ib()
    items = []
    for p in client.positions():
        item = PositionItem(
            symbol=p.contract.localSymbol,
            # ib_async 3.x: position/avgCost are Decimal | None; safe_float
            # absorbs the None that would otherwise fail pydantic validation.
            qty=safe_float(p.position),
            cost=safe_float(p.avgCost),
            secType=p.contract.secType,
            conId=p.contract.conId
        )
        if p.contract.secType == 'OPT':
            item.expiry = p.contract.lastTradeDateOrContractMonth
            item.strike = p.contract.strike
            item.right = p.contract.right
            
            underlying = p.contract.symbol
            if p.contract.currency != 'USD':
                prefix = None
                for pref, (exch, curr) in EXCHANGE_PREFIXES.items():
                    if exch == p.contract.exchange and curr == p.contract.currency:
                        prefix = pref
                        break
                
                # Fallbacks for common exchanges if not exactly matching MONEP/MEFF/etc.
                if not prefix:
                    if p.contract.currency == 'EUR':
                        if p.contract.exchange in ('MONEP', 'SBF'):
                            prefix = 'EPA'
                        elif p.contract.exchange in ('MEFF', 'BM'):
                            prefix = 'MC'
                        elif p.contract.exchange in ('DTB', 'EUREX'):
                            prefix = 'ETR'
                        else:
                            prefix = 'EPA'  # general fallback for EUR options
                    elif p.contract.currency == 'GBP':
                        prefix = 'LON'
                    elif p.contract.currency == 'CHF':
                        prefix = 'SWX'
                
                if prefix:
                    underlying = f"{prefix}:{underlying}"
            
            item.underlying = underlying
        items.append(item)
    return items


@router.get("/account/currencies",
             response_model=List[CurrencyItem], dependencies=[Depends(verify_key)])
async def get_currencies():
    client = await get_ib()
    seen = set()
    items = []
    for v in client.accountValues():
        if v.tag in ('CashBalance', '$LEDGER-CashBalance') and v.currency != 'BASE' and v.currency not in seen:
            seen.add(v.currency)
            items.append(CurrencyItem(currency=v.currency, amount=safe_float(v.value)))
    return items
