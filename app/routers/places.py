from typing import Any

from fastapi import APIRouter, HTTPException

from app.services import cached_places

router = APIRouter()


@router.get("/suggested")
async def get_suggested_places() -> list[dict[str, Any]]:
    places = cached_places.load_cached_places()
    if not places:
        raise HTTPException(503, "Suggested places unavailable. Please try again later.")
    return places
