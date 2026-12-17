import asyncio
import logging
import uuid

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.db.models import (
    Credential,
    CredentialShare,
    CredentialType,
    Team,
    TeamMember,
    User,
    VectorStore,
    VectorStoreShare,
    VectorStoreTeamShare,
)
from app.db.session import get_db
from app.models.schemas import (
    CheckDuplicatesRequest,
    CheckDuplicatesResponse,
    DuplicateFile,
    VectorStoreCreate,
    VectorStoreDeleteResponse,
    VectorStoreIngestJobResponse,
    VectorStoreIngestJobsResponse,
    VectorStoreItem,
    VectorStoreItemsResponse,
    VectorStoreListResponse,
    VectorStoreResponse,
    VectorStoreSearchRequest,
    VectorStoreSearchResponse,
    VectorStoreSearchResult,
    VectorStoreShareRequest,
    VectorStoreShareResponse,
    VectorStoreSourceGroup,
    VectorStoreStatsResponse,
    VectorStoreTeamShareRequest,
    VectorStoreTeamShareResponse,
    VectorStoreUpdate,
    VectorStoreUploadResponse,
)
from app.services import rag_ingest, rag_ingest_jobs
from app.services.audit_log import OUTCOME_FAILURE, OUTCOME_SUCCESS, audit
from app.services.credential_access import team_shared_credential_clause
from app.services.encryption import decrypt_config
from app.services.k8s_credentials.store import CredentialUnavailableError
from app.services.upload_limits import read_upload_file_limited
from app.services.user_lookup import find_user_by_email
from app.services.vector_store import (
    VectorStoreBackend,
    create_vector_store_service_for_credential,
    rag_credential_backend,
)
from app.services.vector_store_access import (
    PERMISSION_OWNER,
    can_write,
    get_vector_store_with_permission,
    strongest_share_permission,
)
from app.services.vector_store_pg import VectorStoreBackendUnavailableError

router = APIRouter()
logger = logging.getLogger(__name__)


async def get_credential_config(
    credential_id: uuid.UUID,
    user_id: uuid.UUID,
    db: AsyncSession,
) -> tuple[Credential, dict]:
    result = await db.execute(
        select(Credential).where(
            Credential.id == credential_id,
            Credential.owner_id == user_id,
        )
    )
    credential = result.scalar_one_or_none()

    if credential is None:
        shared_result = await db.execute(
            select(Credential)
            .join(CredentialShare, CredentialShare.credential_id == Credential.id)
            .where(
                Credential.id == credential_id,
                CredentialShare.user_id == user_id,
            )
        )
        credential = shared_result.scalar_one_or_none()

    if credential is None:
        team_result = await db.execute(
            select(Credential).where(
                Credential.id == credential_id,
                team_shared_credential_clause(user_id),
            )
        )
        credential = team_result.scalar_one_or_none()

    if credential is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Credential not found",
        )

    if credential.type not in (
        CredentialType.qdrant,
        CredentialType.pgvector,
        CredentialType.rag,
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Credential must be a vector store credential (Qdrant, Postgres, or RAG)",
        )

    config = decrypt_config(credential.encrypted_config)
    return credential, config


def get_vector_store_service_from_config(config: dict, credential_type: object):
    return create_vector_store_service_for_credential(credential_type, config)


def _store_service(credential: Credential) -> VectorStoreBackend:
    """The backend for a store's credential.

    A Secret-backed credential with no value in this process is a 503 with the reason, so a
    caller that searches several stores can report this one and keep the others.
    """
    try:
        config = decrypt_config(credential.encrypted_config)
    except CredentialUnavailableError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
    return get_vector_store_service_from_config(config, credential.type)


def _backend_for_credential_type(credential_type: object, config: dict | None = None) -> str:
    """Which vector store a credential writes into.

    Legacy credentials imply their backend by type; a `rag` credential names it in
    its config.
    """
    if credential_type == CredentialType.rag:
        try:
            return rag_credential_backend(config or {})
        except ValueError:
            return "qdrant"
    return "pgvector" if credential_type == CredentialType.pgvector else "qdrant"


async def _get_store_credential_config(
    store: VectorStore,
    user_id: uuid.UUID,
    db: AsyncSession,
) -> tuple[Credential, dict]:
    return await get_credential_config(store.credential_id, user_id, db)


