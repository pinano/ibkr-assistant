import asyncio
import logging
from fastapi import APIRouter, Depends
from typing import List
from ib_async import ExecutionFilter

from src.api.auth import verify_key
from src.api.connection import get_ib
from src.api.helpers import normalize_ib_time
from src.models import OrderItem, TradeItem

logger = logging.getLogger("ibkr-api")

router = APIRouter()


def _num(v, default=0.0):
    """Coerce an ib_async 3.x trade field (Decimal | None) to float.

    3.x returns Decimal — or None for unset values — where 2.x returned
    plain floats; a bare float(None) would raise and 500 the endpoint.
    """
    try:
        return float(v) if v is not None else default
    except (TypeError, ValueError):
        return default


@router.get("/account/orders",
             response_model=List[OrderItem], dependencies=[Depends(verify_key)])
async def get_orders():
    client = await get_ib()
    trades = await client.reqAllOpenOrdersAsync()

    items = []
    for t in trades:
        items.append(OrderItem(
            orderId=t.order.orderId,
            symbol=t.contract.localSymbol or t.contract.symbol,
            action=t.order.action,
            totalQuantity=_num(t.order.totalQuantity),
            orderType=t.order.orderType,
            lmtPrice=t.order.lmtPrice if t.order.lmtPrice else None,
            auxPrice=t.order.auxPrice if t.order.auxPrice else None,
            status=t.orderStatus.status
        ))
    return items


@router.get("/account/trades",
             response_model=List[TradeItem], dependencies=[Depends(verify_key)])
async def get_trades():
    client = await get_ib()
    logger.info("Fetching executions from IBKR...")

    exec_filter = ExecutionFilter()
    fills = await client.reqExecutionsAsync(exec_filter)

    # Wait briefly for commission reports to be received and processed by the event loop
    await asyncio.sleep(0.2)

    logger.info(f"reqExecutionsAsync returned {len(fills)} fills")

    if not fills:
        fills = client.fills()
        if fills:
            logger.info(f"Falling back to client.fills(): {len(fills)} found")

    items = []
    seen_ids = set()

    for f in fills:
        eid = f.execution.execId
        if eid in seen_ids:
            continue
        seen_ids.add(eid)

        commission_val = None
        if getattr(f, 'commissionReport', None) is not None and f.commissionReport.execId == f.execution.execId:
            commission_val = _num(f.commissionReport.commissionAndFees, None)

        items.append(TradeItem(
            executionId=eid,
            symbol=f.contract.localSymbol or f.contract.symbol,
            time=normalize_ib_time(f.time),
            side=f.execution.side,
            shares=_num(f.execution.shares),
            price=_num(f.execution.price),
            orderId=f.execution.orderId,
            commission=commission_val
        ))

    items.sort(key=lambda x: x.time, reverse=True)
    logger.info(f"Returning {len(items)} unique trades")
    return items
