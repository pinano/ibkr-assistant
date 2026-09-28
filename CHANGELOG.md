## v2026.09.28 (2026-09-28)

- Update instruction for next ib-gateway (33f067c)

## v2026.09.15 (2026-09-15)

- feat: add market data status tracking, nullable option metrics, and Black-Scholes fallback (72a051b)
- feat: implement smart option chain selection with trading class overrides and ranking heuristics (4d1cebe)
- fix: update option timestamp retrieval to prefer time attribute over lastTime (153452f)
- feat: add fallback_to_base parameter to get_val and disable automatic base currency fallback for account cash balances (38f174a)
- feat: allow API key authentication via query parameters in addition to headers (88abd6e)
- add option chain quotes endpoint, modularize bot package, and optimize performance (decc417)

## v2026.09.02 (2026-09-02)

- fix: add default TWOFA_TIMEOUT_ACTION to environment configuration template (f55a392)
- docs: add host daily gateway restart script and crontab documentation (8799e6a)
- chore: configure resource limits, log rotation, and dynamic gateway healthcheck (c8aa268)

## v2026.06.18 (2026-06-18)

- feat: add currency formatting utility and monkey patch legacy ibflex request endpoints (583636a)

## v2026.06.17 (2026-06-17)

- feat: add format_currency utility and update dividend reporting to use symbolic currency formatting and rounded quantities (0acd391)

## v2026.06.16.2 (2026-06-16)

- chore: parameterize Docker image names and enable building for ibkr-bot service (089b350)

## v2026.06.16.1 (2026-06-16)

- chore: update project dependencies in requirements.txt (881934e)

## v2026.06.16 (2026-06-16)

- feat: add admin notifications for scheduled Flex Report retry attempts and errors (78329d2)
- feat: upgrade dividend reports to tabular format with descriptive parsing and add API connection error notifications (85d3479)
- fix: add execution ID validation to commission reporting and introduce delay for data synchronization (b61e0ac)
- feat: add optional commission field to TradeItem and display in bot trade summary (45c1423)

## v2026.06.15.3 (2026-06-15)

- feat: integrate contract metadata into market quotes and simplify UI for contract searches (45ecadf)

## v2026.06.15.2 (2026-06-15)

- feat: update rebuild command to use cache and add rebuild-clean for fresh builds (ce2e07a)

## v2026.06.15.1 (2026-06-15)

- refactor: centralize delta string formatting logic in option results display (e1b5865)

## v2026.06.15 (2026-06-15)

- refactor: simplify low theoretical value warning logic by integrating directly into option markers (f6b6aac)
- refactor: migrate delta reports from rich table blocks to plain text messages and standardize option formatting (bb3d6dc)
- feat: move expiry column to dedicated UI field in bot and monitor outputs (05d9b9c)
- refactor: consolidate underlying, strike, and expiry into a single option string for cleaner delta alert formatting (dd8ac7b)
- refactor: simplify quote command output using plain markdown and optimize contract table layout (927ccd7)
- refactor: simplify time value formatting and transition cash balance alerts to HTML-formatted text notifications (211ce57)
- feat: add dynamic sorting and inline keyboard controls to the delta report dashboard (ae41665)

## v2026.06.14.3 (2026-06-14)

- fix: serialize custom blocks structure to Rich HTML strings inside send_rich_message and edit_message_to_rich to comply with Telegram InputRichMessage API schema (714731e)

## v2026.06.14.2 (2026-06-14)

- fix: add explicit Pydantic Field aliases to custom TelegramMethod classes to ensure correct serialization to snake_case (e87277e)

## v2026.06.14.1 (2026-06-14)

- fix: resolve Telegram Bot API 10.1 rich message make_request TypeError and translate internal error responses to English (d228e3b)

## v2026.06.14 (2026-06-14)

- feat: add comprehensive unit test suite and refactor core logic for better testability (9abc06e)

## v2026.06.10 (2026-06-10)

- feat: calculate and display option time value and intrinsic value in high delta alerts (2e84909)
- fix: handle full symbol strings in delta alert exclusion list by stripping exchange prefixes (81b1acb)
- feat: exclude filtered underlyings and truncate display labels in option alerts (2f2c1ac)
- refactor: normalize delta display and standardize expiry date formatting to DDMMMyy (1ed2e7a)
- refactor: simplify delta formatting to use absolute values and strip leading zeros (6ad162d)
- refactor: clean up age display, adjust TV column alignment, and reformat alert legend (026ce08)
- refactor: format time value and low TV warning as a consistent column in option alerts (41bf512)
- refactor: improve option display formatting by cleaning underlying names, simplifying delta notation, and shortening expiry dates (fa3e78e)
- feat: prefix underlying symbols with exchange codes for non-USD contracts (0a37527)
- refactor: format option price details using blockquotes for improved readability in delta report (214d090)