@router.get("", response_model=list[VectorStoreListResponse])
async def list_vector_stores(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[VectorStoreListResponse]:
    owned_result = await db.execute(
        select(VectorStore)
        .where(VectorStore.owner_id == current_user.id)
        .order_by(VectorStore.created_at.desc())
    )
    owned_stores = owned_result.scalars().all()

    shared_result = await db.execute(
        select(VectorStore, User.email, VectorStoreShare.permission)
        .join(VectorStoreShare, VectorStoreShare.vector_store_id == VectorStore.id)
        .join(User, User.id == VectorStore.owner_id)
        .where(VectorStoreShare.user_id == current_user.id)
        .order_by(VectorStore.created_at.desc())
    )
    shared_stores = shared_result.all()

    shared_team_result = await db.execute(
        select(VectorStore, Team.name, VectorStoreTeamShare.permission)
        .join(VectorStoreTeamShare, VectorStoreTeamShare.vector_store_id == VectorStore.id)
        .join(TeamMember, TeamMember.team_id == VectorStoreTeamShare.team_id)
        .join(Team, Team.id == VectorStoreTeamShare.team_id)
        .where(TeamMember.user_id == current_user.id)
        .order_by(VectorStore.created_at.desc())
    )
    shared_team_stores = shared_team_result.all()

    owned_ids = {store.id for store in owned_stores}
    # One entry per shared store: a direct share names the owner, else the first team. The
    # permission is the strongest across every share that reaches the user.
    shared: dict[uuid.UUID, tuple[VectorStore, str | None, str | None]] = {}
    shared_permissions: dict[uuid.UUID, list[str]] = {}
    for store, owner_email, permission in shared_stores:
        if store.id in owned_ids:
            continue
        shared.setdefault(store.id, (store, owner_email, None))
        shared_permissions.setdefault(store.id, []).append(permission)
    for store, team_name, permission in shared_team_stores:
        if store.id in owned_ids:
            continue
        shared.setdefault(store.id, (store, None, team_name))
        shared_permissions.setdefault(store.id, []).append(permission)

    responses = []

    for store in owned_stores:
        stats = await _get_store_stats(store, db)
        responses.append(
            VectorStoreListResponse(
                id=store.id,
                name=store.name,
                description=store.description,
                collection_name=store.collection_name,
                created_at=store.created_at,
                updated_at=store.updated_at,
                is_shared=False,
                shared_by=None,
                shared_by_team=None,
                stats=stats,
                backend=await _store_backend(store, db),
                permission=PERMISSION_OWNER,
            )
        )

    for store_id, (store, owner_email, team_name) in shared.items():
        stats = await _get_store_stats(store, db)
        responses.append(
            VectorStoreListResponse(
                id=store.id,
                name=store.name,
                description=store.description,
                collection_name=store.collection_name,
                created_at=store.created_at,
                updated_at=store.updated_at,
                is_shared=True,
                shared_by=owner_email,
                shared_by_team=team_name,
                stats=stats,
                backend=await _store_backend(store, db),
                permission=strongest_share_permission(shared_permissions[store_id]),
            )
        )

    return responses


async def _store_backend(store: VectorStore, db: AsyncSession) -> str:
    result = await db.execute(select(Credential).where(Credential.id == store.credential_id))
    credential = result.scalar_one_or_none()
    if credential is None:
        return "qdrant"
    config = (
        decrypt_config(credential.encrypted_config)
        if credential.type == CredentialType.rag
        else None
    )
    return _backend_for_credential_type(credential.type, config)


async def _get_store_stats(
    store: VectorStore,
    db: AsyncSession,
) -> VectorStoreStatsResponse | None:
    try:
        result = await db.execute(select(Credential).where(Credential.id == store.credential_id))
        credential = result.scalar_one_or_none()
        if not credential:
            return None

        config = decrypt_config(credential.encrypted_config)
        service = get_vector_store_service_from_config(config, credential.type)
        stats = service.get_collection_stats(store.collection_name)

        if stats:
            return VectorStoreStatsResponse(
                vector_count=stats.vector_count,
                points_count=stats.points_count,
                status=stats.status,
            )
    except Exception:
        logger.warning(
            "Failed to fetch stats for vector store %s (collection %s)",
            store.id,
            store.collection_name,
            exc_info=True,
        )
    return None


@router.post("", response_model=VectorStoreResponse, status_code=status.HTTP_201_CREATED)
async def create_vector_store(
    data: VectorStoreCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> VectorStoreResponse:
    existing = await db.execute(
        select(VectorStore).where(
            VectorStore.owner_id == current_user.id,
            VectorStore.name == data.name,
        )
    )
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Vector store with this name already exists",
        )

    credential, config = await get_credential_config(
        data.credential_id,
        current_user.id,
        db,
    )

    store_id = uuid.uuid4()
    collection_name = data.collection_name or f"heym_vs_{store_id.hex}"

    existing_collection = await db.execute(
        select(VectorStore).where(VectorStore.collection_name == collection_name)
    )
    if existing_collection.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Collection name already in use",
        )

    service = get_vector_store_service_from_config(config, credential.type)

    try:
        service.create_collection(collection_name)
    except VectorStoreBackendUnavailableError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to create vector store collection: {e!s}",
        )

    store = VectorStore(
        id=store_id,
        name=data.name,
        description=data.description,
        collection_name=collection_name,
        owner_id=current_user.id,
        credential_id=data.credential_id,
    )
    db.add(store)
    await db.flush()
    await db.refresh(store)

    audit(
        action="vector_store.create",
        actor=current_user,
        target_type="vector_store",
        target_id=store.id,
        target_name=store.name,
        collection=store.collection_name,
    )
    return VectorStoreResponse(
        id=store.id,
        name=store.name,
        description=store.description,
        collection_name=store.collection_name,
        owner_id=store.owner_id,
        credential_id=store.credential_id,
        created_at=store.created_at,
        updated_at=store.updated_at,
        stats=None,
        backend=_backend_for_credential_type(credential.type, config),
    )


