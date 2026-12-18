"""Initialize the local scripts' .env atomically, before starting PostgreSQL."""

import fcntl
import os
import re
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path


def check_new_install(root: Path, contents: str) -> None:
    """Refuse to replace an encryption key when local or external data may exist."""
    volumes = subprocess.check_output(
        ["docker", "volume", "ls", "-q"], text=True
    ).splitlines()
    if (
        "heym-postgres-data" in volumes
        or (root / "data/postgres/PG_VERSION").exists()
        or os.environ.get("DATABASE_URL")
        or os.environ.get("POSTGRES_HOST", "")
        not in ("", "localhost", "127.0.0.1", "postgres")
        or re.search(r"^DATABASE_URL=.+$", contents, re.M)
        or re.search(
            r"^POSTGRES_HOST=(?!localhost$|127\.0\.0\.1$|postgres$).+", contents, re.M
        )
    ):
        sys.exit(
            "Existing or external database detected. Restore ENCRYPTION_KEY before startup."
        )


def prepare(root: Path) -> bool:
    """Return whether existing containers must be recreated to pick up new keys."""
    path = root / ".env"
    source = path if path.exists() else root / ".env.example"
    contents = source.read_text()
    if re.search(
        r"^ENCRYPTION_KEY=change_this_to_a_random_32_byte_hex_value$", contents, re.M
    ):
        sys.exit(
            "Refusing the legacy ENCRYPTION_KEY placeholder. Restore your original key."
        )
    if re.search(r"^ENCRYPTION_KEY=$", contents, re.M):
        check_new_install(root, contents)
    updated = re.sub(
        r"^ENCRYPTION_KEY=$",
        lambda _: "ENCRYPTION_KEY=" + secrets.token_hex(32),
        contents,
        flags=re.M,
    )
    updated = re.sub(
        r"^SECRET_KEY=$",
        lambda _: "SECRET_KEY=" + secrets.token_urlsafe(32),
        updated,
        flags=re.M,
    )
    if updated == contents and source == path:
        return False

    if path.is_symlink():
        sys.exit(
            "Configure missing keys in the linked environment file before startup."
        )
    with tempfile.NamedTemporaryFile(
        mode="w", dir=root, prefix=".env.", suffix=".local", delete=False
    ) as tmp:
        tmp.write(updated)
        tmp.flush()
        os.fsync(tmp.fileno())
    os.replace(tmp.name, path)
    return True


if __name__ == "__main__":
    project = Path(__file__).resolve().parents[1]
    # Lock a stable inode across replacement, including when .env does not exist yet.
    with (project / ".env.example").open() as template:
        fcntl.flock(template, fcntl.LOCK_EX)
        print("true" if prepare(project) else "false")
