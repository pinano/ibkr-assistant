import logging
from datetime import datetime

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from src.bot.charts import get_now
from src.bot.client import API_HEADERS, EMOJI_MAP, http_client_ctx
from src.bot.core import SessionLocal
from src.bot.rich import (
    block_heading,
    block_paragraph,
    notify_admins,
    notify_admins_rich,
    text_bold,
    text_code,
    text_concat,
    block_table,
    cell,
)
from src.bot.routers.flex import scheduled_flex_report
from src.config import settings
from src.models import CashBalance
from src.monitor import Monitor

logger = logging.getLogger(__name__)


async def check_and_archive(force_insert: bool = False):
    """
    Monitoring check that fetches current balances and detects cash changes.

    Args:
        force_insert: If True, always insert a record to DB (used for periodic snapshots).
                     If False, only insert when cash balance changes are detected.
    """
    log_suffix = " (forced DB insert)" if force_insert else ""
    logger.info(f"Running monitoring check{log_suffix}...")
    try:
        async with http_client_ctx() as client:
            # 1. Fetch Summary (includes NetLiquidation, TotalCashValue, and EUR/USD/GBP/CHF/SEK)
            r_sum = await client.get(
                f"{settings.WEB_SERVICE_URL}/account/summary",
                headers=API_HEADERS,
            )
            if r_sum.status_code != 200:
                logger.warning(f"Failed to fetch summary: {r_sum.status_code}")
                return

            summary = r_sum.json()

            # 2. DB Operations
            try:
                with SessionLocal() as session:
                    # Get previous cash balance for change detection.
                    # Order by id (insertion order) rather than date: the
                    # auto-increment PK is monotonic even if the clock
                    # steps backwards or two rows share a timestamp.
                    last_record = (
                        session.query(CashBalance)
                        .order_by(CashBalance.id.desc())
                        .first()
                    )

                    # Create new record (but don't add to session yet)
                    new_record = CashBalance(
                        nav=summary["NetLiquidation"],
                        stock=summary["StockMarketValue"],
                        pnl=summary["UnrealizedPnL"],
                        base=summary["TotalCashValue"],
                        eur=summary.get("EUR", 0.0),
                        usd=summary.get("USD", 0.0),
                        gbp=summary.get("GBP", 0.0),
                        chf=summary.get("CHF", 0.0),
                        sek=summary.get("SEK", 0.0),
                        cushion=summary["Cushion"],
                        buyingPower=summary["BuyingPower"],
                        excessLiq=summary["ExcessLiquidity"],
                        maintMargin=summary["FullMaintMargin"],
                    )

                    # Data-quality guard: a summary with zero NAV while the
                    # last record is non-zero means a transient API/gateway
                    # hiccup returned an empty summary. Skip entirely —
                    # inserting it would poison the NAV history permanently.
                    if (last_record is not None and last_record.nav
                            and float(new_record.nav or 0) == 0.0):
                        logger.warning(
                            "Skipping balance insert: summary returned NAV=0 "
                            "while last record has NAV=%s (transient API "
                            "hiccup?)", float(last_record.nav))
                        return

                    # Check for alerts using the previous record
                    alerts = []
                    cash_changed = False
                    if last_record:
                        for curr in ["eur", "usd", "gbp", "chf", "sek"]:
                            old_val = float(getattr(last_record, curr) or 0.0)
                            new_val = float(getattr(new_record, curr) or 0.0)

                            if new_val != old_val:
                                cash_changed = True
                                diff = new_val - old_val
                                sign = "+" if diff > 0 else "-"
                                abs_diff = abs(diff)
                                curr_upper = curr.upper()
                                emoji = EMOJI_MAP.get(curr_upper, "💰")

                                alert = (
                                    f"<code>{curr_upper} {emoji} {diff:+.4f}</code>\n"
                                    f"<code>{old_val:.4f} {sign} {abs_diff:.4f} = {new_val:.4f}</code>"
                                )
                                alerts.append(alert)

                    # Only insert to DB if:
                    # 1. Cash balance has changed, OR
                    # 2. force_insert is True (periodic snapshot)
                    should_insert = cash_changed or force_insert

                    if should_insert:
                        session.add(new_record)
                        session.commit()
                        if cash_changed:
                            logger.info(
                                "DB record inserted due to cash balance change"
                            )
                        else:
                            logger.info("DB record inserted (periodic snapshot)")
                    else:
                        logger.debug("No DB insert - no cash changes detected")

                    if alerts:
                        await notify_admins(
                            "💰 <b>Cash balance change:</b>\n" + "\n".join(alerts),
                            parse_mode="HTML",
                        )

            except Exception as e:
                logger.error(f"DB/Logic Error: {e}")

    except Exception as e:
        logger.error(f"Monitoring Job Error: {e}")


