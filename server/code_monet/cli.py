"""CLI for Drawing Agent - user and workspace management.

Usage:
    python -m code_monet.cli user create EMAIL
    python -m code_monet.cli user list
    python -m code_monet.cli user workspace USER_ID
    python -m code_monet.cli workspace list
"""

import asyncio
from pathlib import Path as FilePath
from typing import Any

import typer
from rich import box
from rich.console import Console
from rich.table import Table

app = typer.Typer(
    name="drawing-agent",
    help="CLI for Drawing Agent",
    add_completion=False,
)
console = Console()

# =============================================================================
# User Commands
# =============================================================================

user_app = typer.Typer(help="Manage users and view workspace state")
app.add_typer(user_app, name="user")


async def _list_users_with_workspace_async() -> list[tuple[str, str, str, bool, int, int, str]]:
    """List users with workspace summary."""
    from code_monet.db import get_session, repository
    from code_monet.workspace import WorkspaceState

    results: list[tuple[str, str, str, bool, int, int, str]] = []

    async with get_session() as session:
        users = await repository.list_users(session, active_only=False)

        for user in users:
            created = user.created_at.strftime("%Y-%m-%d %H:%M")

            # Try to load workspace state
            try:
                state = await WorkspaceState.load_for_user(user.id)
                piece_number = state.piece_number
                stroke_count = len(state.canvas.strokes)
                status = state.status.value
            except Exception:
                piece_number = 0
                stroke_count = 0
                status = "no workspace"

            results.append(
                (
                    user.id,
                    user.email,
                    created,
                    user.is_active,
                    piece_number,
                    stroke_count,
                    status,
                )
            )

    return results


async def _get_workspace_state_async(
    user_id: str,
) -> dict[str, Any]:
    """Get detailed workspace state for a user."""
    from code_monet.workspace import WorkspaceState

    state = await WorkspaceState.load_for_user(user_id)
    gallery = await state.list_gallery()

    return {
        "user_id": user_id,
        "status": state.status.value,
        "piece_number": state.piece_number,
        "stroke_count": len(state.canvas.strokes),
        "notes": state.notes,
        "monologue_preview": state.monologue[:200] + "..."
        if len(state.monologue) > 200
        else state.monologue,
        "gallery_count": len(gallery),
        "gallery": [
            {
                "id": p.id,
                "piece_number": p.piece_number,
                "stroke_count": p.stroke_count,
                "created_at": p.created_at,
            }
            for p in gallery
        ],
    }


async def _create_user_async(email: str) -> str:
    """Create a user row for an email Fenton Identity will sign in.

    Platform tokens carry a subject derived from the normalized email, and a subject that matches
    two rows signs in neither, so an email equal to an existing one up to case or spaces is refused.
    """
    from sqlalchemy.ext.asyncio import AsyncSession

    from code_monet.auth.platform import platform_subject_for_email
    from code_monet.db import repository, write_transaction

    email = email.strip()
    subject = platform_subject_for_email(email)

    async def create(session: AsyncSession) -> str:
        users = await repository.list_users(session, active_only=False)
        if any(platform_subject_for_email(user.email) == subject for user in users):
            raise ValueError(f"User already exists: {email}")
        user = await repository.create_user(session, email)
        return user.id

    return await write_transaction(create)


@user_app.command("create")
def user_create(email: str = typer.Argument(..., help="Email Fenton Identity signs in")) -> None:
    """Create a user who signs in through Fenton Identity."""
    try:
        user_id = asyncio.run(_create_user_async(email))
    except ValueError as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(1) from e
    console.print(f"[green]Created user {email} ({user_id})[/green]")


@user_app.command("list")
def user_list(
    all_users: bool = typer.Option(False, "--all", "-a", help="Include inactive users"),
) -> None:
    """List all users with workspace summary.

    Shows user ID, email, creation date, and workspace stats.
    """
    try:
        users = asyncio.run(_list_users_with_workspace_async())
    except Exception as e:
        console.print(f"[red]Failed to list users: {e}[/red]")
        raise typer.Exit(1) from e

    if not users:
        console.print("[yellow]No users found[/yellow]")
        return

    # Filter inactive if not showing all
    if not all_users:
        users = [u for u in users if u[3]]  # u[3] is is_active

    table = Table(title="Users", box=box.ROUNDED)
    table.add_column("ID", style="cyan", justify="right")
    table.add_column("Email", style="white")
    table.add_column("Created", style="green")
    table.add_column("Active", style="yellow")
    table.add_column("Pieces", style="magenta", justify="right")
    table.add_column("Strokes", style="blue", justify="right")
    table.add_column("Status", style="white")

    for user_id, email, created, is_active, pieces, strokes, status in users:
        active_str = "[green]✓[/green]" if is_active else "[red]✗[/red]"
        table.add_row(
            str(user_id),
            email,
            created,
            active_str,
            str(pieces),
            str(strokes),
            status,
        )

    console.print(table)


