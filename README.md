# IBKR Portfolio Manager & Monitor

<p align="center">
  <img src="docs/images/badge.webp" width="180" alt="IBKR Assistant Badge">
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue.svg" alt="License: MIT"></a>
  <a href="https://www.python.org"><img src="https://img.shields.io/badge/Python-3.11+-blue?logo=python&logoColor=white" alt="Python"></a>
  <a href="https://fastapi.tiangolo.com"><img src="https://img.shields.io/badge/FastAPI-v0.100+-009688?logo=fastapi&logoColor=white" alt="FastAPI"></a>
  <a href="https://mariadb.org"><img src="https://img.shields.io/badge/MariaDB-12.1.2-003545?logo=mariadb&logoColor=white" alt="MariaDB"></a>
  <a href="https://docs.docker.com/compose/"><img src="https://img.shields.io/badge/Docker-Compose-blue?logo=docker&logoColor=white" alt="Docker"></a>
  <a href="https://core.telegram.org/bots"><img src="https://img.shields.io/badge/Telegram-Bot-blue?logo=telegram&logoColor=white" alt="Telegram Bot"></a>
  <a href="https://www.interactivebrokers.com"><img src="https://img.shields.io/badge/IBKR-Gateway-red" alt="IBKR Gateway"></a>
</p>

A robust monitoring and management stack for Interactive Brokers (IBKR). This project provides a companion API for IBKR Gateway, a Telegram bot for real-time monitoring, and automated database logging for account history and currency balances.

## 🚀 Key Features

*   **IBKR REST API**: A FastAPI wrapper utilizing `ib_async` to provide endpoints for account summaries, positions, orders, trades, and option Greeks.
*   **Persistent Storage**: MariaDB database to store historical account balances and portfolio performance.

### 🔒 HTTPS & Proxies
This project is designed to run behind a **Traefik** reverse proxy.
The `docker-compose.yaml` includes labels to automatically expose the API:
- **Router Rule**: `Host({container_name}.{your_traefik_domain})` (managed externally)
- **Port**: 8000
- **TLS**: Enabled

Ensure your external Traefik instance is connected to this stack's `${PROJECT_NAME}_app` Docker network (the network Traefik must join is created by `docker-compose.yaml` and referenced via `traefik.docker.network`).
*   **Telegram Bot**:
    *   **Multi-User Security**: Configurable allow-list (`TELEGRAM_ALLOWED_IDS`) to support multiple admins.
    *   **Real-time Alerts**: Automatically notifies about significant balance changes in EUR, USD, GBP, CHF, and SEK.
    *   **Timezone Awareness**: All bot commands respect the user's local timezone (via `TZ` env var).
    *   **Delta Monitoring**: Scheduled checks for high-delta short option positions, with consolidated digest notifications and per-contract throttling (4h cooldown).
    *   **Interactive Commands**: Check NAV, positions, options Greeks, and historical highs.
    *   **Flex Query Management**: Scheduled and on-demand generation of official IBKR reports.
*   **Flex Query Data Architecture**:
    *   **Automated Scheduling**: Configurable cron-based schedule (default 07:30 Tue-Sat).
    *   **Robust Archiving**: All XML reports are downloaded and archived to `./flex_queries`.
    *   **Local Reprocessing**: Ability to re-parse and re-report on any archived XML file via the bot.
    *   **Email Reports**: Automated HTML email delivery of the reports.
*   **Google Sheets Integration**: Custom function (`GETOPTIONDATA`) to fetch option Greeks from CBOE (US) or IBKR API (European) directly into spreadsheets. See `docs/google-sheets-script.js`.

## 🏗 Architecture

The stack consists of 4 Docker services:
1.  `ibkr-gateway`: Runs the official IBKR Gateway (headless) for market connection.
2.  `ibkr-db`: Persists account history (`mariadb_data` volume).
3.  `ibkr-api`: FastAPI service interacting with the Gateway.
4.  `ibkr-bot`: Telegram bot logic, scheduler, and Flex Query engine.

