"""Serialize container startup before importing settings or starting any web workers."""

from __future__ import annotations

import asyncio
import json
import os
import re
import secrets
import stat
import sys
import tempfile
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

KEY_FILE = Path("/app/data/.heym-secrets")
KEYS = ("SECRET_KEY", "ENCRYPTION_KEY")
RECOVERY = (
    "Restore the original SECRET_KEY and ENCRYPTION_KEY or the private "
    "/app/data/.heym-secrets backup before restarting."
)
# Exclude extension-owned tables (e.g. a provider's preinstalled pgvector).
HAS_TABLES = """
    SELECT EXISTS (
        SELECT FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE c.relkind IN ('r', 'p', 'f')
          AND n.nspname NOT IN ('pg_catalog', 'information_schema')
          AND n.nspname NOT LIKE 'pg_%'
          AND NOT EXISTS (
              SELECT FROM pg_depend d WHERE d.classid = 'pg_class'::regclass
              AND d.objid = c.oid AND d.deptype = 'e'
          )
    )
"""


class StartupError(RuntimeError):
    """A safe, operator-facing startup failure."""


def read_keys(path: Path) -> dict[str, str]:
    """Accept only a private, regular file of generated keys. Never execute its contents."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(fd)
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_size > 1024
            ):
                raise StartupError(f"Expected an owner-only file with mode 0600. {RECOVERY}")
            values = json.load(stream)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        raise StartupError(RECOVERY) from None
    if (
        not isinstance(values, dict)
        or not values
        or any(
            name not in KEYS
            or not isinstance(value, str)
            or not re.fullmatch("[a-f0-9]{64}", value)
            for name, value in values.items()
        )
    ):
        raise StartupError(RECOVERY)
    return values


def _write_once(path: Path, values: dict[str, str]) -> None:
    # Publish a complete file without replacing a concurrent writer, even on a shared PVC.
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w") as stream:
        os.fchmod(stream.fileno(), 0o600)
        json.dump(values, stream)
        stream.flush()
        os.fsync(stream.fileno())
        try:
            os.link(stream.name, path)
        except FileExistsError:
            return
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)


def _empty_storage(root: Path) -> bool:
    for child in root.iterdir():
        if child.name == "lost+found":
            continue
        if child.name not in {"codex-workspaces", "opencode-workspaces", "files", "plugins"}:
            return False
        if child.is_symlink() or not child.is_dir() or any(child.iterdir()):
            return False
    return True


def resolve_keys(path: Path, *, fresh: bool) -> dict[str, str]:
    """Resolve individual keys. Explicit operator values never go into the generated file."""
    missing = [key for key in KEYS if not os.environ.get(key)]
    if not missing:
        return {}
    stored = read_keys(path)
    if not stored and fresh:
        path.parent.mkdir(parents=True, exist_ok=True)
        if _empty_storage(path.parent):
            _write_once(path, {key: secrets.token_hex(32) for key in missing})
        stored = read_keys(path)
    if any(key not in stored for key in missing):
        raise StartupError(RECOVERY)
    return {key: stored[key] for key in missing}


async def _run(*args: str) -> None:
    process = await asyncio.create_subprocess_exec(sys.executable, "-m", *args)
    if await process.wait():
        raise StartupError(f"{args[0]} failed. Startup stopped.")


async def prepare() -> None:
    """Hold a PostgreSQL session lock across key selection, migrations and validation."""
    url = os.environ.get("DATABASE_URL")
    if not url:
        from app.config import settings

        url = settings.database_url
    engine = create_async_engine(url, poolclass=NullPool, isolation_level="AUTOCOMMIT")
    try:
        # Migration 148 builds an index concurrently. Even a waiter with an open
        # snapshot can block it. Poll in autocommit and release by closing the
        # dedicated physical connection (NullPool), including on failure.
        async with engine.connect() as connection:
            while not await connection.scalar(text("SELECT pg_try_advisory_lock(1749452141, 1)")):
                await asyncio.sleep(1)
            if os.environ.get("HEYM_AUTO_GENERATE_KEYS", "").lower() == "true":
                empty = not await connection.scalar(text(HAS_TABLES))
                os.environ.update(resolve_keys(KEY_FILE, fresh=empty))
            if await connection.scalar(text("SELECT to_regclass('encryption_canary') IS NOT NULL")):
                await _run("app.key_check")
            await _run("alembic", "upgrade", "head")
            await _run("app.key_check")
    finally:
        await engine.dispose()


def main() -> int:
    """Avoid printing connection strings or configuration values in startup errors."""
    try:
        asyncio.run(prepare())
    except StartupError as exc:
        print(f"Heym startup failed: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(
            f"Check database connectivity and persistent storage ({type(exc).__name__}).",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
