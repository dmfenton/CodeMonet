"""Async SQLAlchemy engine and session management.

Production runs on SQLite. The schema and every query must also run on Postgres shaped like
Aurora DSQL (docs/database.md, "Ready for Aurora DSQL"), so dialect differences stay in this
module and writes go through `write_transaction`, which retries DSQL's optimistic-concurrency
conflicts.
"""

import asyncio
import logging
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any

from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import StaticPool

from code_monet.config import settings

logger = logging.getLogger(__name__)


# limit: Aurora DSQL closes every connection after 60 minutes; recycle well before that.
POOL_RECYCLE_SECONDS = 50 * 60
# limit: a few retries cover OCC conflicts on single-row writes; a persistent conflict is a bug.
WRITE_ATTEMPTS = 5
SERIALIZATION_FAILURE = "40001"


def engine_options(database_url: str) -> dict[str, Any]:
    """Engine keyword arguments for this database (the one place dialects differ)."""
    if database_url.startswith("sqlite"):
        # aiosqlite: one shared connection, usable from any thread.
        return {"connect_args": {"check_same_thread": False}, "poolclass": StaticPool}
    return {"pool_pre_ping": True, "pool_recycle": POOL_RECYCLE_SECONDS}


def create_engine_instance(database_url: str | None = None) -> AsyncEngine:
    """Create the async SQLAlchemy engine."""
    url = database_url or settings.database_url
    return create_async_engine(url, echo=settings.database_echo, **engine_options(url))


engine = create_engine_instance()

async_session_factory = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


@asynccontextmanager
async def get_session() -> AsyncGenerator[AsyncSession, None]:
    """Provide a transactional scope for reads. Writes use `write_transaction`."""
    async with async_session_factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


def is_serialization_failure(error: BaseException) -> bool:
    """True when Postgres/DSQL aborted the transaction for a concurrent write (SQLSTATE 40001)."""
    if not isinstance(error, DBAPIError):
        return False
    orig = error.orig
    code = getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)
    return code == SERIALIZATION_FAILURE


async def write_transaction[T](
    work: Callable[[AsyncSession], Awaitable[T]],
    *,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    attempts: int = WRITE_ATTEMPTS,
) -> T:
    """Run `work` in one transaction and commit, retrying the whole of it on SQLSTATE 40001.

    DSQL uses optimistic concurrency: a commit (or any statement) can fail when another
    transaction wrote the same rows, and the fix is to run the transaction again. `work` must
    therefore be safe to repeat: it reads what it needs inside the session and has no side
    effects outside the database. Keep each transaction under DSQL's 3,000 modified rows.
    """
    factory = session_factory or async_session_factory
    for attempt in range(1, attempts + 1):
        async with factory() as session:
            try:
                result = await work(session)
                await session.commit()
                return result
            except Exception as error:
                await session.rollback()
                if attempt == attempts or not is_serialization_failure(error):
                    raise
        logger.info("write conflict, retrying", extra={"attempt": attempt})
        await asyncio.sleep(0.01 * 2**attempt)
    raise AssertionError("unreachable")
