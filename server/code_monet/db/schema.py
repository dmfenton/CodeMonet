"""Bring the database schema to head at startup.

An existing database replays the Alembic chain. A fresh one (no alembic_version) gets today's
models directly and is stamped at head, so a new Postgres or Aurora DSQL database never replays the old SQLite-era
migrations (table rebuilds, batch ALTERs) that DSQL cannot run. Postgres-family databases build
the schema with each statement in its own transaction (DSQL allows one DDL per transaction).
"""

import asyncio

from alembic.config import Config
from sqlalchemy import Column, inspect
from sqlalchemy.engine import Connection

from alembic import command
from code_monet.db.engine import create_engine_instance
from code_monet.db.models import RETIRED_COLUMNS, Base

ALEMBIC_INI = "alembic.ini"


def include_object(
    obj: object, name: str | None, type_: str, reflected: bool, compare_to: object
) -> bool:
    """Alembic filter: leave retired columns (in the database, no longer mapped) out of checks."""
    del compare_to
    if type_ == "column" and reflected and isinstance(obj, Column):
        return (obj.table.name, name) not in RETIRED_COLUMNS
    return True


def _is_fresh(connection: Connection) -> bool:
    # No alembic_version: never migrated, or a build that stopped before its stamp. create_all
    # skips tables that already exist, so a retried build completes instead of replaying 001.
    return not inspect(connection).has_table("alembic_version")


def _create_schema(connection: Connection) -> None:
    # create_all skips a table that exists, indexes included. A Postgres build commits each
    # statement alone, so one interrupted between CREATE TABLE and CREATE INDEX would otherwise
    # be stamped without its unique indexes: create each missing index explicitly.
    Base.metadata.create_all(connection)
    for table in Base.metadata.sorted_tables:
        for index in table.indexes:
            index.create(connection, checkfirst=True)


async def prepare_database(database_url: str) -> str:
    """Create or upgrade the schema; returns "created" or "upgraded"."""
    config = Config(ALEMBIC_INI, attributes={"configure_logger": False})
    config.set_main_option("sqlalchemy.url", database_url)
    engine = create_engine_instance(database_url)
    try:
        async with engine.connect() as probe:
            fresh = await probe.run_sync(_is_fresh)
        if fresh:
            options = {} if database_url.startswith("sqlite") else {"isolation_level": "AUTOCOMMIT"}
            async with engine.connect() as connection:
                connection = await connection.execution_options(**options)
                await connection.run_sync(_create_schema)
                await connection.commit()
    finally:
        await engine.dispose()
    if fresh:
        await asyncio.to_thread(command.stamp, config, "head")
        return "created"
    await asyncio.to_thread(command.upgrade, config, "head")
    return "upgraded"
