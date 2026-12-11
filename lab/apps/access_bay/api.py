"""Access Bay API: who the crew is, who is looking, and who holds which role.

Lists are paged and searchable so thousands of users stay cheap. List rows carry a masked
platform id; the full id comes only from a founder detail call. Role edits are all-or-nothing
and leave an audit row of ids and roles only."""

from __future__ import annotations

import asyncio
from typing import Any, Dict, List, Optional, Sequence, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, or_, select
from starlette.concurrency import run_in_threadpool

from api.telegram.profile import fetch_display_name
from constants import COMPANY_ROLES
from lab.auth import Actor, build_user_label, get_optional_actor, require_actor, require_token
from memory.db import create_id, open_db_session
from memory.models import RoleChange, User, UserChannel, UserRole
from memory.repository.users import get_roles, set_roles

router = APIRouter(prefix="/api", dependencies=[Depends(require_token)])
LOOKUPS_AT_ONCE = 5
DEFAULT_PAGE_SIZE = 25
MAX_PAGE_SIZE = 50
MAX_ROLE_CHANGES = 100


def list_founder_user_ids(db) -> set[str]:
    """Every user who currently holds founder. Tests may stub this on a shared database."""
    return set(db.scalars(select(UserRole.user_id).where(UserRole.role == "founder")).all())


class RolesBody(BaseModel):
    roles: List[str]

    @field_validator("roles")
    @classmethod
    def _check_known_roles(cls, roles: List[str]) -> List[str]:
        unknown = sorted(set(roles) - COMPANY_ROLES)
        if unknown:
            raise ValueError(f"unknown role: {unknown[0]}")
        return sorted(set(roles), key=("founder", "developer").index)


class RoleChangeItem(BaseModel):
    user_id: str
    roles: List[str]
    expected_roles: List[str]

    @field_validator("roles", "expected_roles")
    @classmethod
    def _check_known_roles(cls, roles: List[str]) -> List[str]:
        unknown = sorted(set(roles) - COMPANY_ROLES)
        if unknown:
            raise ValueError(f"unknown role: {unknown[0]}")
        return sorted(set(roles), key=("founder", "developer").index)


class BulkRolesBody(BaseModel):
    changes: List[RoleChangeItem] = Field(default_factory=list, max_length=MAX_ROLE_CHANGES)


def mask_platform_id(platform: str, platform_user_id: str) -> str:
    """A short, less personal form of a chat id for lists: `telegram ···4821`."""
    tip = (platform_user_id or "")[-4:] or "????"
    return f"{platform} ···{tip}"


def escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _find_telegram_chat_id(user_id: str) -> Optional[str]:
    with open_db_session() as db:
        return db.scalars(
            select(UserChannel.platform_user_id)
            .where(UserChannel.user_id == user_id, UserChannel.platform == "telegram")
            .order_by(UserChannel.created_at)
        ).first()


@router.get("/whoami")
async def read_whoami(actor: Actor = Depends(require_actor)) -> Dict[str, Any]:
    """Who is looking, plus their live Telegram name when Telegram has one. The name is not stored here."""
    chat_id = await run_in_threadpool(_find_telegram_chat_id, actor.user_id)
    display_name = await fetch_display_name(chat_id) if chat_id else None
    return {
        "user_id": actor.user_id,
        "label": actor.label,
        "roles": list(actor.roles),
        "display_name": display_name,
    }


def _load_channels_by_user(db, user_ids: Sequence[str]) -> Dict[str, List[UserChannel]]:
    if not user_ids:
        return {}
    rows = db.scalars(
        select(UserChannel).where(UserChannel.user_id.in_(user_ids)).order_by(UserChannel.created_at)
    ).all()
    by_user: Dict[str, List[UserChannel]] = {user_id: [] for user_id in user_ids}
    for channel in rows:
        by_user.setdefault(channel.user_id, []).append(channel)
    return by_user