@router.get("/{vector_store_id}", response_model=VectorStoreResponse)
async def get_vector_store(
    vector_store_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> VectorStoreResponse:
    store, permission = await _get_store_with_permission(vector_store_id, current_user.id, db)
    stats = await _get_store_stats(store, db)

    return VectorStoreResponse(
        id=store.id,
        name=store.name,
        description=store.description,
        collection_name=store.collection_name,
        owner_id=store.owner_id,
        credential_id=store.credential_id,
        created_at=store.created_at,
        updated_at=store.updated_at,
        stats=stats,
        backend=await _store_backend(store, db),
        permission=permission,
    )


@router.put("/{vector_store_id}", response_model=VectorStoreResponse)
async def update_vector_store(
    vector_store_id: uuid.UUID,
    data: VectorStoreUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> VectorStoreResponse:
    result = await db.execute(
        select(VectorStore).where(
            VectorStore.id == vector_store_id,
            VectorStore.owner_id == current_user.id,
        )
    )
    store = result.scalar_one_or_none()

    if store is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Vector store not found",
        )

    if data.name is not None:
        existing = await db.execute(
            select(VectorStore).where(
                VectorStore.owner_id == current_user.id,
                VectorStore.name == data.name,
                VectorStore.id != vector_store_id,
            )
        )
        if existing.scalar_one_or_none():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Vector store with this name already exists",
            )
        store.name = data.name

    if "description" in data.model_fields_set:
        store.description = data.description

    await db.flush()
    await db.refresh(store)

    audit(
        action="vector_store.update",
        actor=current_user,
        target_type="vector_store",
        target_id=store.id,
        target_name=store.name,
    )

    stats = await _get_store_stats(store, db)

    return VectorStoreResponse(
        id=store.id,
        name=store.name,
        description=store.description,
        collection_name=store.collection_name,
        owner_id=store.owner_id,
        credential_id=store.credential_id,
        created_at=store.created_at,
        updated_at=store.updated_at,
        stats=stats,
        backend=await _store_backend(store, db),
    )


_DROP_FAILED_WARNING = "Store removed, but the vectors could not be deleted"


def _collection_is_missing(exc: BaseException) -> bool:
    """A missing collection is not a drop failure. Qdrant reports that as HTTP 404."""
    return getattr(exc, "status_code", None) == 404


