#!/usr/bin/env python3
"""Create .env from .env.example with fresh random secrets, or rotate some of them.

    python3 scripts/make_env.py                        # first time: create .env
    python3 scripts/make_env.py --rotate               # new values for every rotatable secret
    python3 scripts/make_env.py --rotate LAB_ACCESS_TOKEN

What creating does
- Generates POSTGRES_PASSWORD, LAB_ACCESS_TOKEN, and TELEGRAM_WEBHOOK_SECRET
  with the operating system's secure random source.
- Builds DATABASE_URL from the same password.
- Asks for keys other services issue (hidden input for secrets; press Enter to skip and fill in later).
- Copies everything else from .env.example unchanged.

What rotating does
- Replaces only the named secrets in the existing .env, in place. Every other line stays as it is,
  including the bot token, the Together key, and WEBHOOK_URL.
- Rotatable: LAB_ACCESS_TOKEN, TELEGRAM_WEBHOOK_SECRET.
- The running app and Lab keep the old values until they restart. Restart them to apply the new ones.
- Restarting the app also re-registers the Telegram webhook with the new TELEGRAM_WEBHOOK_SECRET.
- Anyone logged in to the Lab must log in again with the new token.
- Company Mini App login is Telegram initData (no rotatable inspector token).

What it never does
- It never prints, logs, or keeps a generated secret anywhere except the .env file.
- Creating never overwrites an existing .env. Postgres only reads its password when the data volume is first
  created, so replacing the password under a live database would lock the app out. If you really want
  a fresh start, delete .env yourself (and the Postgres volume with `docker compose down -v`).
- POSTGRES_PASSWORD is never rotated here. The database keeps its own copy. Change it inside Postgres
  first, then update POSTGRES_PASSWORD and DATABASE_URL in .env yourself.
- Rotation writes a new file next to .env and swaps it in, so a failure leaves the old .env intact.
- The file is created readable by you only (mode 600).
"""

from __future__ import annotations

import argparse
import getpass
import os
import re
import secrets
import sys
import tempfile
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / ".env.example"
TARGET = ROOT / ".env"

# Made here, from the secure random source.
GENERATED = ("POSTGRES_PASSWORD", "LAB_ACCESS_TOKEN", "TELEGRAM_WEBHOOK_SECRET")

# Secrets that --rotate may replace. POSTGRES_PASSWORD is deliberately absent (see the docstring).
ROTATABLE = ("LAB_ACCESS_TOKEN", "TELEGRAM_WEBHOOK_SECRET")

# Issued by someone else, so we can only ask for them. (key, hidden, what to tell the user)
ASKED = (
    ("TELEGRAM_BOT_TOKEN", True, "Telegram bot token from @BotFather"),
    ("TOGETHER_API_KEY", True, "Together API key (empty keeps Lab on mock when provider is together)"),
    ("WEBHOOK_URL", False, "Public HTTPS origin of your tunnel, no path (for example https://x.ngrok-free.app)"),
)

LINE = re.compile(r"^([A-Z][A-Z0-9_]*)=(.*)$")


def fail(message: str) -> "None":
    print(f"make_env: {message}", file=sys.stderr)
    sys.exit(1)


def clean(value: str) -> str:
    """One line, no surrounding space. A pasted newline must never become a second setting."""
    return value.replace("\r", "").replace("\n", "").strip()


def ask(key: str, hidden: bool, hint: str) -> str:
    prompt = f"{key} ({hint}), Enter to skip: "
    try:
        return clean(getpass.getpass(prompt) if hidden else input(prompt))
    except (EOFError, KeyboardInterrupt):
        print()
        fail("cancelled. No .env was written.")
        return ""


