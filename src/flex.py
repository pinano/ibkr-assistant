# flex.py
import os
import ssl
import time
import smtplib
import re
import requests
import xml.etree.ElementTree as ET
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from ibflex import client as ibflex_client
from src.config import settings

# Monkey patch deprecated legacy endpoints in ibflex library
ibflex_client.REQUEST_URL = 'https://ndcdyn.interactivebrokers.com/AccountManagement/FlexWebService/SendRequest'
ibflex_client.STMT_URL = 'https://gdcdyn.interactivebrokers.com/AccountManagement/FlexWebService/GetStatement'


def sortchildrenby(parent, attr_1, attr_2=None):
    if attr_2 is None:
        parent[:] = sorted(parent, key=lambda child: child.get(attr_1) or " ")
    else:
        parent[:] = sorted(
            parent,
            key=lambda child: (
                child.get(attr_1) or " ",
                child.get(attr_2) or " "))


def fmt_num(val, precision=2):
    try:
        f = float(val)
        # European format: dot groups thousands, comma is the decimal separator
        return ('{:,.' + str(precision) + 'f}').format(round(f,
                                                            precision)).replace('.', '@').replace(',', '.').replace('@', ',')
    except (ValueError, TypeError):
        return val


def format_currency(currency_code: str, val: float, precision: int = 2) -> str:
    if val is None:
        return "—"
    if not currency_code:
        return fmt_num(val, precision)
    symbols = {
        "USD": "$",
        "EUR": "€",
        "GBP": "£",
        "JPY": "¥",
        "CAD": "C$",
        "AUD": "A$",
        "CHF": "CHF",
        "SEK": "kr",
    }
    symbol = symbols.get(currency_code.upper(), currency_code)
    # Sign goes before the symbol: -$0.70 reads better than $-0.70
    sign = "-" if val < 0 else ""
    formatted_val = fmt_num(abs(val), precision)
    if len(symbol) == 1 or symbol == "kr":
        return f"{sign}{symbol}{formatted_val}"
    else:
        return f"{symbol} {sign}{formatted_val}"


def parse_dividend_description(description: str, total_amount: float):
    # Match the rate and currency
    # e.g., "CASH DIVIDEND USD 1.452 PER SHARE"
    rate_match = re.search(r"DIVIDEND\s+([A-Z]{3})\s+([0-9.]+)\s+PER\s+SHARE", description, re.IGNORECASE)
    
    currency = None
    rate = None
    qty = None
    concept = "Dividend"
    
    if rate_match:
        currency = rate_match.group(1).upper()
        rate = float(rate_match.group(2))
        if rate > 0:
            qty = round(total_amount / rate, 4)
            # If it is close to an integer, round to int
            if abs(qty - round(qty)) < 1e-4:
                qty = int(round(qty))
    
    # Extract concept: usually the text in the last set of parentheses
    # e.g., "(Ordinary Dividend)"
    concept_match = re.search(r"\(([^)]+)\)\s*$", description)
    if concept_match:
        concept = concept_match.group(1).strip()
    else:
        # Clean description by removing prefix ticker/ISIN if possible
        # e.g. "HSY(US4278661081) CASH DIVIDEND" -> "CASH DIVIDEND"
        cleaned_desc = re.sub(r"^[A-Z0-9.\s]+\([^)]+\)\s*", "", description, flags=re.IGNORECASE)
        if cleaned_desc.strip():
            concept = cleaned_desc.strip()
        else:
            concept = description.strip()
            
    return qty, rate, concept


def archive_path(local_date):
    """Return the expected local archive path for a Flex report date (YYYYMMDD)."""
    dirname = os.path.dirname(__file__)
    return os.path.join(dirname, f'../flex_queries/{local_date}.xml')


def available_archives(directory, limit=5):
    """Return the most recent archived Flex Query XML filenames (newest first)."""
    try:
        files = [f for f in os.listdir(directory) if f.endswith('.xml')]
    except OSError:
        return []
    files.sort(reverse=True)
    return files[:limit]


