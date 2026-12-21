import hmac
from typing import Optional

from fastapi import HTTPException, Security
from fastapi.security import APIKeyHeader
from src.config import settings

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


async def verify_key(
    header: Optional[str] = Security(api_key_header),
):
    # Header-only by design: query-param keys (?token=, ?api_key=) end up in
    # edge access logs (Traefik logs the full RequestPath), browser history
    # and proxies. The bot already authenticates via X-API-Key.
    if header and hmac.compare_digest(header.encode(), settings.API_KEY.encode()):
        return header
    raise HTTPException(status_code=403, detail="Invalid or missing API Key")