def write_new_env(body: str) -> None:
    """Create .env only if it does not exist. O_EXCL: fail rather than overwrite a file that appears late."""
    try:
        fd = os.open(TARGET, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        fail(".env appeared while this was running, so nothing was changed.")
        return
    with os.fdopen(fd, "w") as handle:
        handle.write(body)
    os.chmod(TARGET, 0o600)


def replace_env(body: str) -> None:
    """Swap in a new .env. The temp file is made in the same folder (mode 600), then renamed over .env."""
    fd, tmp = tempfile.mkstemp(dir=ROOT, prefix=".env.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as handle:
            handle.write(body)
        os.replace(tmp, TARGET)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def create() -> None:
    if not TEMPLATE.is_file():
        fail(f"cannot find {TEMPLATE.name} next to the scripts folder.")
    if os.path.lexists(TARGET):
        fail(".env already exists, so nothing was changed. Delete it yourself if you want a fresh one "
             "(and run `docker compose down -v` first if the database already exists). "
             "To replace individual secrets, use --rotate.")

    template = TEMPLATE.read_text().splitlines()
    present = {m.group(1) for m in (LINE.match(row) for row in template) if m}
    missing = [k for k in GENERATED if k not in present]
    if missing:
        fail(f".env.example has no line for: {', '.join(missing)}")

    values: Dict[str, str] = {}
    for row in template:
        m = LINE.match(row)
        if m:
            values[m.group(1)] = m.group(2)

    # Hex has no characters that need escaping inside a database URL.
    values["POSTGRES_PASSWORD"] = secrets.token_hex(24)
    for key in ROTATABLE:
        values[key] = secrets.token_urlsafe(32)

    interactive = sys.stdin.isatty()
    skipped: List[str] = []
    for key, hidden, hint in ASKED:
        answer = ask(key, hidden, hint) if interactive else ""
        values[key] = answer
        if not answer:
            skipped.append(key)

    values["DATABASE_URL"] = "postgresql+psycopg://{user}:{pw}@127.0.0.1:{port}/{db}".format(
        user=values.get("POSTGRES_USER", "memory"),
        pw=values["POSTGRES_PASSWORD"],
        port=values.get("POSTGRES_PORT", "5432"),
        db=values.get("POSTGRES_DB", "memory"),
    )
    if "TEST_DATABASE_URL" in values:
        values["TEST_DATABASE_URL"] = (
            "postgresql+psycopg://{user}:{pw}@127.0.0.1:{port}/progress_memory_test".format(
                user=values.get("POSTGRES_USER", "memory"),
                pw=values["POSTGRES_PASSWORD"],
                port=values.get("POSTGRES_PORT", "5432"),
            )
        )

    out: List[str] = []
    for row in template:
        m = LINE.match(row)
        out.append(f"{m.group(1)}={values[m.group(1)]}" if m else row)
    write_new_env("\n".join(out) + "\n")

    print("Wrote .env (readable by you only). Generated, values not shown:")
    for key in GENERATED:
        print(f"  {key}")
    print("  DATABASE_URL (built from the new database password)")
    if "TEST_DATABASE_URL" in values:
        print("  TEST_DATABASE_URL (built from the new database password)")
    if skipped:
        print("Left blank for you to fill in:")
        for key in skipped:
            print(f"  {key}")
    print("To log in to the Lab, open .env and copy LAB_ACCESS_TOKEN.")


def rotate(keys: List[str]) -> None:
    for key in keys:
        if key == "POSTGRES_PASSWORD":
            fail("POSTGRES_PASSWORD is not rotated here. The database keeps its own copy. Change it inside "
                 "Postgres first (ALTER USER), then update POSTGRES_PASSWORD and DATABASE_URL in .env yourself.")
        if key not in ROTATABLE:
            fail(f"cannot rotate {key}. Rotatable: {', '.join(ROTATABLE)}.")

    if not TARGET.is_file():
        fail(".env does not exist yet. Run `python3 scripts/make_env.py` first.")

    rows = TARGET.read_text().splitlines()
    present = {m.group(1) for m in (LINE.match(row) for row in rows) if m}
    missing = [k for k in keys if k not in present]
    if missing:
        fail(f".env has no line for: {', '.join(missing)}. Nothing was changed.")

    if sys.stdin.isatty():
        try:
            answer = input(f"Rotate {', '.join(keys)}? Anyone logged in will need the new value after a restart. "
                           "Type yes to continue: ")
        except (EOFError, KeyboardInterrupt):
            print()
            answer = ""
        if answer.strip().lower() != "yes":
            fail("cancelled. .env was not changed.")

    new_values: Dict[str, str] = {key: secrets.token_urlsafe(32) for key in keys}
    out: List[str] = []
    for row in rows:
        m = LINE.match(row)
        out.append(f"{m.group(1)}={new_values[m.group(1)]}" if m and m.group(1) in new_values else row)
    replace_env("\n".join(out) + "\n")
    os.chmod(TARGET, 0o600)

    print("Rotated in .env (values not shown):")
    for key in keys:
        print(f"  {key}")
    print("Restart the app and the Lab so they load the new values. Until then they keep the old ones.")
    if "LAB_ACCESS_TOKEN" in keys:
        print("  Lab: log in again with the new LAB_ACCESS_TOKEN.")
    if "TELEGRAM_WEBHOOK_SECRET" in keys:
        print("  Restarting the app re-registers the Telegram webhook with the new secret.")


def run_main() -> None:
    parser = argparse.ArgumentParser(description="Create .env with fresh secrets, or rotate some of them.")
    parser.add_argument(
        "--rotate",
        nargs="*",
        metavar="KEY",
        help=f"replace secrets in the existing .env. With no keys, rotates all of: {', '.join(ROTATABLE)}",
    )
    args = parser.parse_args()
    if args.rotate is not None:
        keys = list(dict.fromkeys(args.rotate)) or list(ROTATABLE)
        rotate(keys)
        return
    create()


if __name__ == "__main__":
    run_main()
