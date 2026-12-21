# Database Setup - Robust resolution for Docker environments
import logging
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker

from src.config import settings
from src.models import Base

logger = logging.getLogger("ibkr-api")

# DB_URL is injected by docker-compose for both api and bot containers
# (pydantic-settings source; no direct os.environ reads per AGENTS.md).
db_url = settings.DB_URL

if not db_url:
    # Fail fast with a clear message instead of an opaque engine error.
    raise RuntimeError(
        "DB_URL is not set. docker-compose builds it from DB_USER/DB_PASS/DB_NAME.")

engine = create_engine(db_url, pool_pre_ping=True)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# Auto-create tables if they don't exist
Base.metadata.create_all(bind=engine)

# Ensure new columns exist in option_snapshots table for existing DBs
try:
    from sqlalchemy import text
    with engine.connect() as conn:
        for col, col_type in [
            ("bid", "FLOAT NULL"),
            ("ask", "FLOAT NULL"),
            ("bid_size", "INT NULL"),
            ("ask_size", "INT NULL"),
            ("market_data_status", "VARCHAR(20) NULL"),
            ("quote_status", "VARCHAR(20) NULL"),
            ("greeks_status", "VARCHAR(20) NULL"),
        ]:
            try:
                conn.execute(text(f"ALTER TABLE option_snapshots ADD COLUMN IF NOT EXISTS {col} {col_type}"))
                conn.commit()
            except OperationalError:
                # Duplicate column (or server without IF NOT EXISTS): safe to skip.
                pass
except Exception as e:
    logger.warning(f"Could not verify/migrate option_snapshots schema: {e}")


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