async def check_token_expiry():
    """Verify IBKR Flex Token expiry date and alert if expired or expiring soon."""
    if not settings.IB_FLEX_TOKEN_EXPIRY:
        return

    try:
        # Expected format: "2026-02-18, 05:34:27 EST"
        expiry_str = settings.IB_FLEX_TOKEN_EXPIRY.split(",")[0].strip()
        expiry_date = datetime.strptime(expiry_str, "%Y-%m-%d")
        days_left = (expiry_date - get_now().replace(tzinfo=None)).days

        if 0 <= days_left <= 10:
            blocks = [
                block_heading("⚠️ IBKR Flex Token Expiry Alert"),
                block_paragraph(
                    text_concat(
                        "Your token will expire in ",
                        text_bold(f"{days_left} days"),
                        " (",
                        text_code(expiry_str),
                        ").\nPlease generate a new one to avoid service interruption.",
                    )
                ),
            ]
            await notify_admins_rich(blocks)
        elif days_left < 0:
            blocks = [
                block_heading("❌ IBKR Flex Token EXPIRED"),
                block_paragraph(
                    text_concat(
                        "Your token expired on ",
                        text_code(expiry_str),
                        ". Flex reports will fail until a new token is provided.",
                    )
                ),
            ]
            await notify_admins_rich(blocks)
    except Exception as e:
        logger.error(f"Error checking token expiry: {e}")


def _expiry_label(entry: dict) -> str:
    """Readable option label: EU localSymbols ("C HMI  20270115 1400 M") are
    unreadable, so prefer underlying + strike + right."""
    underlying = entry.get("underlying")
    if underlying:
        return f"{underlying} {entry.get('strike'):g} {entry.get('right')}"
    return str(entry.get("symbol") or "").replace(" ", "")


async def check_option_expiries():
    """Daily check: warn about short options approaching expiry.

    Fires on the configured offsets (EXPIRY_ALERT_DAYS, default 7/3/1 days)
    with assignment reminders, and flags pin risk when the cached underlying
    spot sits close to the strike near expiry. Reads only the API
    (positions + snapshot cache); never touches the gateway directly.
    """
    logger.info("Checking option expiries...")
    try:
        async with http_client_ctx() as client:
            r = await client.get(
                f"{settings.WEB_SERVICE_URL}/options/expiry-warnings",
                params={"days": settings.EXPIRY_ALERT_DAYS},
                headers=API_HEADERS)
            r.raise_for_status()
            data = r.json()

            due = data.get("due") or []
            pin = data.get("pin_risk") or []
            if not due and not pin:
                return

            blocks = []
            if due:
                rows = [[
                    cell("Option", is_header=True),
                    cell("Qty", is_header=True, align="right"),
                    cell("Expires in", is_header=True, align="right"),
                ]]
                for e in due:
                    rows.append([
                        cell(_expiry_label(e)),
                        cell(f"{e['qty']:+.0f}", align="right"),
                        cell(f"{e['dte']} day(s)", align="right"),
                    ])
                blocks.append(block_heading("⏰ Short Options Expiring Soon"))
                blocks.append(block_table(rows, is_bordered=True, is_striped=True))

            if pin:
                rows = [[
                    cell("Option", is_header=True),
                    cell("Spot vs strike", is_header=True, align="right"),
                ]]
                for e in pin:
                    rows.append([
                        cell(_expiry_label(e)),
                        cell(f"{e['distance_pct'] * 100:.1f}%", align="right"),
                    ])
                blocks.append(block_heading("🏁 Pin Risk — spot near strike"))
                blocks.append(block_table(rows, is_bordered=True, is_striped=True))

            await notify_admins_rich(blocks)
    except Exception as e:
        logger.error(f"Error checking option expiries: {e}", exc_info=True)