@router.delete("/{vector_store_id}", response_model=VectorStoreDeleteResponse)
async def delete_vector_store(
    vector_store_id: uuid.UUID,
    delete_collection: bool = True,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> VectorStoreDeleteResponse:
    """Delete the Heym row, then drop the collection and report what actually happened.

    The row is committed before the backend call, so a Qdrant outage cannot put it back.
    The response and the audit line use the real drop result. Backend error text stays in
    the log.
    """
    result = await db.execute(
        select(VectorStore).where(
            VectorStore.id == vector_store_id,
            VectorStore.owner_id == current_user.id,
        )
    )
    store = result.scalar_one_or_none()

    if store is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Vector store not found",
        )

    store_id = store.id
    store_name = store.name
    collection_name = store.collection_name
    credential_id = store.credential_id
    await db.delete(store)
    await db.commit()

    collection_dropped = False
    reason = "skipped"
    warning: str | None = None
    if delete_collection:
        reason = "failed"
        warning = _DROP_FAILED_WARNING
        try:
            cred_result = await db.execute(select(Credential).where(Credential.id == credential_id))
            credential = cred_result.scalar_one_or_none()
            if credential is None:
                raise RuntimeError("vector store credential row is missing")
            config = decrypt_config(credential.encrypted_config)
            service = get_vector_store_service_from_config(config, credential.type)
            if not service.collection_exists(collection_name):
                reason = "missing"
                warning = None
            else:
                service.delete_collection(collection_name)
                collection_dropped = True
                reason = "dropped"
                warning = None
        except Exception as exc:
            if _collection_is_missing(exc):
                logger.info(
                    "Collection %s for vector store %s is already gone",
                    collection_name,
                    store_id,
                )
                reason = "missing"
                warning = None
            else:
                logger.warning(
                    "Failed to drop collection %s for vector store %s",
                    collection_name,
                    store_id,
                    exc_info=True,
                )

    audit(
        action="vector_store.delete",
        actor=current_user,
        outcome=OUTCOME_FAILURE if reason == "failed" else OUTCOME_SUCCESS,
        target_type="vector_store",
        target_id=store_id,
        target_name=store_name,
        collection_dropped=collection_dropped,
        collection_result=reason,
    )
    return VectorStoreDeleteResponse(
        collection_dropped=collection_dropped,
        reason=reason,
        warning=warning,
    )


@router.post("/{vector_store_id}/clone", response_model=VectorStoreResponse)
async def clone_vector_store(
    vector_store_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> VectorStoreResponse:
    store = await _get_accessible_store(vector_store_id, current_user.id, db)

    new_id = uuid.uuid4()
    new_name = f"{store.name} (Copy)"
    new_collection = f"heym_vs_{new_id.hex}"

    count = 1
    while True:
        existing = await db.execute(
            select(VectorStore).where(
                VectorStore.owner_id == current_user.id,
                VectorStore.name == new_name,
            )
        )
        if not existing.scalar_one_or_none():
            break
        count += 1
        new_name = f"{store.name} (Copy {count})"

    credential, config = await _get_store_credential_config(store, current_user.id, db)
    service = get_vector_store_service_from_config(config, credential.type)

    try:
        service.clone_collection(store.collection_name, new_collection)
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to clone vector store collection: {e!s}",
        )

    new_store = VectorStore(
        id=new_id,
        name=new_name,
        description=store.description,
        collection_name=new_collection,
        owner_id=current_user.id,
        credential_id=credential.id,
    )
    db.add(new_store)
    await db.flush()
    await db.refresh(new_store)

    audit(
        action="vector_store.clone",
        actor=current_user,
        target_type="vector_store",
        target_id=new_store.id,
        target_name=new_store.name,
        source_id=store.id,
        source_name=store.name,
    )

    stats = await _get_store_stats(new_store, db)

    return VectorStoreResponse(
        id=new_store.id,
        name=new_store.name,
        description=new_store.description,
        collection_name=new_store.collection_name,
        owner_id=new_store.owner_id,
        credential_id=new_store.credential_id,
        created_at=new_store.created_at,
        updated_at=new_store.updated_at,
        stats=stats,
        backend=_backend_for_credential_type(credential.type, config),
    )


@router.post("/{vector_store_id}/check-duplicates", response_model=CheckDuplicatesResponse)
async def check_duplicate_files(
    vector_store_id: uuid.UUID,
    data: CheckDuplicatesRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CheckDuplicatesResponse:
    store = await _get_accessible_store(vector_store_id, current_user.id, db)

    cred_result = await db.execute(select(Credential).where(Credential.id == store.credential_id))
    credential = cred_result.scalar_one_or_none()
    if not credential:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Credential not found",
        )

    config = decrypt_config(credential.encrypted_config)
    service = get_vector_store_service_from_config(config, credential.type)

    files_to_check = [(f.filename, f.file_size) for f in data.files]
    existing = service.find_existing_files(store.collection_name, files_to_check)

    duplicates = [
        DuplicateFile(
            filename=ef.source,
            file_size=ef.file_size,
            chunk_count=ef.chunk_count,
        )
        for ef in existing
    ]

    return CheckDuplicatesResponse(duplicates=duplicates)