def build_flex_params(token, query_id, from_date=None, to_date=None):
    """Build SendRequest query params, with optional fd/td date-range override.

    IBKR Flex Web Service v3: fd/td (YYYYMMDD) must be sent together and
    override the date range defined in the query template.
    """
    params = {"v": "3", "t": token, "q": str(query_id)}
    if from_date and to_date:
        params["fd"] = from_date
        params["td"] = to_date
    return params


def download_flex(token, query_id, from_date=None, to_date=None):
    """Two-step Flex Web Service download (SendRequest + GetStatement polling)
    with an optional date-range override (fd/td, YYYYMMDD)."""
    response = requests.get(
        ibflex_client.REQUEST_URL,
        params=build_flex_params(token, query_id, from_date, to_date),
        headers={"user-agent": "Java"},
        timeout=30,
    )
    stmt_access = ibflex_client.parse_stmt_response(response)
    if isinstance(stmt_access, ibflex_client.StatementError):
        raise ibflex_client.ResponseCodeError(
            stmt_access.ErrorCode,
            stmt_access.ErrorMessage,
        )

    # Poll GetStatement until the report is ready (5s / 10s backoff)
    status = 0
    while status is not True:
        time.sleep(status)
        response = requests.get(
            stmt_access.Url or ibflex_client.STMT_URL,
            params={"v": "3", "t": token, "q": stmt_access.ReferenceCode},
            headers={"user-agent": "Java"},
            timeout=30,
        )
        status = ibflex_client.check_statement_response(response)
    return response.content


