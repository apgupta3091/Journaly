"""The signed-in user's own profile."""

from fastapi import APIRouter

from app.auth.dependencies import CurrentUser
from app.schemas.user import UserResponse

router = APIRouter(tags=["me"])


@router.get("/me")
async def read_me(user: CurrentUser) -> UserResponse:
    return UserResponse.model_validate(user)
