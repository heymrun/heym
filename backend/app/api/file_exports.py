"""A Drive file somewhere else: as a PDF, or as a copy in the user's Google Drive.

Whoever may download a file may export it. A Google account is used only when the user may use
its credential, the rule the Google Drive node follows.
"""

import asyncio
import uuid
from pathlib import PurePath
from urllib.parse import quote

import httpx
from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.db.models import CredentialType, GeneratedFile, User
from app.db.session import SessionLocal, get_db
from app.models.schemas import GoogleDriveExportRequest, GoogleDriveExportResponse
from app.services.audit_log import audit
from app.services.credential_access import get_accessible_credential
from app.services.drive_file_access import get_accessible_file
from app.services.encryption import decrypt_config
from app.services.file_conversion_service import document_as_pdf
from app.services.file_storage import get_file_path
from app.services.google_drive_service import GoogleDriveService
from app.services.k8s_credentials.store import CredentialUnavailableError

router = APIRouter()

_GOOGLE_TYPES = {
    "document": "application/vnd.google-apps.document",
    "spreadsheet": "application/vnd.google-apps.spreadsheet",
}
# What becomes a Google Doc or Sheet, with the type Google has to be told. Everything else, a PDF
# included, is stored there as the file it is.
_GOOGLE_KINDS = {
    ".docx": (
        "document",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ),
    ".txt": ("document", "text/plain"),
    ".md": ("document", "text/markdown"),
    ".html": ("document", "text/html"),
    ".xlsx": ("spreadsheet", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    ".csv": ("spreadsheet", "text/csv"),
}
# Rendering a PDF keeps a core busy, so one instance makes only a few at a time.
_PDF_SLOTS = asyncio.Semaphore(2)


async def _readable_file(
    db: AsyncSession, file_id: uuid.UUID, user: User
) -> tuple[GeneratedFile, bytes]:
    reached = await get_accessible_file(db, file_id, user.id)
    if reached is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found")
    path = get_file_path(reached.file)
    if not path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="File missing from storage"
        )
    return reached.file, await asyncio.to_thread(path.read_bytes)


@router.get("/{file_id}/pdf")
async def download_file_as_pdf(
    file_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """A Word, Markdown, HTML or text file as a PDF. Nothing is stored."""
    row, content = await _readable_file(db, file_id, user)
    # The connection goes back to the pool: rendering takes seconds and needs none.
    await db.commit()
    async with _PDF_SLOTS:
        try:
            pdf = await asyncio.to_thread(
                document_as_pdf,
                src_bytes=content,
                src_mime=row.mime_type,
                src_filename=row.filename,
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=str(exc).removeprefix("Converter node: "),
            ) from exc
    audit(
        action="drive.download",
        actor=user,
        target_type="file",
        target_id=row.id,
        target_name=row.filename,
        owned=row.owner_id == user.id,
        format="pdf",
    )
    return Response(
        content=pdf.content,
        media_type=pdf.mime_type,
        headers={"Content-Disposition": f"attachment; filename*=utf-8''{quote(pdf.filename)}"},
    )


def _stored_type(row: GeneratedFile) -> str:
    """The type to store a file with. Google's own types would make Google convert it."""
    mime = row.mime_type or ""
    return "application/octet-stream" if not mime or "google-apps" in mime.lower() else mime


def _send_to_google(
    credential_id: uuid.UUID, config: dict, *, name: str, content: bytes, mime: str, kind: str
) -> dict[str, str]:
    with SessionLocal() as db:
        return GoogleDriveService(str(credential_id), config, db).upload_file(
            name=name, content=content, mime_type=mime, convert_to=_GOOGLE_TYPES.get(kind, "")
        )


@router.post("/{file_id}/google-drive", response_model=GoogleDriveExportResponse)
async def save_file_to_google_drive(
    file_id: uuid.UUID,
    payload: GoogleDriveExportRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> GoogleDriveExportResponse:
    """Put a copy into Google Drive and answer with its link.

    Word, text and web files become a Google Doc, Excel and CSV files a Google Sheet. Any other
    file keeps its kind and its name.
    """
    credential = await get_accessible_credential(db, payload.credential_id, user.id)
    if credential is None or credential.type != CredentialType.google_drive:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Credential not found")
    row, content = await _readable_file(db, file_id, user)
    file_name = PurePath(row.filename)
    kind, mime = _GOOGLE_KINDS.get(file_name.suffix.lower(), ("file", _stored_type(row)))
    # The connection goes back to the pool while Google takes the file.
    await db.commit()
    try:
        created = await asyncio.to_thread(
            _send_to_google,
            credential.id,
            decrypt_config(credential.encrypted_config),
            name=file_name.name if kind == "file" else file_name.stem,
            content=content,
            mime=mime,
            kind=kind,
        )
    except httpx.HTTPStatusError as exc:
        # Only the token exchange raises this; Drive's own answers arrive as ValueError.
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Google no longer accepts this credential. Reconnect it in Credentials.",
        ) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail="Google Drive could not be reached"
        ) from exc
    except (CredentialUnavailableError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc).removeprefix("Google Drive node: "),
        ) from exc
    audit(
        action="drive.google_export",
        actor=user,
        target_type="file",
        target_id=row.id,
        target_name=row.filename,
        credential_id=str(credential.id),
        google_file_id=created["id"],
        owned=row.owner_id == user.id,
    )
    return GoogleDriveExportResponse(
        id=created["id"], name=created["name"], kind=kind, url=created["url"]
    )
