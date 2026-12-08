"""Pydantic schemas for authentication endpoints."""

from pydantic import BaseModel


class UserResponse(BaseModel):
    """Response with user info."""

    id: str
    email: str
    is_active: bool


class MessageResponse(BaseModel):
    """Generic message response."""

    message: str
