"""Collects every versioned API router in one place."""

from fastapi import APIRouter

from app.api.routes import me

api_router = APIRouter()
api_router.include_router(me.router)

# Feature routers (entries, recaps, ...) get included here as they're added:
#   api_router.include_router(entries.router, prefix="/entries")
