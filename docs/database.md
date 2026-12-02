# Database & Storage

## Architecture

- **SQLite** (via SQLAlchemy async): Users only (each maps a Fenton Identity owner to a workspace). The `invite_codes`
  and `magic_link_tokens` tables and `users.password_hash` are unused leftovers of the retired
  local sign-in; new users get the unusable hash `!`. A later migration may drop them.
- **Filesystem**: Per-user workspace data

## Database Location

- Dev: `server/data/code_monet.db`
- Prod (container): `/app/data/drawing_agent.db`
- Prod (host): `/home/ec2-user/data/codemonet/drawing_agent.db` (on EBS volume)

## Migrations

```bash
# Create new migration
uv run alembic revision -m "description"

# Run migrations
uv run alembic upgrade head

# Check current version
uv run alembic current
```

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