@router.post("/{vector_store_id}/upload", response_model=VectorStoreUploadResponse)
async def upload_file_to_vector_store(
    vector_store_id: uuid.UUID,
    file: UploadFile = File(...),
    override_duplicates: bool = False,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> VectorStoreUploadResponse:
    """Add a file to a store.

    Documents, images and plain-text files of any name are read during the request. Audio and
    PDFs with pages that need OCR are read in the background: the response says ``queued``
    and the job is listed under ``/ingest-jobs`` until its chunks are in the store.
    """
    store = await _get_accessible_store(vector_store_id, current_user.id, db, require_write=True)

    filename = file.filename or "unknown.txt"
    file_content = await read_upload_file_limited(file)
    file_size = len(file_content)
    kind = rag_ingest.classify(filename, file_content)
    if kind is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=rag_ingest.unsupported_message(filename),
        )

    cred_result = await db.execute(select(Credential).where(Credential.id == store.credential_id))
    credential = cred_result.scalar_one_or_none()
    if not credential:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Credential not found",
        )

    if await rag_ingest_jobs.has_active_job(db, store.id, filename):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"{filename} is still being processed in this store.",
        )

    try:
        chunks = await asyncio.to_thread(
            rag_ingest.quick_chunks, kind, file_content, filename, file_size
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc

    if chunks is None:
        job_id = await rag_ingest_jobs.enqueue(
            db,
            store_id=store.id,
            user_id=current_user.id,
            filename=filename,
            data=file_content,
            kind=kind,
            override_duplicates=override_duplicates,
        )
        audit(
            action="vector_store.upload",
            actor=current_user,
            target_type="vector_store",
            target_id=store.id,
            target_name=store.name,
            file_name=filename,
            file_size=file_size,
            points_inserted=0,
            replaced_duplicates=override_duplicates,
            queued=True,
        )
        return VectorStoreUploadResponse(
            chunks_processed=0, points_inserted=0, status="queued", job_id=job_id
        )

    config = decrypt_config(credential.encrypted_config)
    service = get_vector_store_service_from_config(config, credential.type)

    if not chunks:
        if override_duplicates:
            await asyncio.to_thread(service.delete_by_source, store.collection_name, filename)
        return VectorStoreUploadResponse(chunks_processed=0, points_inserted=0)

    texts = [chunk.text for chunk in chunks]
    metadata_list = [chunk.metadata for chunk in chunks]

    try:
        point_ids = await asyncio.to_thread(
            service.insert_batch, store.collection_name, texts, metadata_list
        )
    except VectorStoreBackendUnavailableError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to insert vectors: {e!s}",
        )

    # Drop the old version only once the new one is written, so a failed embed keeps it.
    if override_duplicates:
        await asyncio.to_thread(
            service.delete_by_source, store.collection_name, filename, point_ids
        )

    audit(
        action="vector_store.upload",
        actor=current_user,
        target_type="vector_store",
        target_id=store.id,
        target_name=store.name,
        file_name=filename,
        file_size=file_size,
        points_inserted=len(point_ids),
        replaced_duplicates=override_duplicates,
    )
    return VectorStoreUploadResponse(
        chunks_processed=len(chunks),
        points_inserted=len(point_ids),
    )


