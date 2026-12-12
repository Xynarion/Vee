#!/usr/bin/env python3
"""One-time cleanup of leftover pytest users on the live progress_memory database.

Keeps the founder account and every numeric Telegram identity.
Never truncates the live users table.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import bindparam, create_engine, text
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

FOUNDER_USER_ID = "usr_f74b6c8e2f0148da"
FOUNDER_TELEGRAM_ID = "6980170975"
TEST_PREFIXES = (
    "tg_test_user_",
    "tg_fresh_",
    "tg_profile_",
    "tg_browser_",
    "mem_",
    "insp_",
    "tr_",
    "clerk_",
    "cmt_",
    "m3_",
    "m5_",
    "live_",
    "wf_",
    "nobody_",
    "parent_",
    "other_",
    "owner_",
    "stranger_",
)


def fail(message: str) -> None:
    print(f"clear_live_test_users: {message}", file=sys.stderr)
    sys.exit(1)


def is_numeric_platform_id(platform_user_id: str) -> bool:
    return bool(platform_user_id) and platform_user_id.isdigit()


def is_test_platform_id(platform_user_id: str) -> bool:
    return any(platform_user_id.startswith(prefix) for prefix in TEST_PREFIXES)


def load_live_url() -> str:
    load_dotenv(ROOT / ".env")
    url = (os.getenv("DATABASE_URL") or "").strip()
    if not url:
        fail("DATABASE_URL is not set.")
    name = make_url(url).database or ""
    if name.endswith("_test") or name != "progress_memory":
        fail(f"refusing to clean database {name!r}; expected progress_memory.")
    return url


def find_cleanup_targets(conn) -> tuple[list[dict], list[dict]]:
    rows = conn.execute(
        text(
            """
            SELECT u.id AS user_id, uc.platform_user_id
            FROM users u
            LEFT JOIN user_channels uc ON uc.user_id = u.id
            ORDER BY u.id, uc.platform_user_id
            """
        )
    ).mappings()

    by_user: dict[str, list[str | None]] = {}
    for row in rows:
        by_user.setdefault(row["user_id"], []).append(row["platform_user_id"])

    targets: list[dict] = []
    skipped: list[dict] = []
    for user_id, channel_ids in by_user.items():
        ids = [value for value in channel_ids if value]
        record = {"user_id": user_id, "platform_user_ids": ids}
        if user_id == FOUNDER_USER_ID or FOUNDER_TELEGRAM_ID in ids:
            continue
        if any(is_numeric_platform_id(value) for value in ids):
            continue
        if ids and all(is_test_platform_id(value) for value in ids):
            targets.append(record)
            continue
        skipped.append(record)
    return targets, skipped


def delete_test_users(conn, user_ids: list[str]) -> None:
    if not user_ids:
        return

    def run(sql: str) -> None:
        conn.execute(text(sql).bindparams(bindparam("ids", expanding=True)), {"ids": user_ids})

    run(
        """
        DELETE FROM trace_operations
        WHERE turn_id IN (SELECT id FROM trace_turns WHERE user_id IN :ids)
        """
    )
    run("DELETE FROM trace_turns WHERE user_id IN :ids")
    run(
        """
        DELETE FROM items_history
        WHERE item_id IN (SELECT id FROM items WHERE user_id IN :ids)
        """
    )
    run("UPDATE items SET parent_id = NULL WHERE user_id IN :ids")
    run("DELETE FROM items WHERE user_id IN :ids")
    run("DELETE FROM messages WHERE user_id IN :ids")
    run("DELETE FROM recurrence_rules WHERE user_id IN :ids")
    run("DELETE FROM user_roles WHERE user_id IN :ids")
    run("DELETE FROM role_changes WHERE actor_user_id IN :ids OR target_user_id IN :ids")
    run(
        """
        UPDATE prompt_calibration_experiments
        SET user_id = NULL
        WHERE user_id IN :ids
        """
    )
    run("DELETE FROM user_channels WHERE user_id IN :ids")
    run("DELETE FROM users WHERE id IN :ids")


def assert_founder_kept(conn) -> None:
    founder = conn.execute(
        text("SELECT id FROM users WHERE id = :id"),
        {"id": FOUNDER_USER_ID},
    ).scalar()
    telegram = conn.execute(
        text(
            """
            SELECT platform_user_id
            FROM user_channels
            WHERE user_id = :id AND platform_user_id = :telegram
            """
        ),
        {"id": FOUNDER_USER_ID, "telegram": FOUNDER_TELEGRAM_ID},
    ).scalar()
    if founder != FOUNDER_USER_ID or telegram != FOUNDER_TELEGRAM_ID:
        fail("founder account is missing after cleanup.")

    remaining = conn.execute(
        text(
            """
            SELECT u.id, uc.platform_user_id
            FROM users u
            JOIN user_channels uc ON uc.user_id = u.id
            ORDER BY u.id
            """
        )
    ).all()
    print("remaining users:")
    for user_id, platform_user_id in remaining:
        print(f"  {user_id} {platform_user_id}")


def main() -> None:
    apply = "--apply" in sys.argv
    url = load_live_url()
    engine = create_engine(url, pool_pre_ping=True)
    try:
        with engine.begin() as conn:
            name = conn.execute(text("SELECT current_database()")).scalar()
            if str(name).endswith("_test") or name != "progress_memory":
                fail(f"connected to {name!r}; expected progress_memory.")

            targets, skipped = find_cleanup_targets(conn)
            print(f"candidates: {len(targets)}")
            for row in targets:
                print(f"  {row['user_id']} {' '.join(row['platform_user_ids'])}")
            if skipped:
                print(f"skipped: {len(skipped)}")
                for row in skipped:
                    print(f"  {row['user_id']} {' '.join(row['platform_user_ids']) or '(no channel)'}")

            if not apply:
                print("dry run only. Pass --apply to delete the candidates.")
                return

            delete_test_users(conn, [row["user_id"] for row in targets])
            assert_founder_kept(conn)
            remaining = conn.execute(text("SELECT COUNT(*) FROM users")).scalar()
            print(f"deleted {len(targets)} leftover test users. remaining users: {remaining}")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
