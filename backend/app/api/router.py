"""Collects every versioned API router in one place."""

from fastapi import APIRouter

api_router = APIRouter()

# Feature routers (entries, recaps, ...) get included here as they're added:
#   api_router.include_router(entries.router, prefix="/entries")