class FlexReporter:
    @staticmethod
    def run_report(token=None, query_id=None,
                   local_date=None, report_type="Daily"):
        token = token or settings.IB_FLEX_TOKEN
        query_id = query_id or settings.IB_FLEX_DAILY_QUERY_ID

        html = []  # String builder — replaces print() + sys.stdout redirect
        telegram_msgs = []
        dividend_msg = ""
        has_dividends = False

        try:
            # 1. Fetch Data
            from_archive = False
            if local_date:
                # Serve from the local archive when available; otherwise
                # download the report for that date from the Flex Web Service
                file_path = archive_path(local_date)
                if os.path.exists(file_path):
                    from_archive = True
                    try:
                        with open(file_path, 'rb') as f:
                            response = f.read()
                        html.append(
                            f"<!-- Loaded archived report: {local_date}.xml -->")

                        try:
                            tree = ET.ElementTree(ET.fromstring(response))
                            root = tree.getroot()
                        except Exception as e:
                            return f"Error parsing local XML: {e}", None, None, [], None

                    except Exception as e:
                        return f"Error reading local file {local_date}.xml: {e}", None, None, [], None
                else:
                    try:
                        response = download_flex(
                            token, query_id,
                            from_date=local_date, to_date=local_date)
                        html.append(
                            f"<!-- Downloaded report for {local_date} from Flex Web Service -->")
                        tree = ET.ElementTree(ET.fromstring(response))
                        root = tree.getroot()
                    except Exception as e:
                        archives = available_archives(os.path.dirname(file_path))
                        hint = f" Available archives: {', '.join(archives)}." if archives else ""
                        return f"Error downloading Flex Query for {local_date}: {e}. {hint}", None, None, [], None
            else:
                try:
                    response = ibflex_client.download(token, query_id)
                    tree = ET.ElementTree(ET.fromstring(response))
                    root = tree.getroot()
                except Exception as e:
                    return f"Error downloading/parsing Flex Query: {e}", None, None, [], None

            # 2. Archiving (only when downloaded — scheduled runs and /flex <date>)
            archive_status = "Skipped (read from archive)"
            if not from_archive:
                try:
                    archive_dir = '/app/flex_queries'
                    os.makedirs(archive_dir, exist_ok=True)

                    flex_stmt = root.find('.//FlexStatement')
                    f_date = flex_stmt.get('fromDate')
                    suffix = "-monthly" if report_type == "Monthly" else ""
                    arch_filename = f"{f_date.replace('-', '')}{suffix}.xml"
                    full_path = os.path.join(archive_dir, arch_filename)

                    with open(full_path, 'w') as f:
                        f.write(response.decode('utf-8')
                                if isinstance(response, bytes) else response)
                    archive_status = f"Saved: {arch_filename}"
                except Exception as e:
                    archive_status = f"Failed: {e}"
                    html.append(f"<!-- Archiving failed: {e} -->")
            else:
                archive_status = f"Read from: {local_date}.xml"

            # 3. Report Logic

            # Date range
            fromDate = root.find('.//FlexStatement').get('fromDate')
            toDate = root.find('.//FlexStatement').get('toDate')

            dateRangeHTML = fromDate + ' to ' + toDate if fromDate != toDate else fromDate

            f_clean = fromDate.replace('-', '')
            t_clean = toDate.replace('-', '')
            dateRangeSubject = f_clean + ' to ' + t_clean if f_clean != t_clean else f_clean

            html.append('<h1>' + dateRangeHTML + ': Cash Transactions Report</h1>')

            # CashReport
            summary_msg = "💰 <b>Cash Report</b>\n"
            html.append('<h2>Cash Report</h2>')
            html.append('<table> <thead> <tr>')
            html.append('<td>cur</td> <td>startCash</td> <td>endCash</td> <td>endSettledCash</td> <td>deposits</td> '
                        '<td>w/drawals</td> <td>purchases</td> <td>sales</td> <td>divs</td> <td>inLieu</td> <td>whTax</td> '
                        '<td>brkrInt.</td> <td>commiss.</td> <td>transTax</td> <td>fxGainLoss</td></tr> </thead> <tbody>')

            idx = 0
            for cashReport in root.iter('CashReportCurrency'):
                if cashReport.get('currency') == 'SEK':
                    continue
                idx += 1
                c = cashReport.get
                is_base = c('currency') == 'BASE_SUMMARY'
                cur_display = '<b>BASE</b>' if is_base else c('currency')
                cur_telegram = 'BASE' if is_base else c('currency')

                html.append(f'<tr class="{"even" if idx % 2 else "odd"}">')
                html.append(f'<td class="c">{cur_display}</td>')
                html.append(f'<td class="r">{fmt_num(c("startingCash"))}</td>')
                html.append(f'<td class="r">{fmt_num(c("endingCash"))}</td>')
                html.append(f'<td class="r">{fmt_num(c("endingSettledCash"))}</td>')
                html.append(f'<td class="r">{fmt_num(c("deposits"))}</td>')
                html.append(f'<td class="r">{fmt_num(c("withdrawals"))}</td>')
                html.append(f'<td class="r">{fmt_num(c("netTradesPurchases"))}</td>')
                html.append(f'<td class="r">{fmt_num(c("netTradesSales"))}</td>')
                html.append(f'<td class="r">{fmt_num(c("dividends"))}</td>')
                html.append(f'<td class="r">{fmt_num(c("paymentInLieu"))}</td>')
                html.append(f'<td class="r">{fmt_num(c("withholdingTax"))}</td>')
                html.append(f'<td class="r">{fmt_num(c("brokerInterest"))}</td>')
                html.append(f'<td class="r">{fmt_num(c("commissions"))}</td>')
                html.append(f'<td class="r">{fmt_num(c("transactionTax"))}</td>')
                html.append(f'<td class="r">{fmt_num(c("fxTranslationGainLoss"))}</td>')
                html.append('</tr>')
                summary_msg += f"• <b>{cur_telegram}</b>: <code>{fmt_num(c('endingCash'))}</code>\n"
            html.append('</tbody></table>')
            telegram_msgs.append(summary_msg)

            # CashTransactions
            html.append('<h2>Cash Transactions</h2>')
            html.append('<table> <thead> <tr><td>tckr</td> <td>date</td> <td>cur</td> <td>fxRate</td> <td>amount</td> <td>type</td> <td>description</td> <td>exchg</td></tr> </thead> <tbody>')
            cash_txs = list(root.iter('CashTransaction'))
            sortchildrenby(cash_txs, 'dateTime', 'symbol')
            dividends_data = []
            for i, attrs in enumerate(cash_txs):
                a = attrs.get
                if a('type') == 'Dividends':
                    has_dividends = True
                    symbol = a('symbol')
                    currency = a('currency')
                    amount = float(a('amount') or 0.0)
                    description = a('description')
                    
                    qty, rate, concept = parse_dividend_description(description, amount)
                    qty_rounded = int(round(qty)) if qty is not None else None
                    dividends_data.append({
                        "symbol": symbol,
                        "qty": fmt_num(qty_rounded, 0) if qty_rounded is not None else "—",
                        "rate": format_currency(currency, rate, 4) if rate is not None else "—",
                        "amount": format_currency(currency, amount, 2),
                        "concept": concept
                    })

                cls = 'red' if float(a('amount') or 0) < 0 else 'green'
                html.append(f'<tr class="{"even" if i % 2 else "odd"}">')
                html.append(f'<td class="r">{a("symbol")}</td><td class="c">{a("dateTime").split(";", 1)[0]}</td><td class="c">{a("currency")}</td>')
                html.append(f'<td>{fmt_num(a("fxRateToBase"), 7)}</td>')
                html.append(f'<td class="r {cls}">{fmt_num(a("amount"), 4)}</td><td class="c">{a("type")}</td>')
                html.append(f'<td>{a("description").replace(a("symbol"), "").strip()}</td><td class="r">{a("listingExchange")}</td>')
                html.append('</tr>')
            html.append('</tbody></table>')
            if has_dividends:
                telegram_msgs.append({
                    "type": "dividends",
                    "title": "💸 Dividends Received",
                    "data": dividends_data
                })

            # TransactionTaxes
            html.append('<h2>Transaction Taxes</h2>')
            html.append('<table> <thead> <tr><td>tckr</td> <td>date</td> <td>cur</td> <td>fxRate</td> <td>tckr desc.</td> <td>taxAmt</td> <td>description</td> <td>exchg</td></tr> </thead> <tbody>')
            taxes = list(root.iter('TransactionTax'))
            sortchildrenby(taxes, 'date')
            for i, a in enumerate(taxes):
                html.append(f'<tr class="{"even" if i % 2 else "odd"}">')
                html.append(f'<td>{a.get("symbol")}</td><td>{a.get("date")}</td><td>{a.get("currency")}</td><td>{fmt_num(a.get("fxRateToBase"), 7)}</td>')
                html.append(f'<td>{a.get("description")}</td><td>{fmt_num(a.get("taxAmount"), 5)}</td><td>{a.get("taxDescription")}</td>')
                html.append(f'<td class="r">{a.get("listingExchange")}</td></tr>')
            html.append('</tbody></table>')

            # ChangeInDividendAccruals
            html.append('<h2>Change in Dividend Accruals</h2>')
            html.append('<table> <thead> <tr><td>tckr</td> <td>exdate</td> <td>paydate</td> <td>cur</td> <td>qty</td> <td>gRate</td> <td>gAmt</td> <td>tax</td> <td>taxPct</td> <td>nAmt</td> <td>description</td> <td>exchg</td></tr> </thead> <tbody>')
            accruals = list(root.iter('ChangeInDividendAccrual'))
            sortchildrenby(accruals, 'payDate', 'symbol')
            for a in accruals:
                at = a.get
                net = float(at('netAmount') or 0)
                cls = 'red' if net < 0 else 'green'
                tax = float(at('tax') or 0)
                qty = float(at('quantity') or 1)
                grate = float(at('grossRate') or 1)
                taxpct = (tax * 100) / \
                    (qty * grate) if (qty * grate) != 0 else 0

                html.append(f'<tr class="{cls}">')
                html.append(f'<td class="r">{at("symbol").rjust(4)}</td><td>{at("exDate")}</td><td>{at("payDate")}</td><td>{at("currency")}</td>')
                html.append(f'<td class="r">{fmt_num(at("quantity"), 0).rjust(3)}</td><td class="r">{fmt_num(at("grossRate"), 3)}</td><td class="r">{fmt_num(at("grossAmount"), 3)}</td>')
                html.append(f'<td class="r">{fmt_num(at("tax"), 3)}</td><td class="r">{fmt_num(taxpct, 2)}%</td><td class="r">{fmt_num(at("netAmount"), 3)}</td>')
                html.append(f'<td>{at("description")}</td><td class="r">{at("listingExchange")}</td></tr>')
            html.append('</tbody></table>')

            # OpenDividendAccruals
            html.append('<h2>Open Dividend Accruals</h2>')
            html.append('<table> <thead> <tr><td>tckr</td> <td>exdate</td> <td>paydate</td> <td>cur</td> <td>qty</td> <td>gRate</td> <td>gAmt</td> <td>tax</td> <td>taxPct</td> <td>nAmt</td> <td>description</td> <td>exchg</td></tr> </thead> <tbody>')
            open_accruals = list(root.iter('OpenDividendAccrual'))
            sortchildrenby(open_accruals, 'payDate', 'symbol')
            for i, a in enumerate(open_accruals):
                at = a.get
                tax = float(at('tax') or 0)
                qty = float(at('quantity') or 1)
                grate = float(at('grossRate') or 1)
                taxpct = (tax * 100) / \
                    (qty * grate) if (qty * grate) != 0 else 0
                html.append(f'<tr class="{"even" if i % 2 else "odd"}">')
                html.append(f'<td class="r">{at("symbol").rjust(4)}</td><td>{at("exDate")}</td><td>{at("payDate")}</td><td>{at("currency")}</td>')
                html.append(f'<td class="r">{fmt_num(at("quantity"), 0).rjust(3)}</td><td class="r">{fmt_num(at("grossRate"), 3)}</td><td class="r">{fmt_num(at("grossAmount"), 3)}</td>')
                html.append(f'<td class="r">{fmt_num(at("tax"), 3)}</td><td class="r">{fmt_num(taxpct, 2)}%</td><td class="r">{fmt_num(at("netAmount"), 3)}</td>')
                html.append(f'<td>{at("description")}</td><td class="r">{at("listingExchange")}</td></tr>')
            html.append('</tbody></table>')

            # TierInterestDetails
            html.append('<h2>Interest Details</h2>')
            html.append('<table> <thead> <tr><td>date</td> <td>cur</td> <td>total</td> <td>fxRate</td> <td>rate</td> <td>amt</td> <td>description</td></tr> </thead> <tbody>')
            interest = list(root.iter('TierInterestDetail'))
            sortchildrenby(interest, 'valueDate', 'currency')
            for i, a in enumerate(interest):
                at = a.get
                html.append(f'<tr class="{"even" if i % 2 else "odd"}">')
                html.append(f'<td>{at("valueDate")}</td><td>{at("currency")}</td><td class="r">{fmt_num(at("totalPrincipal"))}</td>')
                html.append(f'<td>{fmt_num(at("fxRateToBase"), 7)}</td><td class="r">{fmt_num(at("rate"))}%</td><td>{fmt_num(at("totalInterest"))}</td><td>{at("interestType")}</td></tr>')
            html.append('</tbody></table>')

            # Trades
            html.append('<h2>Trades</h2>')
            html.append('<table> <thead> <tr><td>tckr</td> <td>date</td> <td>buySell</td> <td>cur</td> <td>fxRate</td> <td>qty</td> <td>price</td> <td>comm</td> <td>comCur</td> <td>netCash</td> <td>desc</td> <td>underl</td> <td>mult</td> <td>strike</td> <td>expiry</td> <td>p/c</td> <td>exchg</td> <td>listExch</td> <td>undExh</td></tr> </thead> <tbody>')
            trades = list(root.iter('Trade'))
            sortchildrenby(trades, 'tradeDate', 'symbol')
            for a in trades:
                at = a.get
                cls = 'green' if at('buySell') == 'SELL' else 'red'
                net = float(at('netCash') or 0)
                comm = float(at('ibCommission') or 0)
                qty = float(at('quantity') or 1)
                u_price = -1 * (net - comm) / qty if qty != 0 else 0

                html.append(f'<tr class="{cls}">')
                html.append(f'<td class="r">{at("symbol")}</td><td>{at("tradeDate")}</td><td class="c">{at("buySell")}</td><td>{at("currency")}</td>')
                html.append(f'<td>{fmt_num(at("fxRateToBase"), 7)}</td><td class="r">{fmt_num(at("quantity"))}</td><td class="r">{fmt_num(u_price, 4)}</td>')
                html.append(f'<td class="r">{fmt_num(-1 * comm, 8)}</td><td class="c">{at("ibCommissionCurrency")}</td><td class="r">{fmt_num(at("netCash"), 8)}</td>')
                html.append(f'<td>{at("description")}</td><td class="r">{at("underlyingSymbol")}</td><td class="r">{fmt_num(at("multiplier"))}</td>')
                html.append(f'<td class="r">{fmt_num(at("strike"), 2) if at("strike") else ""}</td><td>{at("expiry")}</td><td class="c">{at("putCall")}</td>')
                html.append(f'<td class="c">{at("exchange")}</td><td class="c">{at("listingExchange")}</td><td class="c">{at("underlyingListingExchange")}</td></tr>')
            html.append('</tbody></table>')

            # ConversionRates
            html.append('<h2>Conversion Rates</h2>')
            html.append('<table> <thead> <tr><td>date</td> <td>from</td> <td>rate</td> <td>to</td> <td>rate</td></tr> </thead> <tbody>')
            rates = list(root.iter('ConversionRate'))
            sortchildrenby(rates, 'reportDate', 'fromCurrency')
            idx = 0
            for a in rates:
                at = a.get
                if at('fromCurrency') not in ['USD', 'GBP']:
                    continue
                idx += 1
                rate = float(at('rate') or 1)
                inv = 1 / rate if rate != 0 else 0
                html.append(f'<tr class="{"even" if idx % 2 else "odd"}">')
                html.append(f'<td>{at("reportDate")}</td><td>{at("fromCurrency")}EUR</td><td>{fmt_num(rate, 7)}</td>')
                html.append(f'<td>EUR{at("fromCurrency")}</td><td>{fmt_num(inv, 10)}</td></tr>')
            html.append('</tbody></table>')

        except Exception as e:
            return f"Error generating report: {e}", None, None, [], None

        html_content = '\n'.join(html)
        return html_content, dateRangeHTML, dateRangeSubject, telegram_msgs, archive_status

    @staticmethod
    def send_email(html_content, subject):
        if not settings.EMAIL_SMTP_USER:
            return "SMTP settings missing"

        msg = MIMEMultipart('alternative')
        msg['From'] = settings.EMAIL_SENDER
        msg['To'] = settings.EMAIL_RECIPIENT
        msg['Subject'] = subject

        style = """
        <style>
            @import url(https://fonts.googleapis.com/css?family=Roboto+Condensed);
            * { font-family: Roboto Condensed, monospace; color: black; }
            table, th, td { border: 1px solid Silver; border-collapse: collapse; font-size: 11px; }
            thead td { font-weight: bold; color:white; background-color: black; text-align: center; }
            td { padding: 2px 4px; }
            tr.red td, td.red { color: #C53929; }
            tr.green td, td.green { color: #0B8043; }
            tr.even { background-color: #E8F0FE; }
            .r { text-align: right; } .c { text-align: center; }
        </style>
        """
        full_html = f"<html><head>{style}</head><body>{html_content}</body></html>"
        msg.attach(MIMEText(full_html, 'html'))

        try:
            ssl_context = ssl.create_default_context()
            server = smtplib.SMTP(
                settings.EMAIL_SMTP_SERVER,
                settings.EMAIL_SMTP_PORT,
                timeout=30)
            server.starttls(context=ssl_context)
            server.login(
                settings.EMAIL_SMTP_USER,
                settings.EMAIL_SMTP_PASSWORD)
            server.sendmail(msg['From'], msg['To'], msg.as_string())
            server.quit()
            return "Email sent successfully"
        except Exception as e:
            return f"Failed to send email: {e}"