## v2026.06.09.2 (2026-06-09)

- feat: add warning icon to premium display for low time value ITM options (81e0819)

## v2026.06.09.1 (2026-06-09)

- refactor: simplify date formatting logic and update display formats for historical data (17cf2d2)

## v2026.06.09 (2026-06-09)

- fix: adjust whitespace formatting for option premium display in bot output (c86d8e6)
- feat: add environment synchronization script and make target to manage .env consistency (89430f0)
- feat: add configuration to exclude specific underlying tickers from delta alerts (c48e3fc)
- feat: configure matplotlib cache directory and enhance financial reporting metrics with absolute variance values and formatted axis labels (7b846eb)
- feat: implement NAV evolution charting using matplotlib and add AGENTS.md documentation (400de8e)

## v2026.06.05.2 (2026-06-05)

- chore: update .env file permissions to 644 for improved accessibility (c959943)

## v2026.06.05.1 (2026-06-05)

- chore: update database bind IP in .env.dist template (6415b41)

## v2026.06.05 (2026-06-05)

- feat: make MariaDB host binding configurable via DB_BIND_IP environment variable (8de8921)

## v2026.06.04.2 (2026-06-04)

- refactor: replace manual database session management with context managers across all modules (f4a2c26)

## v2026.06.04.1 (2026-06-04)

- refactor: consolidate parsing logic into new parsing module and increase snapshot retention period (379e9e6)

## v2026.06.04 (2026-06-04)

- refactor: improve security, timezone handling, and parallelize greek data fetching (68d33c9)

## v2026.06.03.3 (2026-06-03)

- chore: move PROJECT_ID configuration to the top of .env.dist (5862f3d)
- chore: set default PROJECT_ID to 999 in .env.dist (9903552)
- feat: use PROJECT_ID to dynamically map Mariadb port as 33${PROJECT_ID} (7b371f2)
- refactor: rename PROJECT_ID to PROJECT_NAME consistently across configuration, scripts, API and bot (44e941a)
- fix: remove env export from Makefile to avoid CRLF import bugs in child docker compose processes (2ae7bda)
- refactor: remove pyyaml dependency and implement regex-based parsing for docker-compose images (1f40aca)
- chore: upgrade mariadb image to version 12.3.2 (d73cd6f)
- feat: add make check-updates target and check-image-updates.py script (2ece1da)
- docs: add technology badges under the main badge and use badge.webp (5ac94d0)
- docs: update astronaut badge tagline to IBKR ASSISTANT (0e9480c)
- docs: add IBKR astronaut mission control badge to README header (6f55e1a)
- chore: remove temporary test commit file (f0aa819)

## v2026.06.03.2 (2026-06-03)

- chore: make git fetch failure graceful in update and rollback scripts (83d2e0a)

## v2026.06.03.1 (2026-06-03)

- chore: temporary commit to test release incrementing (9e37562)

## v2026.06.03 (2026-06-03)