def _load_roles_by_user(db, user_ids: Sequence[str]) -> Dict[str, List[str]]:
    if not user_ids:
        return {}
    rows = db.execute(select(UserRole.user_id, UserRole.role).where(UserRole.user_id.in_(user_ids))).all()
    by_user: Dict[str, set] = {user_id: set() for user_id in user_ids}
    for user_id, role in rows:
        by_user.setdefault(user_id, set()).add(role)
    return {
        user_id: [role for role in ("founder", "developer") if role in held]
        for user_id, held in by_user.items()
    }


def _build_list_row(
    user: User,
    channels: Sequence[UserChannel],
    roles: Sequence[str],
    *,
    reveal: bool,
) -> Dict[str, Any]:
    channel_rows = []
    for channel in channels:
        row: Dict[str, Any] = {
            "platform": channel.platform,
            "masked_id": mask_platform_id(channel.platform, channel.platform_user_id),
            "display_name": None,
        }
        if reveal:
            row["platform_user_id"] = channel.platform_user_id
        channel_rows.append(row)
    return {
        "user_id": user.id,
        "label": build_user_label(user, channels),
        "channels": channel_rows,
        "roles": list(roles),
        "created_at": user.created_at.isoformat() if user.created_at else None,
    }


def _visible_user_filter(actor: Actor, search: Optional[str], role: Optional[str]):
    """Shared filters for actors and crew lists. A non-founder always sees only themselves."""
    filters = []
    if not actor.is_founder:
        filters.append(User.id == actor.user_id)
    if role in COMPANY_ROLES:
        filters.append(User.id.in_(select(UserRole.user_id).where(UserRole.role == role)))
    needle = (search or "").strip()
    if needle:
        like = f"%{escape_like(needle)}%"
        matched_channels = select(UserChannel.user_id).where(
            UserChannel.platform_user_id.ilike(like, escape="\\")
        )
        filters.append(or_(User.id.ilike(like, escape="\\"), User.id.in_(matched_channels)))
    return filters


def _count_roles(db, actor: Actor, search: Optional[str]) -> Dict[str, int]:
    """How many visible users hold each role (and how many there are in all) for the filter chips."""
    base = _visible_user_filter(actor, search, None)
    total = int(db.scalar(select(func.count()).select_from(User).where(*base)) or 0)
    counts = {"all": total}
    for name in ("founder", "developer"):
        filters = _visible_user_filter(actor, search, name)
        counts[name] = int(db.scalar(select(func.count()).select_from(User).where(*filters)) or 0)
    return counts


def _list_users_page(
    db,
    actor: Actor,
    *,
    search: Optional[str],
    role: Optional[str],
    limit: int,
    offset: int,
    reveal: bool,
) -> Tuple[List[Dict[str, Any]], int, Dict[str, int]]:
    filters = _visible_user_filter(actor, search, role)
    total = int(db.scalar(select(func.count()).select_from(User).where(*filters)) or 0)
    users = db.scalars(
        select(User)
        .where(*filters)
        .order_by(User.created_at, User.id)
        .offset(max(0, offset))
        .limit(max(1, min(limit, MAX_PAGE_SIZE)))
    ).all()
    user_ids = [user.id for user in users]
    channels = _load_channels_by_user(db, user_ids)
    roles = _load_roles_by_user(db, user_ids)
    items = [
        _build_list_row(user, channels.get(user.id, []), roles.get(user.id, []), reveal=reveal)
        for user in users
    ]
    return items, total, _count_roles(db, actor, search)