## 🛠 Setup & Configuration

### 1. Prerequisites
- Docker & Docker Compose (`docker compose` v2+)
- An IBKR Account (Live or Paper)
- A Telegram Bot Token (@BotFather) & your Telegram User ID (@userinfobot)

### 2. Initialization
Run the initialization command to generate your environment configuration. This script handles sensitive secret generation securely.

```bash
make init
```

You will be prompted to enter:
- **Telegram Token**: Your bot token.
- **Allowed Telegram IDs**: Comma-separated list of user IDs allowed to interact with the bot.
- **IBKR Credentials**: User/Pass for the Gateway.
- **Flex Query Token & Query ID**: For downloading reports.

### 3. Key Environment Variables
Configuration is managed in `.env` (generated from `.env.dist`). Key variables:

| Variable | Default | Description |
| :--- | :--- | :--- |
| `PROJECT_NAME` | `ib` | Unique prefix for container names |
| `IB_FLEX_SCHEDULE_TIME` | `07:30` | Time to run the daily Flex Query |
| `IB_FLEX_DAILY_QUERY_ID` | — | Your daily Flex Query ID |
| `IB_FLEX_MONTHLY_QUERY_ID` | — | Monthly Flex Query ID (runs 1st of each month at 12:00) |
| `CASH_DIFFERENCE_CHECK_INTERVAL` | `300` | Seconds between cash balance change checks |
| `DB_INSERT_INTERVAL` | `1800` | Seconds between periodic DB snapshots |
| `TELEGRAM_ALLOWED_IDS` | — | Comma-separated authorized Telegram user IDs |

### 4. Scheduled Daily Cold Restart (24h Token Handling)
Interactive Brokers enforces a strict 24-hour security session token lifetime. When IBKR resets its servers, IBC's internal in-memory restart cannot handle the re-authentication dialog, which causes 503 errors and stale connections.

To ensure 24/7 unattended reliability, a cold restart script is provided in `scripts/ibkr-gateway-restart.sh` and should be scheduled in the host crontab every morning at **05:00 local time** (prior to the scheduled 07:30 Flex queries and market open):

```bash
# Add daily cold restart job to host crontab
crontab -e
```

```cron
# Daily clean restart of IBKR gateways and downstream services
00 05 * * * /path/to/scripts/ibkr-gateway-restart.sh
```

**How it works:**
1. Restarts the `*-gateway` container(s), prompting IBC to submit fresh credentials on startup.
2. Dynamically polls the internal API port (`4001` live / `4002` paper) until IBKR Gateway is fully authenticated and ready.
3. Restarts downstream `*-api` and `*-bot` containers to refresh connection pools cleanly.

## 🕹 Operation

### Management Commands
The project uses a `Makefile` for lifecycle management:

| Command | Description |
| :--- | :--- |
| `make init` | Initialize `.env` from `.env.dist` (interactive wizard) |
| `make start` | Sync `.env` with `.env.dist`, build images, and start services |
| `make stop` | Stop and remove containers |
| `make restart` | Restart the Docker stack (stop + start) |
| `make rebuild` | Rebuild images (using Docker cache; use `rebuild-clean` to bypass it) and recreate all containers |
| `make logs` | Tail logs from all containers |
| `make logdump` | Save current api/bot container logs to `logs/` (runs automatically before `rebuild`/`rebuild-clean`, since recreating a container starts a fresh log file) |
| `make status` | Show container status |
| `make db` | Open MariaDB console inside the database container |

### 🤖 Telegram Bot Commands

