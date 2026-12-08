"""Authentication API routes.

Sign-in belongs to Fenton Identity (docs/auth.md); these routes only describe the signed-in user.
"""

import logging

from fastapi import APIRouter

from code_monet.auth.dependencies import CurrentUser
from code_monet.auth.schemas import MessageResponse, UserResponse

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])


@router.get("/me", response_model=UserResponse)
async def get_me(user: CurrentUser) -> UserResponse:
    """Get current user info."""
    return UserResponse(id=user.id, email=user.email, is_active=user.is_active)


@router.post("/logout", response_model=MessageResponse)
async def logout(user: CurrentUser) -> MessageResponse:
    """Log out current user.

    Note: With JWT, logout is handled client-side by discarding tokens.
    This endpoint exists for API consistency and future token blacklisting.
    """
    logger.info(f"User logged out: {user.email} (id={user.id})")
    return MessageResponse(message="Logged out successfully")
