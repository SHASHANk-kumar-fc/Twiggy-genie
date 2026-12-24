import time
from collections import defaultdict, deque
from typing import Annotated

from fastapi import Depends, Request
from fastapi.concurrency import run_in_threadpool
from mcp.server.auth.provider import AccessToken
from sqlalchemy.orm import Session

from app.core.db import get_db, transaction
from app.core.errors import TwiggyError
from app.models import User
from app.services import auth_service


def _find_user(token: str) -> str | None:
    with transaction() as db:
        return auth_service.user_id_for_token(db, token)


class UserTokenVerifier:
    """MCP asks this for every request. None becomes a clean 401."""

    async def verify_token(self, token: str) -> AccessToken | None:
        user_id = await run_in_threadpool(_find_user, token)
        return AccessToken(token=token, client_id=user_id, scopes=[]) if user_id else None


def bearer_token(request: Request) -> str:
    kind, _, token = request.headers.get("Authorization", "").partition(" ")
    if kind.lower() != "bearer" or not token:
        raise TwiggyError("NOT_LOGGED_IN", "Log in first.", 401)
    return token


def current_user(
    token: Annotated[str, Depends(bearer_token)], db: Annotated[Session, Depends(get_db)]
) -> User:
    user_id = auth_service.user_id_for_token(db, token)
    user = db.get(User, user_id) if user_id else None
    if user is None:
        raise TwiggyError("NOT_LOGGED_IN", "Your login has expired. Log in again.", 401)
    return user


def current_user_id(token: Annotated[str, Depends(bearer_token)]) -> str:
    """For work that opens its own transactions, such as streaming a chat.
    It finishes with the database before that work starts."""
    if user_id := _find_user(token):
        return user_id
    raise TwiggyError("NOT_LOGGED_IN", "Your login has expired. Log in again.", 401)


class RateLimit:
    """At most `count` calls a minute from one address."""

    def __init__(self, count: int) -> None:
        self.count = count
        self.calls: dict[str, deque[float]] = defaultdict(deque)

    def __call__(self, request: Request) -> None:
        who = request.client.host if request.client else "unknown"
        calls, t = self.calls[who], time.monotonic()
        while calls and calls[0] < t - 60:
            calls.popleft()
        if len(calls) >= self.count:
            raise TwiggyError("TOO_MANY_REQUESTS", "Wait a minute and try again.", 429)
        calls.append(t)
