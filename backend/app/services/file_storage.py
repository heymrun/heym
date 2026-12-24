"""Service for storing, retrieving, and sharing generated files."""

import asyncio
import mimetypes
import os
import secrets
import shutil
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath, PureWindowsPath

import bcrypt
from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import FileAccessToken, GeneratedFile

# The one earlier version of a file, described in ``metadata_json`` and kept beside it on disk.
PREVIOUS_KEY = "previous"


@dataclass(frozen=True)
class PreviousVersion:
    """The version that a file can go back to, or, when ``restored``, the change it left."""

    saved_at: datetime
    size_bytes: int
    mime_type: str
    restored: bool


def _storage_root() -> Path:
    return Path(settings.file_storage_dir)


def _normalize_storage_filename(filename: str) -> str:
    normalized = filename.strip()
    if not normalized:
        raise ValueError("Filename cannot be empty")
    if "\x00" in normalized:
        raise ValueError("Filename cannot contain NUL bytes")

    posix_path = PurePosixPath(normalized)
    windows_path = PureWindowsPath(normalized)
    path_parts = list(posix_path.parts) + list(windows_path.parts)
    if (
        normalized in {".", ".."}
        or any(part == ".." for part in path_parts)
        or posix_path.name != normalized
        or windows_path.name != normalized
        or windows_path.drive
        or windows_path.root
    ):
        raise ValueError("Filename cannot contain path components")

    return normalized


def _safe_storage_path(relative_path: str) -> Path:
    storage_root = _storage_root().resolve()
    candidate = (storage_root / relative_path).resolve()
    if not candidate.is_relative_to(storage_root):
        raise ValueError("File path escapes storage root")
    return candidate


def _discard_stored_file(absolute_path: Path) -> None:
    """Remove a file written for a row that never reached the database, and its directory.

    Only the per-file directory goes: the owner directory is shared with other writers.
    Cleanup errors are swallowed so the caller re-raises the original failure.
    """
    try:
        absolute_path.unlink(missing_ok=True)
    except OSError:
        # e.g. ENAMETOOLONG: the name that failed the write fails the unlink too.
        pass
    try:
        absolute_path.parent.rmdir()
    except OSError:
        pass


async def store_file(
    db: AsyncSession,
    *,
    owner_id: uuid.UUID,
    file_bytes: bytes,
    filename: str,
    mime_type: str | None = None,
    workflow_id: uuid.UUID | None = None,
    execution_history_id: uuid.UUID | None = None,
    source_node_id: str | None = None,
    source_node_label: str | None = None,
    metadata: dict | None = None,
) -> GeneratedFile:
    filename = _normalize_storage_filename(filename)

    if not mime_type:
        mime_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"

    max_bytes = settings.file_max_size_mb * 1024 * 1024
    if len(file_bytes) > max_bytes:
        raise ValueError(
            f"File size ({len(file_bytes)} bytes) exceeds limit ({settings.file_max_size_mb} MB)"
        )

    file_uuid = uuid.uuid4()
    relative_path = f"{owner_id}/{file_uuid}/{filename}"
    absolute_path = _safe_storage_path(relative_path)
    absolute_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        absolute_path.write_bytes(file_bytes)
    except BaseException:
        _discard_stored_file(absolute_path)
        raise

    row = GeneratedFile(
        id=file_uuid,
        owner_id=owner_id,
        workflow_id=workflow_id,
        execution_history_id=execution_history_id,
        filename=filename,
        storage_path=relative_path,
        mime_type=mime_type,
        size_bytes=len(file_bytes),
        source_node_id=source_node_id,
        source_node_label=source_node_label,
        metadata_json=metadata or {},
    )
    try:
        db.add(row)
        await db.flush()
    except BaseException:
        _discard_stored_file(absolute_path)
        raise
    return row


def get_file_path(generated_file: GeneratedFile) -> Path:
    return _safe_storage_path(generated_file.storage_path)


def load_readable_file_sync(
    db: object,
    *,
    file_id: uuid.UUID,
    owner_id: uuid.UUID,
    context: str = "File",
) -> tuple[GeneratedFile, bytes]:
    """Read a Drive file the user owns or a teammate shared with them.

    Uses the synchronous session the workflow executor runs on. Read access
    mirrors the Drive node's ``get`` rule: own files always,
    team-shared files when the user belongs to a team the file is shared with.
    """
    from app.db.models import FileTeamShare, TeamMember

    row = (
        db.query(GeneratedFile)
        .filter(GeneratedFile.id == file_id, GeneratedFile.owner_id == owner_id)
        .first()
    )
    if not row:
        row = (
            db.query(GeneratedFile)
            .join(FileTeamShare, FileTeamShare.file_id == GeneratedFile.id)
            .join(TeamMember, TeamMember.team_id == FileTeamShare.team_id)
            .filter(GeneratedFile.id == file_id, TeamMember.user_id == owner_id)
            .first()
        )
    if not row:
        raise ValueError(f"{context}: file not found or access denied: {file_id}")

    disk_path = get_file_path(row)
    if not disk_path.exists():
        raise ValueError(f"{context}: file content is missing on disk: {row.filename}")
    return row, disk_path.read_bytes()