- feat: implement CalVer release and versioning system (21b8df7)
- fix: Set current Net Liquidation value to None if the fetched value is missing or not positive, instead of defaulting to zero. (361197b)
- feat: Enhance `/today` and `/month` commands to accept an optional number of days/months for analysis and add `/day` as an alias for `/today`. (aff5f09)
- feat: Add optional year formatting to `format_nav_date` and apply it when `years_back` is specified. (572a9b5)
- feat: Enhance the `/year` command to support querying for the last N years and update its documentation. (e46051e)
- feat: Enhance Flex report messages with HTML formatting and remove redundant pre-tag wrapping in bot. (d9b5b55)
- feat: Consolidate Flex report Telegram notifications into a single, formatted HTML message. (a7064e3)
- style: Standardize date and time formats, simplify message separators, and update range emojis in NAV analysis outputs. (d79df8e)
- Fix date formats (73dd4c3)
- feat: Add monthly and weekly NAV analysis commands and enhance daily analysis with period and range metrics. (fcac392)
- fix: Default `last_date` to the current datetime when `t_time` is null. (c5b6a59)
- fix: Store `None` for missing `last_trade_date` instead of defaulting to the current time and update CBOE date parsing to use `fromisoformat`. (d55874b)
- feat: Add volume and open interest fields to option data and refine last price handling for cached and live responses. (d75e1db)
- feat: Add `last_trade_date` to option snapshots and API responses, and reorder option data source priority in Google Sheets to favor IBKR API. (f83b7a0)
- feat: Pin MariaDB image to version 12.1.2 in docker-compose.yaml (652f637)
- feat: Validate market data prices are positive, use exceptions for errors in Google Sheets script, and return stale cache for invalid live prices in the API. (c08b4b5)
- refactor: update EU market open check to use generic `_is_market_open` function. (72a86d1)
- refactor: Unify market open/closed logic and caching strategy by removing EU-specific checks and adjusting global market hours. (de48b30)
- fix: Corrected ctop Docker image name from `elstwork` to `elswork` in Makefile. (304d732)
- chore: Update ctop Docker image source from `quay.io/vektorlab` to `elswork`. (909e17b)
- feat: add ctop target to view container metrics (fb3e14a)
- Merge branch 'main' of github.com:pinano/ibkr-assistant (4803504)
- feat: Add global market hours check and use it to enable caching of options data during closed hours. (87beda4)
- refactor: include short option positions without delta data in the report, sort them to the bottom, and update display logic. (c09c514)
- refactor: Improve option contract display in bot and monitor messages by using separate fields for underlying, strike, and expiry, displaying absolute quantity, and enhancing alignment. (618161d)
- feat: Display option data age in bot and monitor outputs, standardize bot error messages, and parallelize Greek fetching in the monitor. (c3accf8)
- refactor: rename `CBOE_CACHE_TTL` to `CACHE_TTL` and update its usage. (246bdd6)
- feat: implement caching for IBKR option data retrieval to reduce API calls and improve performance. (aa0d0e6)
- feat: sort delta alerts by absolute delta in descending order (2bdcee5)
- feat: Implement cron-based delta alert scheduling and rename related configuration variables. (9769b88)
- feat: improve options Greeks caching to serve and save frozen data when EU markets are closed. (5acc923)
- feat: Enhance market data retrieval for FX contracts with a wait loop for bid/ask, ensure only valid prices are cached, and correctly display zero prices in the Google Sheets script. (d36766a)
- chore: update Docker healthcheck command to use bash for port check and increase healthcheck timing parameters. (6dca58f)
- feat: Implement a new FastAPI-based API with structured routes, database, and authentication, refactor Flex report generation, and add new tests. (53c7b8b)
- feat: Improve JSON parsing error handling in Google Sheets script and add a top-level exception handler to the market snapshot API. (906ebc1)
- feat: refine US market heuristic with `prefix_exchange` and add `display_symbol` for options. (793304f)
- feat: Add support for explicit exchange prefixes in option symbols for contract qualification and update Google Sheets script to parse colons in OCC tickers. (5cdfdd8)
- feat: enhance option contract qualification by supporting explicit exchanges, parsing exchange prefixes, and retrying with a multiplier for European options. (5f9bdde)
- feat: Implement robust retry logic for fetching option market data in the API, configure uvicorn for proxy headers, and streamline monitor's data refresh by relying on API's internal retries. (b78a7e8)
- feat: Cache fetched CBOE options Greeks data to the database. (bcaf019)
- feat: Extend option greeks caching for EU markets when closed, relax greeks validity check, and add zoneinfo import fallback. (6dae3f8)
- feat: Relaxed option Greek validity checks and expanded option data caching to include valid last prices, and removed a Google Sheets tip from the README. (3ad6a5e)
- feat: Introduce historical OptionSnapshot logging, enhance pruning output, and add a `make db` utility. (9b619de)
- feat: Normalize option expiry date formats for display and database lookups, and add a Makefile target for direct database access. (ab58a50)
- Remove hyphens in dates (6328a03)
- fix date formats (2ff5f8e)
- Remove Traefik/SSL configuration and add automatic database table creation. (e6d926c)
- several fixes (6654f48)
- refactor: remove Alert class and its import from models and monitor modules. (20d9718)
- docs: Remove custom alerts and `/option/risk` command, and clarify `/delta` command description. (e8f4b83)
- feat: import ContractDetailsItem model (38b2f6c)
- feat: Add `make restart` command, expand real-time alerts to CHF/SEK, introduce timezone awareness, document `/option/risk`, and add automated database maintenance. (08a8e80)
- feat: Implement option snapshot pruning and refactor option contract qualification with a new helper, improved symbol parsing, and corrected delta/theta calculations. (16b786a)
- refactor: relocate CBOE Greeks fetch to occur before IBKR connection and update associated comments. (b165af0)
- feat: Add CBOE API integration to fetch option Greeks, prioritizing it for US contracts before querying IBKR. (e8bd17e)
- feat: improve option contract qualification with dynamic fallback using underlying stock currency. (ae33462)
- Remove custom alert functionality from the monitor and bot, and ensure `last_date` is always set for option data in the API. (d58b050)
- feat: Introduce `MarketCache` model and enhance market data caching with validity checks for option Greeks and general snapshots. (350e545)
- refactor: consistently use `datetime.now()` instead of `datetime.utcnow()` for timestamp operations. (f44393c)
- feat: allow rebuilding specific services with `make rebuild` (fdf3710)
- style: Reformat multi-line logger.info f-strings into single lines for improved readability. (817591b)
- refactor: streamline DB URL f-string construction to a single line. (7795075)
- feat: Add `sync_env.py` for interactive environment variable management and relocate `requirements.txt` to `src/`. (1cdbdcd)
- FIXES (ebed3a0)
- feat: Add `ALERT_DELTA_THRESHOLD` configuration and improve Flex report generation readability. (9d1a136)
- feat: enhance `fetch_greeks` with improved `conId` resolution, extended 60-minute cache validity, and fallback to stale cache on live data failure. (eafc02e)
- feat: Introduce a configurable alert check interval and enable Traefik routing for the API service. (8b0f3e4)
- feat: add Google Sheets function for IBKR FX rates, implement API support for FX pairs, and refine monitor output spacing. (0525fca)
- chore: Remove build and force-recreate flags from docker compose startup, add Traefik network label, and disable Traefik routing and TLS labels. (d2d9452)
- feat: enable dynamic database URL construction from environment variables in the API service. (b84a3af)
- feat: Add option Greeks caching with database persistence and scheduled refresh (70ffc9c)
- refactor: Parallelize option contract currency fallback qualification, adjust bot delta display spacing, and update Google Sheets API key. (cdf4493)
- feat: Introduce Telegram bot delta monitoring, custom alerts, and Google Sheets integration, while expanding the REST API with orders, trades, and option chain/greeks. (c2ccbcf)
- feat: Add /delta command for short option delta monitoring and refine option contract qualification and market data fetching. (87973c6)
- feat: Add `Makefile` for project management, introduce a new monitoring service, and enhance environment setup and service control scripts. (905610a)
- add stable label (56a7291)
- remove timezone (40e4f58)
- add user_id and group_id (9b0b857)
- feat: Add a scheduled weekend cash control job and update the scheduler configuration log message. (b4121aa)
- feat: enhance year-end NAV analysis with detailed period and range statistics, dates, and robust real-time data fetching. (458c349)
- docs: Update `/year` command help message to include Var%. (995af22)
- feat: Add `/year` command to display yearly NAV range and variation. (0bf1c69)
- translation (71a013f)
- fix (ee0c2d7)
- feat: display timestamps for daily min/max NAV and update range if current value is more extreme (6d0369a)
- feat: Implement `/today` command to show daily NAV range and make all commands case-insensitive. (d942732)
- feat: Add monthly Flex Query support and clarify command syntax in help messages and README. (295b50a)
- feat: Add monthly Flex report functionality with separate query IDs, Spanish number formatting, distinct date range outputs, and refined table number formatting. (f21f973)
- refactor: pass `force_insert` argument explicitly via `args` for scheduled job. (5dfda89)
- feat: Add IB_FLEX_SCHEDULE_TIME environment variable to docker-compose.yaml. (3e883ff)
- fix: Prevent immediate forced `check_and_archive` database insert on startup. (da1ee44)
- refactor: improve scheduling precision for cash balance checks and DB snapshots by avoiding redundant runs. (af026f1)
- refactor: Rename `CHECK_INTERVAL` to `CASH_DIFFERENCE_CHECK_INTERVAL` in `.env.dist`. (73e5ec5)
- feat: Add automatic .env synchronization and rename `CHECK_INTERVAL` to `CASH_DIFFERENCE_CHECK_INTERVAL`. (115b8a2)
- Initial commit (1da795b)

