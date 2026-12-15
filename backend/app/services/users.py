"""User lookup and first-time creation."""

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.tokens import TokenClaims
from app.models import User


async def get_or_create_user(session: AsyncSession, claims: TokenClaims) -> User:
    """Return the user for a verified token, creating the row on their first request.

    Cognito owns sign-up, so there's no "register" endpoint: a user exists in Cognito first
    and gets a row here the first time they call the API.

    The common case is a single SELECT. Creation uses INSERT ... ON CONFLICT DO NOTHING, so
    two simultaneous first requests can't both insert (or fail on the unique constraint):
    the second one waits for the first, then finds the row.
    """
    user = await _find(session, claims.sub)
    if user is None:
        await session.execute(
            insert(User)
            .values(cognito_sub=claims.sub, email=claims.email)
            .on_conflict_do_nothing(index_elements=[User.cognito_sub])
        )
        user = await _find(session, claims.sub)
        if user is None:  # impossible unless the row was deleted in between
            raise RuntimeError("user row vanished during creation")
        await session.commit()
    elif claims.email and user.email != claims.email:
        # Keep the stored email in sync with Cognito when the token carries one.
        user.email = claims.email
        await session.commit()
    return user


async def _find(session: AsyncSession, cognito_sub: str) -> User | None:
    result = await session.scalar(select(User).where(User.cognito_sub == cognito_sub))
    return result
