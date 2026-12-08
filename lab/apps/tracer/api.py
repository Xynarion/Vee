"""Tracer API: the turns Vee has handled, and what happened inside each one."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from lab.auth import Actor, require_actor, require_token
from lab.repository.tracer_reads import (
    DEFAULT_PAGE_SIZE,
    MAX_PAGE_SIZE,
    Viewer,
    count_turns,
    get_turn,
    list_turns,
)
from memory.db import open_db_session

router = APIRouter(prefix="/api/tracer", dependencies=[Depends(require_token)])


def _make_viewer(actor: Actor) -> Viewer:
    return Viewer(user_id=actor.user_id, roles=actor.roles)


@router.get("/turns")
def read_turns(
    search: Optional[str] = Query(default=None, max_length=200),
    limit: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    offset: int = Query(default=0, ge=0),
    actor: Actor = Depends(require_actor),
) -> Dict[str, Any]:
    """One page of turns, newest first, and how many there are in all for this search."""
    viewer = _make_viewer(actor)
    with open_db_session() as db:
        rows: List[Dict[str, Any]] = list_turns(db, viewer, search=search, limit=limit, offset=offset)
        total = count_turns(db, viewer, search=search)
    return {"turns": rows, "total": total, "offset": offset, "limit": limit}


@router.get("/turns/{turn_id}")
def read_turn(turn_id: str, actor: Actor = Depends(require_actor)) -> Dict[str, Any]:
    with open_db_session() as db:
        detail = get_turn(db, _make_viewer(actor), turn_id)
    if detail is None:
        # Same answer for "missing" and "not yours", so nothing leaks.
        raise HTTPException(404, "Turn not found")
    return detail
