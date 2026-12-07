"""Schema and queries run on SQLite (production) and on Postgres shaped like Aurora DSQL.

Every test uses CODE_MONET_TEST_DATABASE_URL when it is set (scripts/postgres-tests.sh, the
"Server (Postgres)" CI job) and a fresh SQLite file otherwise.
"""

import asyncio
import os
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import text, update
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from alembic import command
from code_monet.db import repository
from code_monet.db.engine import create_engine_instance, is_serialization_failure, write_transaction
from code_monet.db.models import Base, User
from code_monet.db.schema import include_object, prepare_database

SERVER_DIR = Path(__file__).parent.parent
POSTGRES_URL = os.environ.get("CODE_MONET_TEST_DATABASE_URL", "")
on_postgres = pytest.mark.skipif(not POSTGRES_URL, reason="needs CODE_MONET_TEST_DATABASE_URL")


@pytest_asyncio.fixture
async def database_url(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[str]:
    monkeypatch.chdir(SERVER_DIR)  # alembic.ini and alembic/ live here
    if not POSTGRES_URL:
        yield f"sqlite+aiosqlite:///{tmp_path}/test.db"
        return
    engine = create_engine_instance(POSTGRES_URL)
    async with engine.connect() as connection:
        connection = await connection.execution_options(isolation_level="AUTOCOMMIT")
        await connection.execute(text("DROP SCHEMA public CASCADE"))
        await connection.execute(text("CREATE SCHEMA public"))
    await engine.dispose()
    yield POSTGRES_URL


@pytest_asyncio.fixture
async def engine(database_url: str) -> AsyncIterator[AsyncEngine]:
    await prepare_database(database_url)
    engine = create_engine_instance(database_url)
    yield engine
    await engine.dispose()


def _alembic(database_url: str) -> Config:
    config = Config("alembic.ini", attributes={"configure_logger": False})
    config.set_main_option("sqlalchemy.url", database_url)
    return config


def _schema_drift(connection: Connection) -> list[object]:
    context = MigrationContext.configure(connection, opts={"include_object": include_object})
    return list(compare_metadata(context, Base.metadata))


def _revision(connection: Connection) -> str | None:
    return MigrationContext.configure(connection).get_current_revision()


async def _drift_and_revision(database_url: str) -> tuple[list[object], str | None]:
    engine = create_engine_instance(database_url)
    try:
        async with engine.connect() as connection:
            drift = await connection.run_sync(_schema_drift)
            revision = await connection.run_sync(_revision)
    finally:
        await engine.dispose()
    return drift, revision


def _head() -> str | None:
    return ScriptDirectory.from_config(Config("alembic.ini")).get_current_head()


class TestSchema:
    @pytest.mark.asyncio
    async def test_fresh_database_is_built_from_models_and_stamped_at_head(
        self, database_url: str
    ) -> None:
        assert await prepare_database(database_url) == "created"

        drift, revision = await _drift_and_revision(database_url)
        assert drift == []
        assert revision == _head()

    @pytest.mark.asyncio
    async def test_migration_chain_reaches_the_models(self, database_url: str) -> None:
        await asyncio.to_thread(command.upgrade, _alembic(database_url), "head")

        drift, revision = await _drift_and_revision(database_url)
        assert drift == []
        assert revision == _head()
        assert await prepare_database(database_url) == "upgraded"

    @pytest.mark.asyncio
    async def test_a_chain_built_database_takes_new_users(self, database_url: str) -> None:
        # users.password_hash is retired but still present here: its server default fills it.
        await asyncio.to_thread(command.upgrade, _alembic(database_url), "head")
        engine = create_engine_instance(database_url)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        try:

            async def create(session: AsyncSession) -> User:
                return await repository.create_user(session, "owner@example.com")

            user = await write_transaction(create, session_factory=factory)
            async with engine.connect() as connection:
                stored = await connection.scalar(
                    text("SELECT password_hash FROM users WHERE id = :id"), {"id": user.id}
                )
        finally:
            await engine.dispose()
        assert stored == "!"


class TestQueries:
    @pytest.mark.asyncio
    async def test_users_and_shares_round_trip(self, engine: AsyncEngine) -> None:
        factory = async_sessionmaker(engine, expire_on_commit=False)

        async def setup(session: AsyncSession) -> str:
            user = await repository.create_user(session, "owner@example.com")
            await repository.set_gallery_public(session, user.id, True)
            await repository.create_canvas_share(
                session, token="tok1", user_id=user.id, piece_number=3, title="Lilies"
            )
            return user.id

        user_id = await write_transaction(setup, session_factory=factory)

        async with factory() as session:
            assert (await repository.get_user_by_email(session, "owner@example.com")) is not None
            public = await repository.list_users_with_public_gallery(session)
            assert [user.id for user in public] == [user_id]
            share = await repository.get_canvas_share_by_user_piece(session, user_id, 3)
            assert share is not None and share.title == "Lilies"
            assert share.created_at.tzinfo is not None or not POSTGRES_URL

        async def delete(session: AsyncSession) -> bool:
            return await repository.delete_canvas_share(session, "tok1", user_id)

        assert await write_transaction(delete, session_factory=factory) is True
        async with factory() as session:
            assert await repository.list_user_shares(session, user_id) == []


class _Conflict(Exception):
    sqlstate = "40001"


def _dbapi_error(orig: Exception) -> DBAPIError:
    return DBAPIError("UPDATE users", {}, orig)


class TestWriteRetry:
    def test_only_sqlstate_40001_is_a_serialization_failure(self) -> None:
        assert is_serialization_failure(_dbapi_error(_Conflict()))
        assert not is_serialization_failure(_dbapi_error(Exception("disk full")))
        assert not is_serialization_failure(_Conflict())

    @pytest.mark.asyncio
    async def test_conflict_reruns_the_whole_transaction(self, engine: AsyncEngine) -> None:
        factory = async_sessionmaker(engine, expire_on_commit=False)
        calls = 0

        async def work(session: AsyncSession) -> int:
            nonlocal calls
            calls += 1
            await repository.create_user(session, f"user{calls}@example.com")
            if calls == 1:
                raise _dbapi_error(_Conflict())
            return calls

        assert await write_transaction(work, session_factory=factory) == 2
        async with factory() as session:
            emails = [u.email for u in await repository.list_users(session, active_only=False)]
        assert emails == ["user2@example.com"]  # the failed attempt rolled back

    @pytest.mark.asyncio
    async def test_other_errors_are_not_retried(self, engine: AsyncEngine) -> None:
        factory = async_sessionmaker(engine, expire_on_commit=False)
        calls = 0

        async def work(_session: AsyncSession) -> None:
            nonlocal calls
            calls += 1
            raise _dbapi_error(Exception("disk full"))

        with pytest.raises(DBAPIError):
            await write_transaction(work, session_factory=factory)
        assert calls == 1

    @on_postgres
    @pytest.mark.asyncio
    async def test_a_real_write_conflict_is_retried(self, engine: AsyncEngine) -> None:
        rr = engine.execution_options(isolation_level="REPEATABLE READ")
        factory = async_sessionmaker(rr, expire_on_commit=False)

        async def create(session: AsyncSession) -> str:
            return (await repository.create_user(session, "owner@example.com")).id

        user_id = await write_transaction(create, session_factory=factory)
        attempts = 0
        first_attempt_read = asyncio.Event()
        rival_committed = asyncio.Event()

        async def toggle(session: AsyncSession) -> bool:
            nonlocal attempts
            attempts += 1
            user = await repository.get_user_by_id(session, user_id)  # snapshot taken here
            assert user is not None
            if attempts == 1:
                first_attempt_read.set()
                await rival_committed.wait()
            await session.execute(
                update(User)
                .where(User.id == user_id)
                .values(gallery_public=not user.gallery_public)
            )
            return True

        async def rival() -> None:
            await first_attempt_read.wait()
            async with factory() as session:
                await session.execute(
                    update(User).where(User.id == user_id).values(is_active=False)
                )
                await session.commit()
            rival_committed.set()

        _, result = await asyncio.gather(
            rival(), write_transaction(toggle, session_factory=factory)
        )

        assert result is True
        assert attempts == 2
        async with factory() as session:
            user = await repository.get_user_by_id(session, user_id)
        assert user is not None and user.gallery_public is True and user.is_active is False


class TestInterruptedBuild:
    @pytest.mark.asyncio
    async def test_a_build_stopped_before_its_stamp_completes_on_restart(
        self, database_url: str
    ) -> None:
        engine = create_engine_instance(database_url)
        try:
            async with engine.begin() as connection:
                # Stopped between CREATE TABLE users and its unique index on email.
                timestamp = "DATETIME" if database_url.startswith("sqlite") else "TIMESTAMPTZ"
                await connection.execute(
                    text(
                        "CREATE TABLE users (id VARCHAR(36) NOT NULL PRIMARY KEY, email VARCHAR(255)"
                        " NOT NULL, is_active BOOLEAN NOT NULL, gallery_public BOOLEAN NOT NULL,"
                        f" created_at {timestamp} NOT NULL)"
                    )
                )
        finally:
            await engine.dispose()

        assert await prepare_database(database_url) == "created"
        drift, revision = await _drift_and_revision(database_url)
        assert drift == []
        assert revision == _head()
