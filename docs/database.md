# Database & Storage

## Architecture

- **SQLite** (via SQLAlchemy async): two tables, `users` (each maps a Fenton Identity owner to a
  workspace) and `canvas_shares`. Migration 009 dropped the dead `invite_codes` and
  `magic_link_tokens` tables. `users.password_hash` is retired (`RETIRED_COLUMNS` in
  `code_monet/db/models.py`): no model maps it and a server default `!` fills it; after a release
  with 009 has shipped, a follow-up migration drops it.
- **Filesystem**: Per-user workspace data

## Database Location

- Dev: `server/data/code_monet.db`
- Prod (container): `/app/data/drawing_agent.db`
- Prod (host): `/home/ec2-user/data/codemonet/drawing_agent.db` (on EBS volume)

## Migrations

The server prepares the schema at startup (`code_monet/db/schema.py`): an existing database
replays the Alembic chain, and a fresh one (no `alembic_version`, no `users`) is built from the
models and stamped at head. A migration must keep the previous release working while both run;
drop a column in two steps (retire it, then drop it after the release ships).

```bash
# Create new migration
uv run alembic revision -m "description"

# Run migrations
uv run alembic upgrade head

# Check current version
uv run alembic current
```

## Ready for Aurora DSQL

Production stays on SQLite; there is no plan to move (Daniel, 2026-12-07). The schema and queries
are kept ready for Aurora DSQL, and CI proves it:

- One code path for both dialects. Engine options differ only in `engine_options()`
  (`code_monet/db/engine.py`); no raw SQL, SQLite functions or dialect-specific upserts.
- Writes go through `write_transaction(work)`, which commits and reruns the whole of `work` on
  SQLSTATE 40001 (DSQL's optimistic-concurrency conflict). `work` must be safe to repeat: it reads
  what it needs inside the session and has no side effects outside the database. Reads may use
  `get_session()`.
- DSQL rules every change keeps: no triggers, PL/pgSQL functions, `CREATE TYPE` (enums are
  strings), temp tables or `TRUNCATE`; at most 3,000 modified rows and 10 MiB per transaction;
  one DDL per transaction and DDL apart from DML (env.py runs Postgres migrations in autocommit);
  no index on JSON/bytea columns; C collation; connections end at 60 minutes (the engine recycles
  them at 50).
- `scripts/postgres-tests.sh [pytest args]` runs the server suite against a throwaway Postgres 16
  shaped like DSQL (C collation, UTC, repeatable read) through `CODE_MONET_TEST_DATABASE_URL`;
  `tests/test_database.py` checks the fresh build, the migration chain, the queries and a real
  40001 retry on either database. CI's `Server (Postgres)` job runs it on every server PR.
- At a cutover: create the DSQL database fresh (startup builds it from the models), use AWS's
  Aurora DSQL SQLAlchemy dialect for IAM token auth and `CREATE INDEX ASYNC`, copy the rows over,
  and keep workspace files where they are (they are not in the database).

## Workspace Storage

Each user has a filesystem directory:

```
agent_workspace/users/{user_id}/
├── workspace.json       # Canvas state, notes, piece_count
└── gallery/
    └── piece_000001.json  # Saved artwork
```

## CLI Commands

```bash
# User management
uv run python -m code_monet.cli user create EMAIL  # Add a user Fenton Identity signs in
uv run python -m code_monet.cli user list          # List users with workspace summary
uv run python -m code_monet.cli user list --all    # Include inactive users
uv run python -m code_monet.cli user workspace 1   # Show workspace details for user ID 1

# Workspace filesystem
uv run python -m code_monet.cli workspace list     # List all workspace directories
```

## Creating Users

Sign-in belongs to Fenton Identity (`docs/auth.md`). A user row only maps the email's stable
platform subject to a workspace, so `user create EMAIL` is all a new user needs here.
