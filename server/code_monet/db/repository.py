"""Repository layer for database CRUD operations."""

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from code_monet.db.models import CanvasShare, User


def _ensure_utc(dt: datetime) -> datetime:
    """Ensure datetime is UTC-aware (SQLite stores naive datetimes)."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt


# =============================================================================
# User Repository
# =============================================================================


# Sign-in is Fenton Identity's (docs/auth.md): a user row maps a platform subject to its workspace and
# holds no usable password. The column stays until a migration drops it.
NO_PASSWORD = "!"


async def create_user(session: AsyncSession, email: str) -> User:
    """Create a new user."""
    user = User(email=email, password_hash=NO_PASSWORD)
    session.add(user)
    await session.flush()
    return user


async def get_user_by_id(session: AsyncSession, user_id: str) -> User | None:
    """Get user by ID (UUID string)."""
    result = await session.execute(select(User).where(User.id == user_id))
    return result.scalar_one_or_none()


async def get_user_by_email(session: AsyncSession, email: str) -> User | None:
    """Get user by email."""
    result = await session.execute(select(User).where(User.email == email))
    return result.scalar_one_or_none()


async def deactivate_user(session: AsyncSession, user_id: str) -> bool:
    """Deactivate a user account. Returns True if user existed."""
    user = await get_user_by_id(session, user_id)
    if user:
        user.is_active = False
        return True
    return False


async def list_users(session: AsyncSession, active_only: bool = True) -> list[User]:
    """List all users, optionally filtering to active only."""
    query = select(User).order_by(User.id)
    if active_only:
        query = query.where(User.is_active == True)  # noqa: E712
    result = await session.execute(query)
    return list(result.scalars().all())


async def list_users_with_public_gallery(session: AsyncSession) -> list[User]:
    """List all active users who have opted into public gallery."""
    query = (
        select(User)
        .where(User.is_active == True)  # noqa: E712
        .where(User.gallery_public == True)  # noqa: E712
        .order_by(User.created_at.desc())
    )
    result = await session.execute(query)
    return list(result.scalars().all())


async def set_gallery_public(session: AsyncSession, user_id: str, public: bool) -> bool:
    """Set user's gallery public visibility. Returns True if user existed."""
    user = await get_user_by_id(session, user_id)
    if user:
        user.gallery_public = public
        return True
    return False


# =============================================================================
# Canvas Share Repository
# =============================================================================


async def create_canvas_share(
    session: AsyncSession,
    token: str,
    user_id: str,
    piece_number: int,
    title: str | None = None,
) -> CanvasShare:
    """Create a new canvas share."""
    share = CanvasShare(
        token=token,
        user_id=user_id,
        piece_number=piece_number,
        title=title,
    )
    session.add(share)
    await session.flush()
    return share


async def get_canvas_share(session: AsyncSession, token: str) -> CanvasShare | None:
    """Get canvas share by token."""
    result = await session.execute(select(CanvasShare).where(CanvasShare.token == token))
    return result.scalar_one_or_none()


async def get_canvas_share_by_user_piece(
    session: AsyncSession, user_id: str, piece_number: int
) -> CanvasShare | None:
    """Get canvas share by user and piece number."""
    result = await session.execute(
        select(CanvasShare).where(
            CanvasShare.user_id == user_id,
            CanvasShare.piece_number == piece_number,
        )
    )
    return result.scalar_one_or_none()


async def list_user_shares(session: AsyncSession, user_id: str) -> list[CanvasShare]:
    """List all shares for a user."""
    result = await session.execute(
        select(CanvasShare)
        .where(CanvasShare.user_id == user_id)
        .order_by(CanvasShare.created_at.desc())
    )
    return list(result.scalars().all())


async def delete_canvas_share(session: AsyncSession, token: str, user_id: str) -> bool:
    """Delete a canvas share. Returns True if deleted, False if not found or not owned."""
    share = await get_canvas_share(session, token)
    if share is None or share.user_id != user_id:
        return False
    await session.delete(share)
    return True