@router.get("/{vector_store_id}/ingest-jobs", response_model=VectorStoreIngestJobsResponse)
async def list_ingest_jobs(
    vector_store_id: uuid.UUID,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> VectorStoreIngestJobsResponse:
    """Uploads of this store that Heym is reading in the background, or failed to read."""
    store = await _get_accessible_store(vector_store_id, current_user.id, db)
    await rag_ingest_jobs.fail_stale_jobs(db, store.id)
    jobs, total = await rag_ingest_jobs.list_jobs(db, store.id, limit=limit, offset=offset)
    return VectorStoreIngestJobsResponse(
        jobs=[VectorStoreIngestJobResponse.model_validate(job) for job in jobs],
        total=total,
    )


@router.delete("/{vector_store_id}/ingest-jobs/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
async def dismiss_ingest_job(
    vector_store_id: uuid.UUID,
    job_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Remove a failed background upload from the store's list."""
    store = await _get_accessible_store(vector_store_id, current_user.id, db, require_write=True)
    outcome = await rag_ingest_jobs.dismiss(db, store.id, job_id)
    if outcome == "missing":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    if outcome == "running":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="This file is still being processed."
        )


@router.get("/{vector_store_id}/shares", response_model=list[VectorStoreShareResponse])
async def list_vector_store_shares(
    vector_store_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[VectorStoreShareResponse]:
    result = await db.execute(
        select(VectorStore).where(
            VectorStore.id == vector_store_id,
            VectorStore.owner_id == current_user.id,
        )
    )
    store = result.scalar_one_or_none()

    if store is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Vector store not found",
        )

    shares_result = await db.execute(
        select(VectorStoreShare, User)
        .join(User, VectorStoreShare.user_id == User.id)
        .where(VectorStoreShare.vector_store_id == vector_store_id)
    )
    rows = shares_result.all()

    return [
        VectorStoreShareResponse(
            id=share.id,
            user_id=user.id,
            email=user.email,
            name=user.name,
            permission=share.permission,
            shared_at=share.created_at,
        )
        for share, user in rows
    ]


@router.post("/{vector_store_id}/shares", response_model=VectorStoreShareResponse)
async def create_vector_store_share(
    vector_store_id: uuid.UUID,
    share_data: VectorStoreShareRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> VectorStoreShareResponse:
    result = await db.execute(
        select(VectorStore).where(
            VectorStore.id == vector_store_id,
            VectorStore.owner_id == current_user.id,
        )
    )
    store = result.scalar_one_or_none()

    if store is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Vector store not found",
        )

    target_user = await find_user_by_email(db, share_data.email)

    if target_user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )

    if target_user.id == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot share with yourself",
        )

    existing_result = await db.execute(
        select(VectorStoreShare).where(
            VectorStoreShare.vector_store_id == vector_store_id,
            VectorStoreShare.user_id == target_user.id,
        )
    )
    share = existing_result.scalar_one_or_none()

    if share is None:
        share = VectorStoreShare(
            vector_store_id=vector_store_id,
            user_id=target_user.id,
            permission=share_data.permission,
        )
        db.add(share)
        await db.flush()
        await db.refresh(share)
        audit(
            action="vector_store.share_add",
            actor=current_user,
            target_type="vector_store",
            target_id=vector_store_id,
            target_name=store.name,
            grantee_id=target_user.id,
            grantee_email=target_user.email,
            permission=share.permission,
        )
    elif share.permission != share_data.permission:
        previous_permission = share.permission
        share.permission = share_data.permission
        await db.flush()
        await db.refresh(share)
        audit(
            action="vector_store.share_update",
            actor=current_user,
            target_type="vector_store",
            target_id=vector_store_id,
            target_name=store.name,
            grantee_id=target_user.id,
            grantee_email=target_user.email,
            permission=share.permission,
            previous_permission=previous_permission,
        )

    return VectorStoreShareResponse(
        id=share.id,
        user_id=target_user.id,
        email=target_user.email,
        name=target_user.name,
        permission=share.permission,
        shared_at=share.created_at,
    )


@router.delete(
    "/{vector_store_id}/shares/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_vector_store_share(
    vector_store_id: uuid.UUID,
    user_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    result = await db.execute(
        select(VectorStore).where(
            VectorStore.id == vector_store_id,
            VectorStore.owner_id == current_user.id,
        )
    )
    store = result.scalar_one_or_none()

    if store is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Vector store not found",
        )

    share_result = await db.execute(
        select(VectorStoreShare).where(
            VectorStoreShare.vector_store_id == vector_store_id,
            VectorStoreShare.user_id == user_id,
        )
    )
    share = share_result.scalar_one_or_none()

    if share is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Share not found",
        )

    audit(
        action="vector_store.share_remove",
        actor=current_user,
        target_type="vector_store",
        target_id=vector_store_id,
        target_name=store.name,
        grantee_id=user_id,
    )
    await db.delete(share)
    await db.commit()