def store_file_sync(
    db: object,
    *,
    owner_id: uuid.UUID,
    file_bytes: bytes,
    filename: str,
    mime_type: str,
    workflow_id: uuid.UUID | None = None,
    source_node_id: str | None = None,
    source_node_label: str | None = None,
    context: str = "File",
    metadata: dict | None = None,
) -> tuple[GeneratedFile, str]:
    """Write a new Drive file plus its default access token, synchronously.

    Mirrors :func:`store_file` for the executor's synchronous session. Returns the
    row and the raw token string, which is what a download URL is built from.
    """
    from app.db.models import FileAccessToken

    filename = _normalize_storage_filename(filename)

    max_bytes = settings.file_max_size_mb * 1024 * 1024
    if len(file_bytes) > max_bytes:
        raise ValueError(f"{context}: file exceeds the size limit ({settings.file_max_size_mb} MB)")

    file_uuid = uuid.uuid4()
    relative_path = f"{owner_id}/{file_uuid}/{filename}"
    absolute_path = _safe_storage_path(relative_path)
    absolute_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        absolute_path.write_bytes(file_bytes)
    except BaseException:
        _discard_stored_file(absolute_path)
        raise

    row = GeneratedFile(
        id=file_uuid,
        owner_id=owner_id,
        workflow_id=workflow_id,
        filename=filename,
        storage_path=relative_path,
        mime_type=mime_type,
        size_bytes=len(file_bytes),
        source_node_id=source_node_id,
        source_node_label=source_node_label,
        metadata_json=metadata or {},
    )
    token = secrets.token_urlsafe(32)
    try:
        db.add(row)
        db.flush()
        db.add(FileAccessToken(file_id=file_uuid, token=token, created_by_id=owner_id))
    except BaseException:
        _discard_stored_file(absolute_path)
        raise
    return row, token


def previous_file_path(row: GeneratedFile) -> Path:
    """Where the earlier version lies. The id in the name keeps it apart from any file name."""
    return get_file_path(row).with_name(f".{row.id}.previous")


def previous_version(row: GeneratedFile) -> PreviousVersion | None:
    """The earlier version of this file, or None when it has none."""
    kept = (row.metadata_json or {}).get(PREVIOUS_KEY)
    if not isinstance(kept, dict):
        return None
    try:
        return PreviousVersion(
            saved_at=datetime.fromisoformat(kept["saved_at"]),
            size_bytes=int(kept["size_bytes"]),
            mime_type=str(kept["mime_type"]),
            restored=bool(kept.get("restored")),
        )
    except (KeyError, TypeError, ValueError):
        return None


def _describe_current_as_previous(row: GeneratedFile, *, restored: bool) -> None:
    row.metadata_json = {
        **(row.metadata_json or {}),
        PREVIOUS_KEY: {
            "saved_at": row.created_at.isoformat(),
            "size_bytes": row.size_bytes,
            "mime_type": row.mime_type,
            "restored": restored,
        },
    }


def replace_file_sync(
    db: Session,
    row: GeneratedFile,
    *,
    file_bytes: bytes,
    mime_type: str,
    context: str = "File",
    keep_previous: bool = True,
) -> None:
    """Put a new version in a Drive file's place: same id, links and shares, new content.

    The bytes are swapped in whole, so a download never reads half a file, and a failed write
    leaves the old version. That version stays beside the new one until the next replacement;
    ``keep_previous=False`` drops it, for a draft nobody has seen.
    """
    max_bytes = settings.file_max_size_mb * 1024 * 1024
    if len(file_bytes) > max_bytes:
        raise ValueError(f"{context}: file exceeds the size limit ({settings.file_max_size_mb} MB)")
    # Going back to the earlier version swaps the same two files.
    db.refresh(row, with_for_update=True)
    path = get_file_path(row)
    path.parent.mkdir(parents=True, exist_ok=True)
    fresh = path.parent / f".{uuid.uuid4().hex}.tmp"
    old = path.parent / f".{uuid.uuid4().hex}.tmp"
    try:
        fresh.write_bytes(file_bytes)
        keep = keep_previous and path.is_file() and path.read_bytes() != file_bytes
        if keep:
            shutil.copyfile(path, old)
            _describe_current_as_previous(row, restored=False)
        row.size_bytes = len(file_bytes)
        row.mime_type = mime_type
        # Drive sorts by this date, so the current version comes first.
        row.created_at = datetime.now(timezone.utc)
        db.flush()
        if keep:
            os.replace(old, previous_file_path(row))
        os.replace(fresh, path)
    finally:
        fresh.unlink(missing_ok=True)
        old.unlink(missing_ok=True)