| Command | Description |
| :--- | :--- |
| `/nav` | Net Asset Value: NAV, P&L, Cushion, and Margin usage |
| `/pos` | Real-time table of all open positions (Stocks & Options) |
| `/orders` | Active open orders |
| `/trades` | Executions from the current session |
| `/quote <SMBL>` | Real-time price snapshot for any symbol |
| `/contract <SMBL>` | Search contract details (ConID, Exchange, ISIN) |
| `/chain <SMBL>` | Option chain expirations and strikes |
| `/options` | Interactive options dashboard — click to see Greeks (Δ, γ, θ, ν) |

| `/max` | All-Time High NAV vs current drawdown |
| `/today` | Today's NAV Min / Max / Current |
| `/week` | Weekly NAV analysis (Min, Max, Var%) |
| `/month` | Monthly NAV analysis (Min, Max, Var%) |
| `/year [YYYY | N]` | Yearly NAV analysis for specific year or last N years (Min, Max, Var%) |
| `/delta` | On-demand delta check for short option positions (Calls+, Puts-) |
| `/flex` | Manually trigger daily Flex Query report |
| `/flex monthly` | Manually trigger monthly Flex Query report |
| `/flex YYYYMMDD` | Generate the daily report for a past date (up to 365 days back; served from the local archive when available) |
| `/help` | Show available commands |

### 🔌 REST API Endpoints
The `ibkr-api` service exposes the following endpoints (protected by `X-API-Key`):

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/health` | Liveness probe (no auth required) |
| `GET` | `/account/summary` | Account metrics (NAV, Cushion, P&L, cash balances) |
| `GET` | `/account/positions` | All open positions (stocks and options) |
| `GET` | `/account/currencies` | Cash balances for all held currencies |
| `GET` | `/account/orders` | Active open orders |
| `GET` | `/account/trades` | Executions from the current session |
| `GET` | `/option/greeks` | Greeks for an option (params: `underlying`, `expiry`, `strike`, `right`, `conId`) |
| `GET` | `/option/risk/{symbol}` | Greeks by OSI or IBKR localSymbol format |
| `GET` | `/contract/search` | Search contract details (params: `symbol`, `secType`) |
| `GET` | `/market/snapshot/{symbol}` | Real-time price snapshot |
| `GET` | `/options/chain/{symbol}` | Option expirations and strikes |
| `GET` | `/options/chain/{symbol}/quotes` | Strike quotes with bid, ask, volume, open interest, greeks & intrinsic/extrinsic values (params: `expiry`, `min_strike`, `max_strike`, `strikes_below`, `strikes_above`, `exchange`, `right`) |

#### Option Chain Quotes (`/options/chain/{symbol}/quotes`)
Designed to fetch live/delayed-frozen market data, Greeks, and intrinsic/extrinsic metrics for a specific expiration. To prevent requesting too many market data subscriptions simultaneously from IBKR, strikes are centered around the current underlying spot price (ATM) by default.

**Query Parameters:**
| Parameter | Type | Default | Description |
|---|---|---|---|
| `expiry` | `string` | *(required)* | Expiration date in `YYYYMMDD` or `YYYY-MM-DD` format (e.g. `20260320`). |
| `exchange` | `string` | `"DTB"` | Options exchange (`"DTB"` for European EUREX, `"SMART"` for US). |
| `strikes_below` | `int` | `5` | Number of strikes below the current spot price to fetch. |
| `strikes_above` | `int` | `5` | Number of strikes above the current spot price to fetch. |
| `min_strike` | `float` | `None` | Optional explicit lower strike boundary. |
| `max_strike` | `float` | `None` | Optional explicit upper strike boundary. |
| `right` | `string` | `"BOTH"` | `"BOTH"` (Calls and Puts grouped per row), `"C"` (Calls only), or `"P"` (Puts only). |
| `trading_class` | `string` | `None` | Explicit trading class override (e.g. `"HMI"`). By default, auto-selects the primary, unadjusted contract series. |

**Example Usage:**
```bash
# 1. Discover available expirations for an asset
curl -X GET "http://localhost:8000/options/chain/SAN.MC" \
  -H "X-API-Key: your_api_key"