async def attach_display_names(rows: List[Dict[str, Any]]) -> None:
    """Add each Telegram channel's name for the visible page only. Shown only, never saved."""
    telegram: List[Dict[str, Any]] = []
    with open_db_session() as db:
        for row in rows:
            for channel in row["channels"]:
                if channel["platform"] != "telegram":
                    continue
                chat_id = channel.get("platform_user_id")
                if not chat_id:
                    chat_id = db.scalars(
                        select(UserChannel.platform_user_id)
                        .where(
                            UserChannel.user_id == row["user_id"],
                            UserChannel.platform == "telegram",
                        )
                        .order_by(UserChannel.created_at)
                    ).first()
                if chat_id:
                    channel["_chat_id"] = chat_id
                    telegram.append(channel)

    gate = asyncio.Semaphore(LOOKUPS_AT_ONCE)

    async def read_one(chat_id: str):
        async with gate:
            return await fetch_display_name(chat_id)

    names = await asyncio.gather(*(read_one(c["_chat_id"]) for c in telegram))
    for channel, name in zip(telegram, names):
        channel["display_name"] = name
        channel.pop("_chat_id", None)


@router.get("/actors")
async def list_actors(
    search: Optional[str] = Query(default=None, max_length=200),
    role: Optional[str] = Query(default=None),
    limit: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    offset: int = Query(default=0, ge=0),
    _actor: Optional[Actor] = Depends(get_optional_actor),
) -> Dict[str, Any]:
    """One page of people an actor can be. The token is the lock; this lets you choose. Masked ids."""
    viewer = Actor(user_id="", label="", roles=("founder",))  # anyone with the token may page the roster

    def load():
        with open_db_session() as db:
            items, total, _counts = _list_users_page(
                db, viewer, search=search, role=role, limit=limit, offset=offset, reveal=False
            )
            return {
                "items": [
                    {
                        "user_id": row["user_id"],
                        "label": row["label"],
                        "roles": row["roles"],
                        "channels": [
                            {"platform": c["platform"], "masked_id": c["masked_id"]}
                            for c in row["channels"]
                        ],
                    }
                    for row in items
                ],
                "total": total,
                "offset": offset,
                "limit": limit,
            }

    return await run_in_threadpool(load)


@router.get("/crew")
async def list_crew(
    search: Optional[str] = Query(default=None, max_length=200),
    role: Optional[str] = Query(default=None),
    limit: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    offset: int = Query(default=0, ge=0),
    actor: Actor = Depends(require_actor),
) -> Dict[str, Any]:
    """One page of the crew the actor may see. Masked ids; names come live for this page only."""

    def load():
        with open_db_session() as db:
            return _list_users_page(
                db, actor, search=search, role=role, limit=limit, offset=offset, reveal=False
            )

    items, total, counts = await run_in_threadpool(load)
    await attach_display_names(items)
    return {
        "actor": actor.user_id,
        "can_edit_roles": actor.is_founder,
        "items": items,
        "total": total,
        "counts": counts,
        "offset": offset,
        "limit": limit,
    }


@router.get("/crew/changes")
def list_role_changes(
    limit: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    offset: int = Query(default=0, ge=0),
    actor: Actor = Depends(require_actor),
) -> Dict[str, Any]:
    """Founder-only audit of role edits. Ids and roles only; newest first."""
    if not actor.is_founder:
        raise HTTPException(403, "Only a founder can read role changes")
    with open_db_session() as db:
        total = int(db.scalar(select(func.count()).select_from(RoleChange)) or 0)
        rows = db.scalars(
            select(RoleChange)
            .order_by(RoleChange.created_at.desc(), RoleChange.id.desc())
            .offset(max(0, offset))
            .limit(max(1, min(limit, MAX_PAGE_SIZE)))
        ).all()
        # Mask the people named in the audit using their first channel, without revealing the full id.
        user_ids = {row.actor_user_id for row in rows} | {row.target_user_id for row in rows}
        channels = _load_channels_by_user(db, list(user_ids))

        def mask_user(user_id: str) -> str:
            chans = channels.get(user_id) or []
            if not chans:
                return user_id
            return mask_platform_id(chans[0].platform, chans[0].platform_user_id)

        items = [
            {
                "id": row.id,
                "actor_user_id": row.actor_user_id,
                "actor_masked": mask_user(row.actor_user_id),
                "target_user_id": row.target_user_id,
                "target_masked": mask_user(row.target_user_id),
                "old_roles": list(row.old_roles or []),
                "new_roles": list(row.new_roles or []),
                "created_at": row.created_at.isoformat() if row.created_at else None,
            }
            for row in rows
        ]
    return {"items": items, "total": total, "offset": offset, "limit": limit}