@router.get("/{vector_store_id}/team-shares", response_model=list[VectorStoreTeamShareResponse])
async def list_vector_store_team_shares(
    vector_store_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[VectorStoreTeamShareResponse]:
    result = await db.execute(
        select(VectorStore).where(
            VectorStore.id == vector_store_id,
            VectorStore.owner_id == current_user.id,
        )
    )
    store = result.scalar_one_or_none()
    if store is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Vector store not found",
        )
    shares_result = await db.execute(
        select(VectorStoreTeamShare, Team)
        .join(Team, Team.id == VectorStoreTeamShare.team_id)
        .where(VectorStoreTeamShare.vector_store_id == vector_store_id)
        .order_by(Team.name.asc())
    )
    return [
        VectorStoreTeamShareResponse(
            id=share.id,
            team_id=team.id,
            team_name=team.name,
            permission=share.permission,
            shared_at=share.created_at,
        )
        for share, team in shares_result.all()
    ]


@router.post("/{vector_store_id}/team-shares", response_model=VectorStoreTeamShareResponse)
async def create_vector_store_team_share(
    vector_store_id: uuid.UUID,
    payload: VectorStoreTeamShareRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> VectorStoreTeamShareResponse:
    result = await db.execute(
        select(VectorStore).where(
            VectorStore.id == vector_store_id,
            VectorStore.owner_id == current_user.id,
        )
    )
    store = result.scalar_one_or_none()
    if store is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Vector store not found",
        )
    team_result = await db.execute(
        select(Team)
        .join(TeamMember, TeamMember.team_id == Team.id)
        .where(Team.id == payload.team_id, TeamMember.user_id == current_user.id)
    )
    team = team_result.scalar_one_or_none()
    if not team:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Team not found or you are not a member",
        )
    existing = await db.execute(
        select(VectorStoreTeamShare).where(
            VectorStoreTeamShare.vector_store_id == vector_store_id,
            VectorStoreTeamShare.team_id == payload.team_id,
        )
    )
    share = existing.scalar_one_or_none()
    if share is None:
        share = VectorStoreTeamShare(
            vector_store_id=vector_store_id,
            team_id=payload.team_id,
            permission=payload.permission,
        )
        db.add(share)
        await db.flush()
        await db.refresh(share)
        await db.commit()
        audit(
            action="vector_store.team_share_add",
            actor=current_user,
            target_type="vector_store",
            target_id=vector_store_id,
            target_name=store.name,
            team_id=team.id,
            team_name=team.name,
            permission=share.permission,
        )
    elif share.permission != payload.permission:
        previous_permission = share.permission
        share.permission = payload.permission
        await db.flush()
        await db.refresh(share)
        await db.commit()
        audit(
            action="vector_store.team_share_update",
            actor=current_user,
            target_type="vector_store",
            target_id=vector_store_id,
            target_name=store.name,
            team_id=team.id,
            team_name=team.name,
            permission=share.permission,
            previous_permission=previous_permission,
        )
    return VectorStoreTeamShareResponse(
        id=share.id,
        team_id=team.id,
        team_name=team.name,
        permission=share.permission,
        shared_at=share.created_at,
    )


@router.delete(
    "/{vector_store_id}/team-shares/{team_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_vector_store_team_share(
    vector_store_id: uuid.UUID,
    team_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    result = await db.execute(
        select(VectorStore).where(
            VectorStore.id == vector_store_id,
            VectorStore.owner_id == current_user.id,
        )
    )
    store = result.scalar_one_or_none()
    if store is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Vector store not found",
        )
    share_result = await db.execute(
        select(VectorStoreTeamShare).where(
            VectorStoreTeamShare.vector_store_id == vector_store_id,
            VectorStoreTeamShare.team_id == team_id,
        )
    )
    share = share_result.scalar_one_or_none()
    if share is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Team share not found",
        )
    audit(
        action="vector_store.team_share_remove",
        actor=current_user,
        target_type="vector_store",
        target_id=vector_store_id,
        target_name=store.name,
        team_id=team_id,
    )
    await db.delete(share)
    await db.commit()