@user_app.command("workspace")
def user_workspace(
    user_id: str = typer.Argument(..., help="The user ID (UUID) to inspect"),
) -> None:
    """Show detailed workspace state for a user.

    Displays canvas state, notes, and gallery contents.
    """
    try:
        data = asyncio.run(_get_workspace_state_async(user_id))
    except ValueError as e:
        console.print(f"[red]Invalid user ID: {e}[/red]")
        raise typer.Exit(1) from e
    except Exception as e:
        console.print(f"[red]Failed to load workspace: {e}[/red]")
        raise typer.Exit(1) from e

    console.print(f"\n[bold cyan]Workspace for User {data['user_id']}[/bold cyan]\n")

    # Status table
    status_table = Table(box=box.SIMPLE, show_header=False)
    status_table.add_column("Key", style="dim")
    status_table.add_column("Value")

    status_table.add_row("Status", data["status"])
    status_table.add_row("Piece Number", str(data["piece_number"]))
    status_table.add_row("Current Strokes", str(data["stroke_count"]))
    status_table.add_row("Gallery Items", str(data["gallery_count"]))

    console.print(status_table)

    # Notes
    if data["notes"]:
        console.print("\n[bold]Notes:[/bold]")
        console.print(f"  {data['notes']}")

    # Monologue preview
    if data["monologue_preview"]:
        console.print("\n[bold]Monologue Preview:[/bold]")
        console.print(f"  [dim]{data['monologue_preview']}[/dim]")

    # Gallery
    if data["gallery"]:
        console.print("\n[bold]Gallery:[/bold]")
        gallery_table = Table(box=box.ROUNDED)
        gallery_table.add_column("ID", style="cyan")
        gallery_table.add_column("Piece #", justify="right")
        gallery_table.add_column("Strokes", justify="right")
        gallery_table.add_column("Created")

        for piece in data["gallery"]:
            gallery_table.add_row(
                piece["id"],
                str(piece["piece_number"]),
                str(piece["stroke_count"]),
                piece["created_at"][:19] if piece["created_at"] else "",
            )

        console.print(gallery_table)


# =============================================================================
# Workspace Commands
# =============================================================================

workspace_app = typer.Typer(help="Manage workspace filesystem")
app.add_typer(workspace_app, name="workspace")


async def _list_workspaces_async() -> list[dict[str, Any]]:
    """List all workspace directories with stats."""
    from code_monet.config import settings

    server_dir = FilePath(__file__).parent.parent
    base_dir = (server_dir / settings.workspace_base_dir).resolve()

    workspaces: list[dict[str, Any]] = []

    if not base_dir.exists():
        return workspaces

    for user_dir in sorted(base_dir.iterdir()):
        if not user_dir.is_dir():
            continue

        try:
            user_id = int(user_dir.name)
        except ValueError:
            continue

        workspace_file = user_dir / "workspace.json"
        gallery_dir = user_dir / "gallery"

        # Count gallery items
        gallery_count = 0
        if gallery_dir.exists():
            gallery_count = len([f for f in gallery_dir.iterdir() if f.suffix == ".json"])

        # Check workspace file
        has_workspace = workspace_file.exists()
        workspace_size = workspace_file.stat().st_size if has_workspace else 0

        workspaces.append(
            {
                "user_id": user_id,
                "path": str(user_dir),
                "has_workspace": has_workspace,
                "workspace_size": workspace_size,
                "gallery_count": gallery_count,
            }
        )

    return workspaces


@workspace_app.command("list")
def workspace_list() -> None:
    """List all workspace directories.

    Shows filesystem-level view of user workspaces.
    """
    try:
        workspaces = asyncio.run(_list_workspaces_async())
    except Exception as e:
        console.print(f"[red]Failed to list workspaces: {e}[/red]")
        raise typer.Exit(1) from e

    if not workspaces:
        console.print("[yellow]No workspaces found[/yellow]")
        return

    table = Table(title="Workspaces", box=box.ROUNDED)
    table.add_column("User ID", style="cyan", justify="right")
    table.add_column("Workspace", style="yellow")
    table.add_column("Size", justify="right")
    table.add_column("Gallery", style="magenta", justify="right")
    table.add_column("Path", style="dim")

    for ws in workspaces:
        has_ws = "[green]✓[/green]" if ws["has_workspace"] else "[red]✗[/red]"
        size_str = f"{ws['workspace_size']:,} B" if ws["workspace_size"] else "-"
        table.add_row(
            str(ws["user_id"]),
            has_ws,
            size_str,
            str(ws["gallery_count"]),
            ws["path"],
        )

    console.print(table)


# Entry point
if __name__ == "__main__":
    app()
