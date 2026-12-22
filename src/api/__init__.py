import logging
from fastapi import FastAPI

# Force database initialization on import
from src.api.database import get_db  # noqa: F401

from src.api.routes.account import router as account_router
from src.api.routes.options import router as options_router
from src.api.routes.market import router as market_router
from src.api.routes.orders import router as orders_router
from src.api.routes.search import router as search_router

# Logging Setup
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s")

# Interactive API docs disabled: /docs and /openapi.json would otherwise be
# world-readable (verified 2026-12-21) and publish the full API surface —
# endpoints, parameters and models — of a broker-facing service.
app = FastAPI(title="IBKR API", version="1.0.0", docs_url=None, redoc_url=None, openapi_url=None)

# Note: rate limiting was intentionally removed. slowapi was declared but no
# route ever used it (decorative); the effective edge protection is
# Traefik + CrowdSec at the reverse proxy layer.

# Mount all route modules
app.include_router(account_router)
app.include_router(options_router)
app.include_router(market_router)
app.include_router(orders_router)
app.include_router(search_router)
