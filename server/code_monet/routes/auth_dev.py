"""Development authentication endpoints."""

from fastapi import APIRouter, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from code_monet.config import settings
from code_monet.db import User, repository, write_transaction

router = APIRouter()


@router.get("/auth/dev-token")
async def get_dev_token() -> dict[str, str]:
    """Generate a dev token for testing (dev mode only)."""
    if not settings.dev_mode:
        raise HTTPException(status_code=403, detail="Dev tokens only available in dev mode")

    from code_monet.auth.jwt import create_access_token

    # Get or create a dev user
    async def get_or_create(session: AsyncSession) -> User:
        dev_email = "dev@local.test"
        existing = await repository.get_user_by_email(session, dev_email)
        return existing or await repository.create_user(session, dev_email)

    dev_user = await write_transaction(get_or_create)

    token = create_access_token(dev_user.id, dev_user.email)
    return {"access_token": token, "user_id": str(dev_user.id)}
