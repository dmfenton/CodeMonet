"""User gallery endpoints."""

from typing import Any

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession

from code_monet.auth.dependencies import CurrentUser
from code_monet.db import get_session, repository, write_transaction
from code_monet.prerender import prerender_scheduler
from code_monet.routes.canvas import get_user_state
from code_monet.types import get_style_config
from code_monet.workspace.gallery import parse_gallery_piece, parse_piece_id, piece_detail_fields

router = APIRouter()


@router.get("/gallery")
async def get_gallery_list(user: CurrentUser) -> list[dict[str, Any]]:
    """Get user's gallery pieces."""
    state = await get_user_state(user)
    entries = await state.list_gallery()
    return [entry.model_dump() for entry in entries]


@router.get("/gallery/{piece_number}/strokes")
async def get_gallery_piece_strokes(piece_number: int, user: CurrentUser) -> dict[str, Any]:
    """Get strokes for a gallery piece (read-only, no workspace mutation)."""
    state = await get_user_state(user)
    data = await state.gallery_piece_data(piece_number)
    if data is None:
        raise HTTPException(status_code=404, detail="Piece not found")
    try:
        strokes, drawing_style, width, height = parse_gallery_piece(data)
    except (KeyError, ValueError) as e:
        raise HTTPException(status_code=404, detail="Piece not found") from e
    style_config = get_style_config(drawing_style)
    raster = state.raster_final(data)
    return {
        **piece_detail_fields(data, user.id, raster=raster is not None),
        "strokes": [s.model_dump() for s in strokes],
        "piece_number": piece_number,
        "canvas_width": width,
        "canvas_height": height,
        "drawing_style": drawing_style.value,
        "style_config": style_config.model_dump(),
        "format": "raster" if raster else "strokes",
        "image_url": f"/painting-assets/{user.id}/{raster[0]}/final.png" if raster else None,
    }


@router.get("/gallery/thumbnail/{piece_id}.png")
async def get_gallery_thumbnail(piece_id: str, user: CurrentUser) -> Response:
    """Get gallery piece as thumbnail PNG. Requires auth.

    Args:
        piece_id: Gallery piece ID like "piece_000001"

    Returns:
        PNG image of the piece with long cache headers.
    """
    piece_number = parse_piece_id(piece_id)
    if piece_number is None:
        raise HTTPException(status_code=400, detail="Invalid piece_id format")

    state = await get_user_state(user)
    png_bytes = await state.gallery_thumbnail(piece_number)
    if png_bytes is None:
        raise HTTPException(status_code=404, detail="Piece not found")
    return Response(
        content=png_bytes,
        media_type="image/png",
        headers={"Cache-Control": "public, max-age=604800, immutable"},
    )


@router.get("/settings/gallery")
async def get_gallery_settings(user: CurrentUser) -> dict[str, Any]:
    """Get user's gallery visibility settings."""
    async with get_session() as session:
        db_user = await repository.get_user_by_id(session, user.id)
        if not db_user:
            raise HTTPException(status_code=404, detail="User not found")
        return {"gallery_public": db_user.gallery_public}


@router.put("/settings/gallery")
async def update_gallery_settings(
    user: CurrentUser,
    gallery_public: bool = Body(..., embed=True),
) -> dict[str, Any]:
    """Update user's gallery visibility settings."""

    async def update(session: AsyncSession) -> bool:
        return await repository.set_gallery_public(session, user.id, gallery_public)

    if not await write_transaction(update):
        raise HTTPException(status_code=404, detail="User not found")
    # The public site lists exactly the public galleries.
    prerender_scheduler.request()
    return {"gallery_public": gallery_public}
