import asyncio
import logging
from ib_async import Contract, Option

logger = logging.getLogger("ibkr-api")


async def _qualify_option_contract(
    client,
    ticker: str,
    expiry: str,
    strike: float,
    right: str,
    currency: str = "USD",
    exchange: str = "SMART"
):
    """
    Attempt to qualify an option contract using multiple strategies:
    1. Exact match with provided currency.
    2. Exact match with alternative currencies (USD, EUR, GBP, CHF).
    3. Dynamic symbol search (reqMatchingSymbols) to find correct exchange/currency.

    Returns:
        List of qualified contracts (or empty/None if failed).
    """
    # 1. Try with provided currency (default or parsed)
    contract = Option(
        ticker,
        expiry,
        strike,
        right,
        exchange,
        currency=currency)

    qualified = None  # Initialize to prevent UnboundLocalError if try block raises
    first_error = None
    try:
        qualified = await client.qualifyContractsAsync(contract)
        if qualified and qualified[0]:
            return qualified
    except Exception as e:
        first_error = e
        logger.warning(f"Option qualification failed for {ticker} ({currency}): {e}")

    # 1b. Retry with multiplier='100' if initial failed (resolves ambiguity for EU options)
    if not qualified or not qualified[0]:
        try:
            contract_100 = Option(
                ticker,
                expiry,
                strike,
                right,
                exchange,
                currency=currency,
                multiplier='100'
            )
            qualified = await client.qualifyContractsAsync(contract_100)
            if qualified and qualified[0]:
                logger.info(f"Qualified option {ticker} via multiplier='100'")
                return qualified
        except Exception as e:
            first_error = first_error or e
            logger.warning(f"Option qualification with multiplier='100' failed for {ticker}: {e}")

    # 2. Try alternative currencies in parallel
    alt_currencies = [
        c for c in ['USD', 'EUR', 'GBP', 'CHF']
        if c != currency
    ]

    tasks = []
    for alt in alt_currencies:
        c = Option(
            ticker,
            expiry,
            strike,
            right,
            'SMART',
            currency=alt)
        tasks.append(client.qualifyContractsAsync(c))

    if tasks:
        results = await asyncio.gather(*tasks, return_exceptions=True)
        for res in results:
            if isinstance(res, list) and res and res[0]:
                logger.info(f"Qualified option {ticker} via fallback currency={res[0].currency}")
                return res

    # 3. Dynamic Fallback: Search for the underlying symbol
    logger.info(f"Performing dynamic symbol search for {ticker}...")
    try:
        descriptions = await client.reqMatchingSymbolsAsync(ticker)

        best_match = None
        for d in descriptions:
            if d.contract.secType == 'STK' and d.contract.symbol == ticker:
                best_match = d.contract
                break

        if best_match:
            logger.info(f"Found match: {best_match.symbol} on {best_match.primaryExchange or best_match.exchange} ({best_match.currency})")
            c = Option(
                ticker,
                expiry,
                strike,
                right,
                'SMART',
                currency=best_match.currency)
            q = await client.qualifyContractsAsync(c)
            if q and q[0]:
                return q
    except Exception as e:
        logger.warning(f"Dynamic lookup failed for {ticker}: {e}")

    # 4. Contract-details search fallback. Direct qualification via
    #    qualifyContractsAsync returns "No security definition" for
    #    European single-stock options (EUREX/MEFF), even for listed
    #    contracts held in the portfolio, while the contract-details
    #    search resolves them reliably. Match strike/right locally and
    #    re-qualify by conId. Multiplier 100 (EUREX standard) is
    #    preferred when both a 10x and a 100x class list the strike.
    try:
        details = await client.reqContractDetailsAsync(
            Option(ticker, expiry, right=right, currency=currency))
        matches = [d for d in details
                   if d.contract.right.upper() == right.upper()
                   and float(d.contract.strike) == float(strike)]
        matches.sort(key=lambda d: (
            0 if d.contract.currency == currency else 1,
            0 if d.contract.multiplier == "100" else 1))
        for d in matches:
            q = await client.qualifyContractsAsync(
                Option(conId=d.contract.conId))
            if q and q[0]:
                logger.info(
                    f"Qualified option {ticker} via contract-details search "
                    f"(conId={d.contract.conId}, {d.contract.exchange})")
                return q
    except Exception as e:
        logger.debug(f"Contract-details fallback failed for {ticker}: {e}")

    # Every strategy failed. If the root failure was connection-level (the
    # gateway restarting, a dropped socket), surface it instead of reporting
    # the contract as "not found" — callers can then tell a gateway outage
    # apart from a genuinely unknown contract.
    if isinstance(first_error, (ConnectionError, OSError, asyncio.TimeoutError)):
        raise first_error
    return None


async def _qualify_stock_underlying(
    client,
    ticker: str,
    currency: str,
    exchange_hint: str = ""
):
    """
    Qualify a stock underlying, SMART-first.

    Exchange codes are rejected inconsistently by IBKR when used as the
    stock's primaryExchange (option codes like MONEP/DTB always fail,
    stock codes like SBF fail for some tickers), while SMART + currency
    qualifies for every European market tested (Xetra, Euronext, BME,
    LSE). The optional exchange hint is only used as a last resort.

    Returns the qualified contract, or None when unresolvable.
    """
    contract = Contract(symbol=ticker, secType="STK",
                        exchange="SMART", currency=currency)
    qualified = await client.qualifyContractsAsync(contract)
    if qualified and qualified[0]:
        return qualified[0]

    if exchange_hint and exchange_hint != "SMART":
        retry = Contract(symbol=ticker, secType="STK",
                         exchange="SMART", currency=currency,
                         primaryExchange=exchange_hint)
        try:
            qualified = await client.qualifyContractsAsync(retry)
            if qualified and qualified[0]:
                return qualified[0]
        except Exception:
            pass

    return None