@router.get("/{vector_store_id}/items", response_model=VectorStoreItemsResponse)
async def list_vector_store_items(
    vector_store_id: uuid.UUID,
    limit: int = 1000,
    text_truncate_length: int = 5000,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> VectorStoreItemsResponse:
    store = await _get_accessible_store(vector_store_id, current_user.id, db)

    cred_result = await db.execute(select(Credential).where(Credential.id == store.credential_id))
    credential = cred_result.scalar_one_or_none()
    if not credential:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Credential not found",
        )

    service = _store_service(credential)

    # Every chunk is read, page by page; keep the event loop free meanwhile.
    source_groups, total_items = await asyncio.to_thread(
        service.list_items,
        store.collection_name,
        limit=limit,
        text_truncate_length=text_truncate_length,
    )

    return VectorStoreItemsResponse(
        sources=[
            VectorStoreSourceGroup(
                source=sg.source,
                file_size=sg.file_size,
                chunk_count=sg.chunk_count,
                items=[
                    VectorStoreItem(
                        id=item.id,
                        text=item.text,
                        source=item.source,
                        metadata=item.metadata,
                    )
                    for item in sg.items
                ],
            )
            for sg in source_groups
        ],
        total_items=total_items,
    )


@router.post("/{vector_store_id}/search", response_model=VectorStoreSearchResponse)
async def search_vector_store(
    vector_store_id: uuid.UUID,
    body: VectorStoreSearchRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> VectorStoreSearchResponse:
    """The chunks a RAG node's search returns for a query, to test a store's retrieval."""
    store = await _get_accessible_store(vector_store_id, current_user.id, db)

    cred_result = await db.execute(select(Credential).where(Credential.id == store.credential_id))
    credential = cred_result.scalar_one_or_none()
    if not credential:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Credential not found",
        )

    service = _store_service(credential)
    try:
        # Embedding the query calls the provider; keep the event loop free meanwhile.
        results = await asyncio.to_thread(
            service.search, store.collection_name, body.query, limit=body.limit
        )
    except Exception as exc:
        logger.warning("Vector store search failed for %s: %s", vector_store_id, exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="The vector store could not be searched. Check its credential and try again.",
        ) from exc

    return VectorStoreSearchResponse(
        results=[
            VectorStoreSearchResult(
                id=result.id,
                text=result.text,
                score=result.score,
                source=result.metadata.get("source"),
                metadata=result.metadata,
            )
            for result in results
        ]
    )


@router.delete(
    "/{vector_store_id}/items/by-source",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_items_by_source(
    vector_store_id: uuid.UUID,
    source: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    store = await _get_accessible_store(vector_store_id, current_user.id, db, require_write=True)

    cred_result = await db.execute(select(Credential).where(Credential.id == store.credential_id))
    credential = cred_result.scalar_one_or_none()
    if not credential:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Credential not found",
        )

    config = decrypt_config(credential.encrypted_config)
    service = get_vector_store_service_from_config(config, credential.type)
    audit(
        action="vector_store.items_delete_by_source",
        actor=current_user,
        target_type="vector_store",
        target_id=store.id,
        target_name=store.name,
        source=source,
    )
    service.delete_by_source(store.collection_name, source)


@router.delete(
    "/{vector_store_id}/items/{point_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_item(
    vector_store_id: uuid.UUID,
    point_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    store = await _get_accessible_store(vector_store_id, current_user.id, db, require_write=True)

    cred_result = await db.execute(select(Credential).where(Credential.id == store.credential_id))
    credential = cred_result.scalar_one_or_none()
    if not credential:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Credential not found",
        )

    config = decrypt_config(credential.encrypted_config)
    service = get_vector_store_service_from_config(config, credential.type)
    audit(
        action="vector_store.item_delete",
        actor=current_user,
        target_type="vector_store",
        target_id=store.id,
        target_name=store.name,
        point_id=point_id,
    )
    service.delete_point(store.collection_name, point_id)


async def _get_store_with_permission(
    vector_store_id: uuid.UUID,
    user_id: uuid.UUID,
    db: AsyncSession,
    require_write: bool = False,
) -> tuple[VectorStore, str]:
    """The store and the user's strongest permission; 404 when unreachable.

    ``require_write`` turns a read-only share into a 403.
    """
    reached = await get_vector_store_with_permission(db, vector_store_id, user_id)
    if reached is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Vector store not found",
        )
    store, permission = reached
    if require_write and not can_write(permission):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Write access required")
    return store, permission


async def _get_accessible_store(
    vector_store_id: uuid.UUID,
    user_id: uuid.UUID,
    db: AsyncSession,
    require_write: bool = False,
) -> VectorStore:
    store, _permission = await _get_store_with_permission(
        vector_store_id, user_id, db, require_write=require_write
    )
    return store
