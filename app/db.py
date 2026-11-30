from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine

from .config import config
from .logger import get_logger

logger = get_logger(__name__)


# Convert sync database URL to async
# sqlite:// -> sqlite+aiosqlite://
# postgresql:// -> postgresql+psycopg://
def get_async_database_url(url: str) -> str:
    if url.startswith("sqlite://"):
        return url.replace("sqlite://", "sqlite+aiosqlite://", 1)
    if url.startswith("postgresql://"):
        return url.replace("postgresql://", "postgresql+psycopg://", 1)
    return url


connect_args = {}
pool_config = {}

if config.DATABASE_URL.startswith("sqlite"):
    connect_args["check_same_thread"] = False
elif config.DATABASE_URL.startswith("postgresql"):
    # When using external pooling (PgBouncer/Neon), use NullPool or minimal pooling
    # Check if URL contains "-pooler" (Neon's PgBouncer indicator)
    if "-pooler" in config.DATABASE_URL:
        # Using external pooler - disable SQLAlchemy's internal pooling
        from sqlalchemy.pool import NullPool

        pool_config["poolclass"] = NullPool
        logger.info("Detected external connection pooler, using NullPool")
    else:
        # Direct connection - use SQLAlchemy's pooling with conservative settings
        pool_config["pool_size"] = 5
        pool_config["max_overflow"] = 10
        pool_config["pool_pre_ping"] = True
        logger.info(
            "Using SQLAlchemy connection pooling (pool_size=5, max_overflow=10)"
        )

engine: AsyncEngine = create_async_engine(
    get_async_database_url(config.DATABASE_URL),
    echo=config.DATABASE_ECHO,
    connect_args=connect_args,
    **pool_config,
)


@asynccontextmanager
async def get_session() -> AsyncGenerator[AsyncSession]:
    async with AsyncSession(engine, expire_on_commit=False) as session:
        yield session
