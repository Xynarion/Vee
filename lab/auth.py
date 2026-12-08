"""Lab access: one shared token to get in, and an actor to say who is looking.

Every Lab API request needs `Authorization: Bearer <LAB_ACCESS_TOKEN>`.
Tracer and role requests also need `X-Lab-User-Id`, the actor. The token is the lock;
the actor decides what the screen shows (founders see everything, others only themselves).
"""

from __future__ import annotations

import asyncio
import os
import secrets
import time
from dataclasses import dataclass
from typing import Dict, Optional, Sequence, Tuple

from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy import select

from memory.db import open_db_session
from memory.models import User, UserChannel
from memory.repository.users import get_roles

TOKEN_ENV = "LAB_ACCESS_TOKEN"


def get_access_token() -> str:
    return (os.getenv(TOKEN_ENV) or "").strip()


def check_token_matches(candidate: Optional[str]) -> bool:
    """True only when a token is configured and the candidate equals it (constant time)."""
    expected = get_access_token()
    if not expected or not candidate:
        return False
    return secrets.compare_digest(candidate.encode("utf-8"), expected.encode("utf-8"))


def _read_bearer(authorization: Optional[str]) -> Optional[str]:
    if not authorization:
        return None
    scheme, _, value = authorization.partition(" ")
    if scheme.lower() != "bearer" or not value.strip():
        return None
    return value.strip()


def require_token(authorization: Optional[str] = Header(default=None)) -> None:
    """Dependency: the request must carry the Lab token."""
    if not get_access_token():
        raise HTTPException(503, f"The Lab is locked: {TOKEN_ENV} is not set on the server")
    if not check_token_matches(_read_bearer(authorization)):
        raise HTTPException(401, "Invalid or missing Lab token")


# --- throttling wrong guesses ---------------------------------------------------

FREE_TRIES = 3
MAX_PAUSE_S = 5.0
_FAILURES: Dict[str, Tuple[int, float]] = {}
_FORGET_AFTER_S = 15 * 60


def pause_for(failures: int) -> float:
    """After a few wrong tries, each further one waits a little longer."""
    if failures <= FREE_TRIES:
        return 0.0
    return min(MAX_PAUSE_S, float(failures - FREE_TRIES))


async def _sleep(seconds: float) -> None:  # replaced in tests
    await asyncio.sleep(seconds)


def _read_client_key(request: Request) -> str:
    return request.client.host if request.client else "unknown"


async def check_login(request: Request, candidate: Optional[str]) -> bool:
    """Check a typed token. A wrong one costs a growing pause and reveals nothing."""
    key = _read_client_key(request)
    now = time.monotonic()
    count, last = _FAILURES.get(key, (0, now))
    if now - last > _FORGET_AFTER_S:
        count = 0
    if check_token_matches(candidate):
        _FAILURES.pop(key, None)
        return True
    count += 1
    _FAILURES[key] = (count, now)
    wait = pause_for(count)
    if wait:
        await _sleep(wait)
    return False


def reset_login_failures() -> None:
    _FAILURES.clear()


# --- the actor ------------------------------------------------------------------


@dataclass(frozen=True)
class Actor:
    user_id: str
    label: str
    roles: Tuple[str, ...]

    @property
    def is_founder(self) -> bool:
        return "founder" in self.roles


def build_user_label(user: User, channels: Sequence[UserChannel]) -> str:
    if user.name:
        return str(user.name)
    for channel in channels:
        return f"{channel.platform}:{channel.platform_user_id}"
    return str(user.id)


def get_optional_actor(x_lab_user_id: Optional[str] = Header(default=None)) -> Optional[Actor]:
    """Dependency: who is looking, when the request says. An unknown id is refused."""
    user_id = (x_lab_user_id or "").strip()
    if not user_id:
        return None
    with open_db_session() as db:
        user = db.get(User, user_id)
        if user is None:
            raise HTTPException(403, "Unknown actor")
        channels = db.scalars(
            select(UserChannel).where(UserChannel.user_id == user_id).order_by(UserChannel.created_at)
        ).all()
        return Actor(user_id=user.id, label=build_user_label(user, channels), roles=tuple(get_roles(db, user.id)))


def require_actor(actor: Optional[Actor] = Depends(get_optional_actor)) -> Actor:
    """Dependency: this request must say who is looking (X-Lab-User-Id)."""
    if actor is None:
        raise HTTPException(400, "X-Lab-User-Id is required: pick an actor in Access Bay")
    return actor
