"""One-time, local operator command to provision an instance's first account."""

import argparse
import asyncio
import getpass
import sys

from pydantic import ValidationError
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import User
from app.db.session import async_session_maker, engine
from app.models.schemas import UserCreate
from app.services.auth import hash_password
from app.services.cluster.identity import is_main
from app.services.instance_admin import is_admin_email


class BootstrapError(RuntimeError):
    """An operator action was refused before changing the instance."""


async def create_first_admin(db: AsyncSession, data: UserCreate) -> None:
    """Require a configured administrator and serialize with all writes to users."""
    if not is_main() or not is_admin_email(data.email):
        raise BootstrapError("Use the main instance and an address in HEYM_ADMIN_EMAILS.")
    await db.execute(text("LOCK TABLE users IN SHARE ROW EXCLUSIVE MODE"))
    if await db.scalar(select(User.id).limit(1)) is not None:
        raise BootstrapError("An account already exists. Initial setup is closed.")
    db.add(User(email=data.email, name=data.name, hashed_password=hash_password(data.password)))
    await db.flush()


async def _run(data: UserCreate) -> None:
    try:
        async with async_session_maker.begin() as db:
            await create_first_admin(db, data)
    finally:
        await engine.dispose()


def main() -> int:
    """Accept passwords only through a hidden prompt or a pipe."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("email")
    parser.add_argument("--name", default="Administrator")
    args = parser.parse_args()
    if sys.stdin.isatty():
        password = getpass.getpass("New administrator password: ")
        if password != getpass.getpass("Repeat password: "):
            parser.error("Passwords do not match.")
    else:
        password = sys.stdin.readline().rstrip("\r\n")
    try:
        if len(password.encode()) > 72:
            raise BootstrapError("Use a password of at most 72 bytes.")
        asyncio.run(_run(UserCreate(email=args.email, name=args.name, password=password)))
    except ValidationError:
        parser.error("Check the email, name and password (8+ characters, upper, lower and digit).")
    except BootstrapError as exc:
        parser.error(str(exc))
    print("Administrator created. Sign in with the configured email address.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
