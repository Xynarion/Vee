"""Overwatch API: real rows dressed as ISR targets on a fake map."""

from __future__ import annotations

import hashlib
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends
from sqlalchemy import select

from lab.auth import Actor, require_actor, require_token
from lab.models.tracer import TraceTurn
from memory.db import open_db_session
from memory.models import Item, Message, RecurrenceRule

router = APIRouter(prefix="/api/overwatch", dependencies=[Depends(require_token)])

TARGET_CAP = 36
PREVIEW_CHARS = 48


def _hash_unit(seed: str) -> float:
    """Stable 0..1 from an id, so a target keeps its map seat across refreshes."""
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()
    return int(digest[:8], 16) / 0xFFFFFFFF


def _clip(text: str) -> str:
    flat = " ".join((text or "").split())
    if len(flat) <= PREVIEW_CHARS:
        return flat
    return flat[: PREVIEW_CHARS - 1] + "…"


def _build_target(
    *,
    kind: str,
    ref: str,
    label: str,
    detail: str,
    user_id: Optional[str] = None,
) -> Dict[str, Any]:
    node_id = f"{kind}:{ref}"
    return {
        "id": node_id,
        "kind": kind,
        "label": label,
        "detail": detail,
        "user_id": user_id,
        "x": round(0.08 + _hash_unit(node_id + ":x") * 0.84, 4),
        "y": round(0.12 + _hash_unit(node_id + ":y") * 0.76, 4),
    }


def _list_targets(actor: Actor) -> List[Dict[str, Any]]:
    """Pull a short mixed set of live objects the actor may see."""
    founder = actor.is_founder
    targets: List[Dict[str, Any]] = []

    with open_db_session() as db:
        msg_q = select(Message).where(Message.role == "user").order_by(Message.created_at.desc()).limit(12)
        if not founder:
            msg_q = msg_q.where(Message.user_id == actor.user_id)
        for row in db.scalars(msg_q).all():
            targets.append(
                _build_target(
                    kind="signal",
                    ref=row.id,
                    label="SIGNAL",
                    detail=_clip(row.text),
                    user_id=row.user_id,
                )
            )

        item_q = select(Item).order_by(Item.updated_at.desc()).limit(12)
        if not founder:
            item_q = item_q.where(Item.user_id == actor.user_id)
        for row in db.scalars(item_q).all():
            targets.append(
                _build_target(
                    kind="object",
                    ref=row.id,
                    label=str(row.type or "object").upper(),
                    detail=_clip(row.title or row.id),
                    user_id=row.user_id,
                )
            )

        rule_q = (
            select(RecurrenceRule)
            .where(RecurrenceRule.status == "active")
            .order_by(RecurrenceRule.updated_at.desc())
            .limit(8)
        )
        if not founder:
            rule_q = rule_q.where(RecurrenceRule.user_id == actor.user_id)
        for row in db.scalars(rule_q).all():
            targets.append(
                _build_target(
                    kind="commitment",
                    ref=row.id,
                    label="COMMITMENT",
                    detail=_clip(row.title or row.pattern or row.id),
                    user_id=row.user_id,
                )
            )

        turn_q = select(TraceTurn).order_by(TraceTurn.started_at.desc()).limit(10)
        if not founder:
            turn_q = turn_q.where(TraceTurn.user_id == actor.user_id)
        for row in db.scalars(turn_q).all():
            targets.append(
                _build_target(
                    kind="case",
                    ref=row.id,
                    label=f"CASE · {row.status}".upper(),
                    detail=_clip(row.preview or row.id),
                    user_id=row.user_id,
                )
            )

    # Stable-ish mix: keep at most TARGET_CAP, prefer variety by round-robin kinds.
    by_kind: Dict[str, List[Dict[str, Any]]] = {}
    for t in targets:
        by_kind.setdefault(t["kind"], []).append(t)
    mixed: List[Dict[str, Any]] = []
    while len(mixed) < TARGET_CAP and any(by_kind.values()):
        for kind in list(by_kind.keys()):
            bucket = by_kind.get(kind) or []
            if not bucket:
                by_kind.pop(kind, None)
                continue
            mixed.append(bucket.pop(0))
            if len(mixed) >= TARGET_CAP:
                break
    return mixed


@router.get("/targets")
def read_targets(actor: Actor = Depends(require_actor)) -> Dict[str, Any]:
    """ISR contacts for the Overwatch pass. Positions are fake; the rows are real."""
    targets = _list_targets(actor)
    return {"targets": targets, "count": len(targets)}
