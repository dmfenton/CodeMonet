# Troubleshooting

## Docker container shows "unhealthy"

The healthcheck uses `curl` but `python:3.11-slim` doesn't include it. The app is likely fine:
check the public version endpoint (`curl -fsS https://monet.dmfenton.net/api/version`; the agent may be asleep, so the first call can wake it) and the home host's
`/fenton-home/prod/status`.

## SQLite database locking

SQLite doesn't handle concurrent writers. If you get "database is locked" errors:

1. Don't run Python scripts that write to DB while the app is running
2. Production has no ad-hoc shell (EC2 and Platform's `box` CLI were retired on 2026-12-09); a
   production database read needs a fixed Platform home-host document.

## Missing tools in slim image

`python:3.11-slim` doesn't include: `curl`, `pkill`, `sqlite3`, etc. Use Python or install via apt if needed.