def setup_scheduler(scheduler: AsyncIOScheduler, monitor: Monitor):
    """Configure all recurring cron and interval jobs on the scheduler."""
    # 1. Schedule: Tue,Wed,Thu,Fri,Sat for Flex Query Reports
    # Parse configured time (default 07:30)
    try:
        sh, sm = map(int, settings.IB_FLEX_SCHEDULE_TIME.split(":"))
    except ValueError:
        logger.error(
            f"Invalid IB_FLEX_SCHEDULE_TIME format: {settings.IB_FLEX_SCHEDULE_TIME}. Defaulting to 07:30"
        )
        sh, sm = 7, 30

    # Daily Flex Query: Tue,Wed,Thu,Fri,Sat
    scheduler.add_job(
        scheduled_flex_report,
        "cron",
        day_of_week="tue,wed,thu,fri,sat",
        hour=sh,
        minute=sm,
        args=[settings.IB_FLEX_DAILY_QUERY_ID, "Daily"],
    )

    # Monthly Flex Query: 1st of each month at 12:00
    scheduler.add_job(
        scheduled_flex_report,
        "cron",
        day="1",
        hour=12,
        minute=0,
        args=[settings.IB_FLEX_MONTHLY_QUERY_ID, "Monthly"],
    )

    # 2. Schedule: Daily check for token expiry at 09:00
    scheduler.add_job(check_token_expiry, "cron", hour=9, minute=0)

    # 2b. Daily check: short options approaching expiry (assignment + pin risk)
    scheduler.add_job(
        check_option_expiries,
        "cron",
        day_of_week="mon-fri",
        hour=9,
        minute=30,
    )

    # Calculate intervals in minutes
    check_interval_min = max(1, settings.CASH_DIFFERENCE_CHECK_INTERVAL // 60)
    db_insert_interval_min = max(1, settings.DB_INSERT_INTERVAL // 60)

    # 3. Schedule: Periodic DB snapshots (Fixed time, e.g. :00, :30)
    # We want these to happen EXACTLY at the interval marks
    snap_mins = (
        set(range(0, 60, db_insert_interval_min))
        if db_insert_interval_min < 60
        else {0}
    )
    snap_cron = ",".join(map(str, sorted(snap_mins)))

    scheduler.add_job(
        check_and_archive,
        "cron",
        day_of_week="mon-fri",
        hour="7-23",
        minute=snap_cron,
        args=[True],  # force_insert=True
        max_instances=1,
        id="periodic_db_snapshot",
    )

    # 4. Schedule: Cash change detection
    # Run at check intervals BUT skip minutes where a snapshot (forced insert)
    # creates a redundancy
    check_mins = (
        set(range(0, 60, check_interval_min))
        if check_interval_min < 60
        else {0}
    )
    effective_check_mins = check_mins - snap_mins

    check_cron = None
    if effective_check_mins:
        check_cron = ",".join(map(str, sorted(effective_check_mins)))
        scheduler.add_job(
            check_and_archive,  # force_insert defaults to False
            "cron",
            day_of_week="mon-fri",
            hour="7-23",
            minute=check_cron,
            max_instances=1,
            id="cash_change_check",
        )

    # 5. Schedule: Weekend cash control points (Sat, Sun at 12:00)
    scheduler.add_job(
        check_and_archive,
        "cron",
        day_of_week="sat,sun",
        hour=12,
        minute=0,
        args=[True],  # force_insert=True
        max_instances=1,
        id="weekend_cash_control",
    )

    # 6. Schedule: Alert Monitoring
    DELTA_ALERT_TIMES = [
        t.strip() for t in settings.DELTA_ALERT_TIMES.split(",") if t.strip()
    ]
    for idx, time_str in enumerate(DELTA_ALERT_TIMES):
        try:
            ah, am = map(int, time_str.split(":"))
            scheduler.add_job(
                monitor.check_alerts,
                "cron",
                day_of_week="mon-fri",
                hour=ah,
                minute=am,
                id=f"alert_monitoring_{idx}",
            )
        except ValueError:
            logger.error(f"Invalid alert time format: {time_str}")

    # 7. Schedule: Greeks Cache Refresh — two windows matching market sessions:
    #    EU options 09:00-17:45 CET and US options 15:00-21:45 CET (the US
    #    window starts 30 min before the US open; runs outside a session are
    #    skipped by the market filter in refresh_greeks_cache).
    #    The market filter is passed via kwargs: a lambda would hide the
    #    coroutine from APScheduler, which would run it in the thread pool
    #    and drop the returned coroutine (never awaited, no refresh).
    scheduler.add_job(
        monitor.refresh_greeks_cache,
        "cron",
        day_of_week="mon-fri",
        hour="9-17",
        minute="*/15",
        id="greeks_cache_refresh_eu",
        kwargs={"markets": "eu"},
    )
    scheduler.add_job(
        monitor.refresh_greeks_cache,
        "cron",
        day_of_week="mon-fri",
        hour="15-21",
        minute="*/15",
        id="greeks_cache_refresh_us",
        kwargs={"markets": "us"},
    )

    # 7b. Pre-alert refresh: 5 minutes before each delta alert, force a
    # cache refresh so alerts always read data at most ~5 minutes old.
    # The 22:30 alert is the main beneficiary: the regular US refresh
    # window ends at 21:45, but US options are still trading — refreshing
    # at 22:25 fetches them live instead of serving 21:45 snapshots.
    # EU options stay frozen (market closed; the API serves stale cache
    # when the live fetch is empty, never overwriting good data with
    # blanks).
    for idx, time_str in enumerate(DELTA_ALERT_TIMES):
        try:
            ah, am = map(int, time_str.split(":"))
            total = ah * 60 + am - 5
            if total < 0:
                # A pre-alert refresh just before midnight would land on the
                # previous day, but the mon-fri weekday filter cannot express
                # that shift. Skip it rather than run it ~24h late.
                logger.warning(
                    "Pre-alert refresh for %s wraps past midnight; not scheduled",
                    time_str,
                )
                continue
            scheduler.add_job(
                monitor.refresh_greeks_cache,
                "cron",
                day_of_week="mon-fri",
                hour=(total // 60) % 24,
                minute=total % 60,
                id=f"pre_alert_refresh_{idx}",
            )
        except ValueError:
            pass  # already logged when parsing alert times

    # 8. Schedule: DB Cleanup (Daily at 04:00)
    scheduler.add_job(
        monitor.prune_old_snapshots,
        "cron",
        hour=4,
        minute=0,
        id="db_cleanup_snapshots",
    )
    scheduler.add_job(
        monitor.prune_old_market_cache,
        "cron",
        hour=4,
        minute=5,
        id="db_cleanup_market_cache",
    )

    check_cron_log = (
        check_cron if effective_check_mins else "None (covered by snapshots)"
    )
    logger.info(
        f"Scheduler configured: Snapshots at mins={snap_cron}, Checks at mins={check_cron_log}, Weekend at 12:00"
    )