# 2. Fetch option chain quotes for a specific expiration
curl -X GET "http://localhost:8000/options/chain/SAN.MC/quotes?expiry=20260320&exchange=DTB&strikes_below=5&strikes_above=5" \
  -H "X-API-Key: your_api_key"
```

<details>
<summary>Sample JSON Response</summary>

```json
{
  "symbol": "SAN.MC",
  "underlying_con_id": 4181,
  "underlying_price": 4.52,
  "expiry": "20260320",
  "exchange": "DTB",
  "trading_class": "SAN",
  "multiplier": 100.0,
  "strikes_count": 11,
  "rows": [
    {
      "strike": 4.5,
      "moneyness_pct": -0.44,
      "call": {
        "con_id": 684210991,
        "symbol": "C SAN  20260320 450 M",
        "bid": 0.38,
        "ask": 0.40,
        "last": 0.39,
        "volume": 120,
        "open_interest": 1500,
        "delta": 0.52,
        "gamma": 0.45,
        "theta": -0.008,
        "vega": 0.035,
        "iv": 0.245,
        "intrinsic_value": 0.02,
        "extrinsic_value": 0.37
      },
      "put": {
        "con_id": 684210992,
        "symbol": "P SAN  20260320 450 M",
        "bid": 0.35,
        "ask": 0.37,
        "last": 0.36,
        "volume": 85,
        "open_interest": 2100,
        "delta": -0.48,
        "gamma": 0.45,
        "theta": -0.007,
        "vega": 0.035,
        "iv": 0.242,
        "intrinsic_value": 0.0,
        "extrinsic_value": 0.36
      }
    }
  ]
}
```
</details>

## 🌍 International Stocks

Use suffix notation to query non-US stocks:

| Market | Suffix | Example | Description |
|--------|--------|---------|-------------|
| 🇺🇸 USA | (none) | `AAPL` | Default |
| 🇬🇧 UK | `.L` | `BATS.L` | London Stock Exchange |
| 🇩🇪 Germany | `.DE` | `SAP.DE` | Xetra |
| 🇫🇷 France | `.PA` | `RMS.PA` | Euronext Paris |
| 🇳🇱 Netherlands | `.AS` | `ASML.AS` | Euronext Amsterdam |
| 🇨🇭 Switzerland | `.SW` | `NESN.SW` | SIX Swiss Exchange |
| 🇪🇸 Spain | `.MC` | `SAN.MC` | Bolsa de Madrid |
| 🇮🇹 Italy | `.MI` | `ENI.MI` | Borsa Italiana |

**Bot Examples:**
- `/quote BATS.L` → British American Tobacco (GBP)
- `/contract RMS.PA` → Hermès details
- `/chain ASML.AS` → ASML option chain

## 📋 Running Multiple Instances

You can run multiple independent instances on the same machine (e.g., for different IBKR accounts):

1.  Clone or copy the project into a new directory.
2.  Run `make init`.
3.  Set a unique `PROJECT_NAME` (e.g., `ib2`).
4.  Set a unique `PROJECT_ID` (e.g., `002`) — it derives the MariaDB host port `33${PROJECT_ID}` (e.g. `33002`) to avoid port conflicts.
5.  Configure unique credentials.
6.  Start with `make start`.

Each instance will have its own isolated database, containers, and Traefik routing rules.

## 📂 Data & Archiving

*   **Database**: Data is stored in `./mariadb_data` (mapped volume).
    *   **Automated Maintenance**: Old option snapshots (>7 days) are automatically pruned daily at 04:00 AM.
*   **Flex Queries**: XML reports are archived in `./flex_queries`.

## ⚠️ Important Notes
*   **Market Data**: Option Greeks require appropriate IBKR market data subscriptions.
*   **Gateway Login**: The `ibkr-gateway` container may require 2FA authentication on first launch or periodically. Check container logs if it fails to connect.

## 📄 License
MIT
