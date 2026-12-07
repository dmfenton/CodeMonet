#!/usr/bin/env bash
# Run the server's database tests against a throwaway Postgres shaped like Aurora DSQL.
#
# Production is SQLite. This keeps the schema and queries ready for a move to Aurora DSQL
# (docs/database.md, "Ready for Aurora DSQL"): C collation, UTF8, UTC, and repeatable read as
# the default isolation, so write conflicts surface as SQLSTATE 40001 the way they do on DSQL.
# The cluster lives in a temp directory, listens only on a Unix socket, and is removed on exit.
# Needs Postgres server binaries (Ubuntu `postgresql-16`; on a Mac `brew install postgresql@16`).
# Platform's dsql-standin action replaces this once it lands (it also fails on triggers,
# PL/pgSQL, CREATE TYPE, temp tables and transactions over 3,000 rows).
#
# Usage: scripts/postgres-tests.sh [pytest args...]   (from the repository root; default: the
# whole server suite, which CI's "Server (Postgres)" job runs)
set -euo pipefail

find_bin() {
  if command -v initdb >/dev/null 2>&1; then
    dirname "$(command -v initdb)"
    return
  fi
  local candidate
  for candidate in /usr/lib/postgresql/*/bin /opt/homebrew/opt/postgresql@*/bin /usr/local/opt/postgresql@*/bin; do
    if [[ -x "$candidate/initdb" ]]; then
      echo "$candidate"
      return
    fi
  done
  echo "postgres-tests: no initdb found; install the Postgres server package" >&2
  exit 2
}

if [[ "$(id -u)" == 0 ]]; then
  echo "postgres-tests: run as a non-root user (initdb refuses root)" >&2
  exit 2
fi

pg_bin="$(find_bin)"
# /tmp, not a Mac $TMPDIR: the socket path must stay under 104 bytes.
work="$(mktemp -d "${RUNNER_TEMP:-/tmp}/codemonet-pg.XXXXXX")"
port=55433

cleanup() {
  "$pg_bin/pg_ctl" -D "$work/data" -m immediate stop >/dev/null 2>&1 || true
  rm -rf "$work"
}
trap cleanup EXIT

"$pg_bin/initdb" -D "$work/data" -A trust -U postgres --locale=C --encoding=UTF8 --no-sync >/dev/null
# fsync off: a scratch cluster that dies with the job needs no durability.
"$pg_bin/pg_ctl" -D "$work/data" -l "$work/postgres.log" -w \
  -o "-k $work -p $port -h '' -c fsync=off -c synchronous_commit=off -c full_page_writes=off -c TimeZone=UTC -c default_transaction_isolation='repeatable read'" \
  start >/dev/null

export CODE_MONET_TEST_DATABASE_URL="postgresql+asyncpg://postgres@/postgres?host=$work&port=$port"
cd "$(dirname "$0")/../server"
uv run python -m pytest -q "$@"