def _swap_with_previous(path: Path, previous: Path) -> None:
    """Exchange the two versions; ``path`` holds a whole file at every moment."""
    current = path.parent / f".{uuid.uuid4().hex}.tmp"
    earlier = path.parent / f".{uuid.uuid4().hex}.tmp"
    try:
        shutil.copyfile(path, current)
        shutil.copyfile(previous, earlier)
        os.replace(current, previous)
        os.replace(earlier, path)
    finally:
        current.unlink(missing_ok=True)
        earlier.unlink(missing_ok=True)


async def restore_previous(db: AsyncSession, row: GeneratedFile, *, restored: bool) -> bool:
    """Go back to the earlier version, or with ``restored=False`` bring the change back.

    ``row`` must be locked for update. Asking twice for the same state changes nothing, so a
    double click does not undo itself. Returns whether the file changed.

    Raises:
        ValueError: there is no earlier version.
    """
    kept = previous_version(row)
    if kept is None:
        raise ValueError("This file has no earlier version")
    if kept.restored == restored:
        return False
    path, previous = get_file_path(row), previous_file_path(row)
    if not (path.is_file() and previous.is_file()):
        raise ValueError("The earlier version is missing from storage")
    _describe_current_as_previous(row, restored=restored)
    row.size_bytes = kept.size_bytes
    row.mime_type = kept.mime_type
    row.created_at = datetime.now(timezone.utc)
    await db.flush()
    await asyncio.to_thread(_swap_with_previous, path, previous)
    return True


def remove_stored_file(row: GeneratedFile) -> None:
    """Delete a file's bytes, its earlier version and the directory they lie in."""
    disk_path = get_file_path(row)
    disk_path.unlink(missing_ok=True)
    previous_file_path(row).unlink(missing_ok=True)
    parent = disk_path.parent
    if parent.exists() and not any(parent.iterdir()):
        shutil.rmtree(parent, ignore_errors=True)


async def delete_file(db: AsyncSession, generated_file: GeneratedFile) -> None:
    remove_stored_file(generated_file)
    await db.delete(generated_file)
    await db.flush()


async def create_access_token(
    db: AsyncSession,
    *,
    file_id: uuid.UUID,
    created_by_id: uuid.UUID,
    expires_hours: int | None = None,
    basic_auth_password: str | None = None,
    max_downloads: int | None = None,
) -> FileAccessToken:
    token_str = secrets.token_urlsafe(32)

    password_hash: str | None = None
    username: str | None = None
    if basic_auth_password:
        username = "file"
        password_hash = bcrypt.hashpw(basic_auth_password.encode(), bcrypt.gensalt()).decode()

    expires_at = None
    if expires_hours is not None:
        expires_at = datetime.now(timezone.utc) + timedelta(hours=expires_hours)

    row = FileAccessToken(
        file_id=file_id,
        token=token_str,
        basic_auth_username=username,
        basic_auth_password_hash=password_hash,
        expires_at=expires_at,
        max_downloads=max_downloads,
        created_by_id=created_by_id,
    )
    db.add(row)
    await db.flush()
    return row


async def validate_access_token(db: AsyncSession, token: str) -> FileAccessToken | None:
    stmt = select(FileAccessToken).where(FileAccessToken.token == token)
    row = (await db.execute(stmt)).scalar_one_or_none()
    if not row:
        return None
    now = datetime.now(timezone.utc)
    if row.expires_at and row.expires_at < now:
        return None
    if row.max_downloads is not None and row.download_count >= row.max_downloads:
        return None
    return row


async def validate_basic_auth(
    db: AsyncSession,
    file_id: uuid.UUID,
    username: str,
    password: str,
) -> FileAccessToken | None:
    stmt = (
        select(FileAccessToken)
        .where(FileAccessToken.file_id == file_id)
        .where(FileAccessToken.basic_auth_username == username)
        .where(FileAccessToken.basic_auth_password_hash.isnot(None))
    )
    rows = (await db.execute(stmt)).scalars().all()
    now = datetime.now(timezone.utc)
    for row in rows:
        if row.expires_at and row.expires_at < now:
            continue
        if row.max_downloads is not None and row.download_count >= row.max_downloads:
            continue
        if bcrypt.checkpw(password.encode(), row.basic_auth_password_hash.encode()):
            return row
    return None


async def increment_download_count(db: AsyncSession, access_token: FileAccessToken) -> bool:
    """Atomically claim a download quota slot using a conditional database update.

    Returns True if the download count was successfully incremented, or False
    if the token has expired or has already reached its max_downloads limit.
    """
    now = datetime.now(timezone.utc)
    stmt = (
        update(FileAccessToken)
        .where(
            FileAccessToken.id == access_token.id,
            or_(
                FileAccessToken.max_downloads.is_(None),
                FileAccessToken.download_count < FileAccessToken.max_downloads,
            ),
            or_(
                FileAccessToken.expires_at.is_(None),
                FileAccessToken.expires_at >= now,
            ),
        )
        .values(download_count=FileAccessToken.download_count + 1)
        .returning(FileAccessToken.id)
    )
    result = await db.execute(stmt)
    return result.scalar_one_or_none() is not None


def build_download_url(base_url: str, token: str) -> str:
    return f"{base_url.rstrip('/')}/api/files/dl/{token}"