@router.get("/crew/{user_id}")
async def read_crew_member(user_id: str, actor: Actor = Depends(require_actor)) -> Dict[str, Any]:
    """Founder-only detail: the full platform ids for one person. A non-founder may only read themselves."""
    if not actor.is_founder and actor.user_id != user_id:
        raise HTTPException(404, "User not found")

    def load():
        with open_db_session() as db:
            user = db.get(User, user_id)
            if user is None:
                return None
            channels = _load_channels_by_user(db, [user_id]).get(user_id, [])
            roles = get_roles(db, user_id)
            return _build_list_row(user, channels, roles, reveal=True)

    row = await run_in_threadpool(load)
    if row is None:
        raise HTTPException(404, "User not found")
    await attach_display_names([row])
    return row


def _apply_role_changes(db, actor: Actor, changes: Sequence[RoleChangeItem]) -> List[Dict[str, Any]]:
    """Apply every change in one transaction, or none. Writes an audit row per change."""
    if not changes:
        return []
    if len(changes) > MAX_ROLE_CHANGES:
        raise HTTPException(400, f"At most {MAX_ROLE_CHANGES} role changes at once")

    # Read everyone we need once, including founders outside the batch for the last-founder rule.
    target_ids = [change.user_id for change in changes]
    if len(set(target_ids)) != len(target_ids):
        raise HTTPException(400, "Each user may appear only once in a batch")
    users = {user.id: user for user in db.scalars(select(User).where(User.id.in_(target_ids))).all()}
    for change in changes:
        if change.user_id not in users:
            raise HTTPException(404, "User not found")
        if not change.roles:
            raise HTTPException(400, "A user must hold at least one role")
        current = get_roles(db, change.user_id)
        if current != list(change.expected_roles):
            raise HTTPException(409, "Roles changed since you loaded them. Refresh and try again.")

    # After the batch, at least one founder must remain across the whole company.
    all_founder_ids = list_founder_user_ids(db)
    for change in changes:
        if "founder" in change.expected_roles:
            all_founder_ids.discard(change.user_id)
        if "founder" in change.roles:
            all_founder_ids.add(change.user_id)
    if not all_founder_ids:
        raise HTTPException(409, "At least one founder must remain")

    results = []
    for change in changes:
        old_roles = get_roles(db, change.user_id)
        new_roles = set_roles(db, change.user_id, change.roles)
        db.add(
            RoleChange(
                id=create_id("rch"),
                actor_user_id=actor.user_id,
                target_user_id=change.user_id,
                old_roles=old_roles,
                new_roles=new_roles,
            )
        )
        channels = _load_channels_by_user(db, [change.user_id]).get(change.user_id, [])
        results.append(_build_list_row(users[change.user_id], channels, new_roles, reveal=False))
    db.flush()
    return results


@router.put("/crew/roles")
def edit_roles_bulk(body: BulkRolesBody, actor: Actor = Depends(require_actor)) -> Dict[str, Any]:
    """Founders only. Apply many role edits all at once, or none of them."""
    if not actor.is_founder:
        raise HTTPException(403, "Only a founder can change roles")
    with open_db_session() as db:
        items = _apply_role_changes(db, actor, body.changes)
    return {"items": items}


@router.put("/crew/{user_id}/roles")
def edit_roles(user_id: str, body: RolesBody, actor: Actor = Depends(require_actor)) -> Dict[str, Any]:
    """Founders only. Replaces one user's roles. Shares the bulk path so the last-founder rule stays one place."""
    if not actor.is_founder:
        raise HTTPException(403, "Only a founder can change roles")
    with open_db_session() as db:
        current = get_roles(db, user_id)
        items = _apply_role_changes(
            db,
            actor,
            [RoleChangeItem(user_id=user_id, roles=body.roles, expected_roles=current)],
        )
    return items[0]
