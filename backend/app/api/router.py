"""Collects every versioned API router in one place."""

from fastapi import APIRouter

from app.api.routes import entries, me

api_router = APIRouter()
api_router.include_router(me.router)
api_router.include_router(entries.router, prefix="/entries")

# More feature routers (recaps, prompts, ...) get included here as they're added.
