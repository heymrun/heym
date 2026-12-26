import csv
import io
import json
import math
import re
import uuid
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import StreamingResponse
from sqlalchemy import delete as sa_delete
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.api.download_headers import attachment_disposition
from app.db.json_codec import replace_lone_surrogates
from app.db.models import (
    LLM_CREDENTIAL_TYPES,
    DataTable,
    DataTableRow,
    DataTableShare,
    DataTableTeamShare,
    Team,
    TeamMember,
    User,
)
from app.db.session import get_db
from app.models.schemas import (
    DataTableColumnDef,
    DataTableCreate,
    DataTableImportResponse,
    DataTableListResponse,
    DataTableResponse,
    DataTableRowCreate,
    DataTableRowResponse,
    DataTableRowUpdate,
    DataTableSchemaGenerateRequest,
    DataTableSchemaSuggestionResponse,
    DataTableShareRequest,
    DataTableShareResponse,
    DataTableTeamShareRequest,
    DataTableTeamShareResponse,
    DataTableUpdate,
)
from app.services.audit_log import audit
from app.services.csv_utils import strip_leading_blank_lines
from app.services.data_table_access import (
    PERMISSION_READ,
    get_data_table_with_permission,
)
from app.services.encryption import decrypt_config
from app.services.google_endpoint import llm_base_url
from app.services.llm_provider import is_reasoning_model
from app.services.llm_service import execute_llm
from app.services.llm_trace import LLMTraceContext
from app.services.model_router import build_router_for_credential
from app.services.streamed_operations import run_ai_operation
from app.services.upload_limits import read_upload_file_limited
from app.services.user_lookup import find_user_by_email

router = APIRouter()


# ── Helpers ──────────────────────────────────────────────────────────────────

_ALLOWED_COLUMN_TYPES = {"string", "number", "boolean", "date", "json"}
_SCHEMA_JSON_BLOCK_PATTERN = re.compile(r"```(?:json)?\s*([\s\S]*?)```", re.IGNORECASE)


def _normalize_generated_columns(
    raw_columns: Any, existing_names: set[str]
) -> list[DataTableColumnDef]:
    """Coerce LLM-proposed columns into a valid DataTableColumnDef list.

    Drops blank names, dedupes (case-insensitive) against existing_names and within
    the batch, coerces unknown types to "string", and assigns sequential order.
    """
    if not isinstance(raw_columns, list):
        return []
    seen = {name.lower() for name in existing_names}
    result: list[DataTableColumnDef] = []
    for raw in raw_columns:
        if not isinstance(raw, dict):
            continue
        name = str(raw.get("name") or "").strip()
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        col_type = str(raw.get("type") or "string").strip().lower()
        if col_type not in _ALLOWED_COLUMN_TYPES:
            col_type = "string"
        result.append(
            DataTableColumnDef(
                name=name,
                type=col_type,
                required=bool(raw.get("required", False)),
                unique=bool(raw.get("unique", False)),
                defaultValue=raw.get("defaultValue"),
                order=len(result),
            )
        )
    return result


def _parse_json_object(raw: str) -> dict[str, Any] | None:
    """Parse a JSON object, accepting one common LLM error: trailing commas."""
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        try:
            parsed = json.loads(re.sub(r",(\s*[}\]])", r"\1", raw))
        except json.JSONDecodeError:
            return None
    return parsed if isinstance(parsed, dict) else None


def _extract_schema_payload(content: str) -> dict[str, Any] | None:
    """Pull a JSON object out of a model response (fenced block or bare JSON)."""
    candidates = [m.group(1).strip() for m in _SCHEMA_JSON_BLOCK_PATTERN.finditer(content)]
    candidates.append(content.strip())
    for candidate in candidates:
        parsed = _parse_json_object(candidate)
        if parsed is not None:
            return parsed
    return None


def _build_schema_system_prompt(extending: bool) -> str:
    base = (
        "You design schemas for a no-code data table. Given a user's description or "
        "pasted JSON, infer the columns. Reply with exactly one fenced ```json code "
        "block containing an object: "
        '{"name": string, "description": string, "columns": '
        '[{"name": string, "type": one of "string"|"number"|"boolean"|"date"|"json", '
        '"required": boolean, "unique": boolean, "defaultValue": value or null}]}. '
        "Use simple lower_snake_case column names. Do not add an id column. "
        "Return only the JSON block, no prose."
    )
    if extending:
        base += (
            " The table already exists; propose ONLY new columns that are not already "
            "present. The name and description fields will be ignored."
        )
    return base


def _build_schema_user_prompt(prompt: str, existing_cols: list[DataTableColumnDef]) -> str:
    if existing_cols:
        existing_desc = ", ".join(f"{c.name} ({c.type})" for c in existing_cols)
        return f"Existing columns: {existing_desc}\n\nRequest:\n{prompt}"
    return prompt


async def _get_data_table_with_access(
    table_id: uuid.UUID,
    user_id: uuid.UUID,
    db: AsyncSession,
    require_write: bool = False,
) -> DataTable:
    """Return the DataTable if user has access, raising 404 otherwise.

    The highest permission across the user's direct share and every team share wins.
    """
    reached = await get_data_table_with_permission(db, table_id, user_id)
    if reached is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Data table not found")
    table, permission = reached
    if require_write and permission == PERMISSION_READ:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Write access required")
    return table


async def _row_count(table_id: uuid.UUID, db: AsyncSession) -> int:
    result = await db.execute(
        select(func.count()).select_from(DataTableRow).where(DataTableRow.table_id == table_id)
    )
    return result.scalar() or 0


def _row_sort_clause(sort_by: str, sort_direction: str) -> Any:
    sort_columns = {
        "created_at": DataTableRow.created_at,
        "updated_at": DataTableRow.updated_at,
    }
    column = sort_columns.get(sort_by)
    if column is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="sort_by must be one of: created_at, updated_at",
        )
    if sort_direction not in {"asc", "desc"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="sort_direction must be asc or desc",
        )
    return column.asc() if sort_direction == "asc" else column.desc()


def _parse_number_text(value: str) -> int | float:
    """Parse a number cell: an integer stays an int, `1.5` and `1e-05` become floats."""
    try:
        return int(value)
    except ValueError:
        number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"could not convert string to a finite number: {value!r}")
    return number


def _coerce_row_data(data: dict, columns: list[dict]) -> tuple[dict, list[str]]:
    """Coerce row values to their declared column types, returning (coerced_data, errors)."""
    import json as _json

    col_map = {col["name"]: col for col in columns}
    result = dict(data)
    errors: list[str] = []
    for key, value in list(result.items()):
        col = col_map.get(key)
        if not col or value is None or value == "":
            continue
        col_type = col.get("type", "string")
        try:
            if col_type == "number":
                if isinstance(value, str):
                    result[key] = _parse_number_text(value)
                elif isinstance(value, bool):
                    result[key] = int(value)
            elif col_type == "boolean":
                if isinstance(value, str):
                    result[key] = value.lower() in ("true", "1", "yes")
                elif isinstance(value, (int, float)):
                    result[key] = bool(value)
            elif col_type == "json":
                if isinstance(value, str):
                    result[key] = _json.loads(value)
            elif col_type == "string":
                if not isinstance(value, str):
                    result[key] = str(value)
        except (ValueError, TypeError, _json.JSONDecodeError) as e:
            errors.append(f"Invalid {col_type} value for '{key}': {e}")
    return result, errors


def _validate_row_data(data: dict, columns: list[dict]) -> list[str]:
    """Validate row data against column schema, returning list of error messages."""
    errors: list[str] = []
    col_map = {col["name"]: col for col in columns}
    for col in columns:
        name = col["name"]
        required = col.get("required", False)
        # null and "" are missing too; 0 and false are values.
        if required and _is_blank(data.get(name)) and col.get("defaultValue") is None:
            errors.append(f"Missing required field: {name}")
    for key in data:
        if key not in col_map:
            errors.append(f"Unknown column: {key}")
    return errors


def _reject_duplicate_column_names(columns: list) -> None:
    """Two columns with one name would read and write the same row key."""
    seen: set[str] = set()
    for column in columns:
        if column.name in seen:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Duplicate column name: {column.name}",
            )
        seen.add(column.name)


def _apply_defaults(data: dict, columns: list[dict]) -> dict:
    """Fill in default values for missing columns, and for a required column left blank."""
    result = dict(data)
    for col in columns:
        name = col["name"]
        if col.get("defaultValue") is None:
            continue
        if name not in result or (col.get("required") and _is_blank(result[name])):
            result[name] = col["defaultValue"]
    return result


def _is_blank(value: object) -> bool:
    """null and "" leave a column empty; 0 and false do not."""
    return value is None or value == ""


def _validate_row_changes(changes: dict, columns: list[dict]) -> list[str]:
    """Validate the values a row update changes: known columns, and no required one emptied."""
    col_map = {col["name"]: col for col in columns}
    errors: list[str] = []
    for key, value in changes.items():
        col = col_map.get(key)
        if col is None:
            errors.append(f"Unknown column: {key}")
        elif col.get("required") and _is_blank(value):
            errors.append(f"Missing required field: {key}")
    return errors


def _changed_values(stored: object, sent: dict) -> dict:
    """The values a row update changes, compared with what the row stores.

    Heym Work sends the whole row on every edit, so a row that already breaks a rule
    has to stay editable: only the values that change are checked.
    """
    current = stored if isinstance(stored, dict) else {}
    return {
        key: value for key, value in sent.items() if key not in current or current[key] != value
    }


def _column_names(columns: list[dict]) -> set[str]:
    """Return valid column names from stored DataTable column definitions."""
    return {
        str(col.get("name"))
        for col in columns
        if isinstance(col, dict) and str(col.get("name") or "").strip()
    }


def _renamed_columns(old_columns: object, new_columns: list[dict]) -> dict[str, str]:
    """Old name -> new name for each column whose id stays and whose name changes.

    A new name that another column also has is left out: moving the values there would
    overwrite that column's own values.
    """
    new_names = {str(col.get("id")): col.get("name") for col in new_columns}
    renamed: dict[str, str] = {}
    for col in old_columns if isinstance(old_columns, list) else []:
        if not isinstance(col, dict) or not col.get("name"):
            continue
        column_id = str(col.get("id"))
        new_name = new_names.get(column_id)
        if not new_name or new_name == col["name"]:
            continue
        if any(name == new_name and cid != column_id for cid, name in new_names.items()):
            continue
        renamed[str(col["name"])] = str(new_name)
    return renamed


async def _prune_rows_to_columns(
    table_id: uuid.UUID,
    columns: list[dict],
    db: AsyncSession,
    updated_by: uuid.UUID,
    renamed: dict[str, str] | None = None,
) -> list[dict]:
    """Remove row JSON keys that no longer exist in the table schema, returning the rows' data.

    A renamed column's values move to its new name instead of being removed.
    """
    allowed_names = _column_names(columns)
    renamed = renamed or {}
    # A key that a renamed column moves into only takes the renamed column's value.
    moved_keys = set(renamed) | set(renamed.values())
    result = await db.execute(select(DataTableRow).where(DataTableRow.table_id == table_id))
    rows = result.scalars().all()
    kept: list[dict] = []
    for row in rows:
        row_data = row.data if isinstance(row.data, dict) else {}
        pruned_data = {
            key: value
            for key, value in row_data.items()
            if key in allowed_names and key not in moved_keys
        }
        for old_name, new_name in renamed.items():
            if old_name in row_data:
                pruned_data[new_name] = row_data[old_name]
        if pruned_data != row_data:
            row.data = pruned_data
            row.updated_by = updated_by
        kept.append(pruned_data)
    return kept


def _new_unique_duplicate(
    old_columns: object, new_columns: list[dict], rows: list[dict]
) -> str | None:
    """A message naming a value two rows share in a column that becomes unique, if any.

    Checked when a column turns unique or a unique column changes type, with the row
    checks' comparison: 1 and 1.0 are one number, empty values and boolean columns skip.
    """
    old = (
        [col for col in old_columns if isinstance(col, dict)]
        if isinstance(old_columns, list)
        else []
    )
    old_by_id = {str(col.get("id")): col for col in old}
    old_by_name = {col.get("name"): col for col in old}
    for col in new_columns:
        col_type = str(col.get("type", "string")).lower()
        if not col.get("unique") or col_type == "boolean":
            continue
        before = old_by_id.get(str(col.get("id"))) or old_by_name.get(col.get("name"))
        if (
            before is not None
            and before.get("unique")
            and str(before.get("type", "string")).lower() == col_type
        ):
            continue
        seen: set[str] = set()
        for data in rows:
            value = data.get(col["name"])
            if _is_blank(value):
                continue
            normalized = _normalize_unique_value(value, col_type)
            if normalized in seen:
                return (
                    f"Cannot make '{col['name']}' unique: more than one row has the value "
                    f"{normalized}"
                )
            seen.add(normalized)
    return None


def _row_timestamps(index: int) -> dict:
    """Timestamps for the index-th row one request writes, so the rows keep their order.

    `now()` is the transaction's start time: every row of one import or clone got the
    same created_at, and listing them fell back to the random row id.
    """
    stamp = func.now() + timedelta(microseconds=index)
    return {"created_at": stamp, "updated_at": stamp}


def _normalize_unique_value(value: Any, col_type: str = "string") -> str:
    """Normalize unique column value for comparison with PostgreSQL JSONB text."""
    if isinstance(value, bool) or col_type == "boolean":
        return "true" if (value is True or str(value).lower() in ("true", "1", "yes")) else "false"
    if col_type == "number":
        # 1, 1.0 and "1.00" are one number; JSONB keeps them as written.
        try:
            number = Decimal(str(value))
        except InvalidOperation:
            return str(value)
        # A value past float range (1e200000) is left as written, as before.
        if number.is_finite() and math.isfinite(float(number)):
            if number == number.to_integral_value():
                return str(int(number))
            return format(number.normalize(), "f")
    return replace_lone_surrogates(str(value))


def _prepare_unique_checks(
    data: dict,
    columns: list[dict],
) -> tuple[list[tuple[str, str]], dict[str, str]]:
    """Extract (col_name, normalized_value) checks for unique columns.

    Boolean columns are skipped because a unique boolean column allows at most
    two rows (True and False), making normal tables with >2 rows unusable.
    """
    col_type_map = {
        col.get("name"): col.get("type", "string")
        for col in columns
        if isinstance(col, dict) and col.get("name")
    }

    unique_checks: list[tuple[str, str]] = []
    for col in columns:
        if not isinstance(col, dict) or not col.get("unique"):
            continue
        col_type = str(col_type_map.get(col.get("name", ""), col.get("type", "string"))).lower()
        if col_type == "boolean":
            continue
        name = col.get("name")
        if not name or name not in data:
            continue
        value = data[name]
        if value is None or value == "":
            continue
        val_str = _normalize_unique_value(value, col_type)
        unique_checks.append((name, val_str))

    return unique_checks, col_type_map


_JSON_NUMBER = re.compile(r"-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?")


def _unique_lock_statement(table_id: str | uuid.UUID) -> tuple[str, dict]:
    """Build the statement that serialises unique-constraint checks for one table.

    Unique columns live in JSONB, so no database index can enforce them. A plain
    check-then-insert lets two concurrent writers both see "no conflict" and both
    insert. ``SELECT ... FOR UPDATE`` cannot help because a brand-new value has no
    row to lock yet. A transaction-scoped advisory lock, taken before the check, makes
    the second writer wait until the first commits, so its check then sees the row.

    One lock per table (not per value) keeps bulk and CSV imports from exhausting
    PostgreSQL's lock slots. ``pg_advisory_xact_lock`` is re-entrant within a session
    and released automatically on commit or rollback.
    """
    return (
        "SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))",
        {"lock_key": f"data_table_unique:{table_id}"},
    )


def _compares_as_number(col_value: str, col_type: object) -> bool:
    """Whether a number column's value is also compared as a jsonb number.

    String columns compare text only, and a value too large for a float (1e200000)
    would overflow PostgreSQL's numeric cast.
    """
    if str(col_type).lower() != "number" or not _JSON_NUMBER.fullmatch(col_value):
        return False
    return math.isfinite(float(col_value))


def _build_unique_query(
    table_id: str | uuid.UUID,
    unique_checks: list[tuple[str, str]],
    exclude_row_id: str | uuid.UUID | None = None,
    col_type_map: dict[str, str] | None = None,
) -> tuple[str, dict]:
    """Build the SQL query and parameter dict for checking unique constraints."""
    conditions = []
    params: dict = {"table_id": str(table_id)}
    for i, (col_name, col_value) in enumerate(unique_checks):
        condition = f"data ->> :cn{i} = :cv{i}"
        if _compares_as_number(col_value, (col_type_map or {}).get(col_name)):
            # A number stored as 1.0 reads back as the text "1.0"; jsonb compares it as 1.
            condition = f"({condition} OR CAST(data -> :cn{i} AS jsonb) = CAST(:cv{i} AS jsonb))"
        conditions.append(condition)
        params[f"cn{i}"] = col_name
        params[f"cv{i}"] = col_value

    sql = f"SELECT data FROM data_table_rows WHERE table_id = :table_id AND ({' OR '.join(conditions)})"
    if exclude_row_id is not None:
        sql += " AND id != :exclude_id"
        params["exclude_id"] = str(exclude_row_id)
    return sql, params


def _find_unique_violations(
    unique_checks: list[tuple[str, str]],
    existing_rows: list,
    col_type_map: dict[str, str],
) -> list[str]:
    """Check fetched database rows against unique_checks and return conflict error messages."""
    errors: list[str] = []
    for col_name, col_value in unique_checks:
        col_type = col_type_map.get(col_name, "string")
        for row in existing_rows:
            row_data = row[0] if isinstance(row[0], dict) else {}
            row_val = row_data.get(col_name)
            if row_val is None or row_val == "":
                continue
            row_str = _normalize_unique_value(row_val, col_type)
            if row_str == col_value:
                errors.append(f"Duplicate value for unique column '{col_name}': {col_value}")
                break
    return errors


async def _check_unique_constraints(
    table_id: uuid.UUID | str,
    data: dict,
    columns: list[dict],
    db: AsyncSession,
    exclude_row_id: uuid.UUID | str | None = None,
) -> list[str]:
    """Check unique constraints for columns marked as unique. Uses a single query."""
    from sqlalchemy import text

    unique_checks, col_type_map = _prepare_unique_checks(data, columns)
    if not unique_checks:
        return []

    # Must stay held until the caller's transaction commits (get_db does that after the
    # handler returns), so the lock covers the INSERT/UPDATE that follows this check.
    lock_sql, lock_params = _unique_lock_statement(table_id)
    await db.execute(text(lock_sql), lock_params)

    sql, params = _build_unique_query(table_id, unique_checks, exclude_row_id, col_type_map)
    result = await db.execute(text(sql), params)
    existing_rows = result.fetchall()

    return _find_unique_violations(unique_checks, existing_rows, col_type_map)


def _check_unique_constraints_sync(
    table_id: uuid.UUID | str,
    data: dict,
    columns: list[dict],
    db: Any,
    exclude_row_id: uuid.UUID | str | None = None,
) -> list[str]:
    """Check unique constraints synchronously for node execution."""
    from sqlalchemy import text

    unique_checks, col_type_map = _prepare_unique_checks(data, columns)
    if not unique_checks:
        return []

    # Held until the node's db.commit(), so it covers the write that follows this check.
    lock_sql, lock_params = _unique_lock_statement(table_id)
    db.execute(text(lock_sql), lock_params)

    sql, params = _build_unique_query(table_id, unique_checks, exclude_row_id, col_type_map)
    result = db.execute(text(sql), params)
    existing_rows = result.fetchall()

    return _find_unique_violations(unique_checks, existing_rows, col_type_map)


# ── DataTable CRUD ───────────────────────────────────────────────────────────


@router.get("", response_model=list[DataTableListResponse])
async def list_data_tables(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[DataTableListResponse]:
    # Owned tables
    owned_result = await db.execute(
        select(DataTable)
        .where(DataTable.owner_id == current_user.id)
        .order_by(DataTable.created_at.desc())
    )
    owned = owned_result.scalars().all()

    # User-shared tables
    shared_result = await db.execute(
        select(DataTable, User.email, DataTableShare.permission)
        .join(DataTableShare, DataTableShare.table_id == DataTable.id)
        .join(User, User.id == DataTable.owner_id)
        .where(DataTableShare.user_id == current_user.id)
        .order_by(DataTable.created_at.desc())
    )
    shared = shared_result.all()

    # Team-shared tables
    team_result = await db.execute(
        select(DataTable, Team.name, DataTableTeamShare.permission)
        .join(DataTableTeamShare, DataTableTeamShare.table_id == DataTable.id)
        .join(TeamMember, TeamMember.team_id == DataTableTeamShare.team_id)
        .join(Team, Team.id == DataTableTeamShare.team_id)
        .where(TeamMember.user_id == current_user.id)
        .order_by(DataTable.created_at.desc())
    )
    team_shared = team_result.all()

    seen_ids: set[uuid.UUID] = set()
    responses: list[DataTableListResponse] = []

    for table in owned:
        count = await _row_count(table.id, db)
        responses.append(
            DataTableListResponse(
                id=table.id,
                name=table.name,
                description=table.description,
                column_count=len(table.columns or []),
                row_count=count,
                owner_id=table.owner_id,
                is_shared=False,
                created_at=table.created_at,
                updated_at=table.updated_at,
            )
        )
        seen_ids.add(table.id)

    # A table can be shared several ways (directly and through one or more teams). Keep
    # the share with the highest permission; on a tie the earlier one (direct) is kept.
    best_shares: dict[uuid.UUID, tuple[DataTable, str, str | None, str | None]] = {}
    for table, owner_email, permission in shared:
        best_shares.setdefault(table.id, (table, permission, owner_email, None))
    for table, team_name, permission in team_shared:
        current = best_shares.get(table.id)
        if current is None or (permission == "write" and current[1] != "write"):
            best_shares[table.id] = (table, permission, None, team_name)

    for table, permission, owner_email, team_name in best_shares.values():
        if table.id in seen_ids:
            continue
        seen_ids.add(table.id)
        count = await _row_count(table.id, db)
        responses.append(
            DataTableListResponse(
                id=table.id,
                name=table.name,
                description=table.description,
                column_count=len(table.columns or []),
                row_count=count,
                owner_id=table.owner_id,
                is_shared=True,
                shared_by=owner_email,
                shared_by_team=team_name,
                permission=permission,
                created_at=table.created_at,
                updated_at=table.updated_at,
            )
        )

    return responses


@router.post("", response_model=DataTableResponse, status_code=status.HTTP_201_CREATED)
async def create_data_table(
    data: DataTableCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DataTableResponse:
    existing = await db.execute(
        select(DataTable).where(DataTable.owner_id == current_user.id, DataTable.name == data.name)
    )
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Data table with this name already exists",
        )

    _reject_duplicate_column_names(data.columns)
    columns_json = [col.model_dump(mode="json") for col in data.columns]
    for i, col in enumerate(columns_json):
        col["id"] = str(col.get("id", uuid.uuid4()))
        col["order"] = col.get("order", i)

    table = DataTable(
        name=data.name,
        description=data.description,
        columns=columns_json,
        owner_id=current_user.id,
    )
    db.add(table)
    await db.flush()
    await db.refresh(table)

    audit(
        action="data_table.create",
        actor=current_user,
        target_type="data_table",
        target_id=table.id,
        target_name=table.name,
        columns=len(columns_json),
    )
    return DataTableResponse(
        id=table.id,
        name=table.name,
        description=table.description,
        columns=table.columns,
        owner_id=table.owner_id,
        row_count=0,
        created_at=table.created_at,
        updated_at=table.updated_at,
    )


@router.get("/{table_id}", response_model=DataTableResponse)
async def get_data_table(
    table_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DataTableResponse:
    table = await _get_data_table_with_access(table_id, current_user.id, db)
    count = await _row_count(table.id, db)

    return DataTableResponse(
        id=table.id,
        name=table.name,
        description=table.description,
        columns=table.columns,
        owner_id=table.owner_id,
        row_count=count,
        created_at=table.created_at,
        updated_at=table.updated_at,
    )


@router.put("/{table_id}", response_model=DataTableResponse)
async def update_data_table(
    table_id: uuid.UUID,
    data: DataTableUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DataTableResponse:
    table = await _get_data_table_with_access(table_id, current_user.id, db, require_write=True)
    if table.owner_id != current_user.id and (
        data.name is not None or data.description is not None
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the owner can rename a data table or change its description",
        )

    if data.name is not None:
        existing = await db.execute(
            select(DataTable).where(
                DataTable.owner_id == current_user.id,
                DataTable.name == data.name,
                DataTable.id != table_id,
            )
        )
        if existing.scalar_one_or_none():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Data table with this name already exists",
            )
        table.name = data.name

    if data.description is not None:
        table.description = data.description

    if data.columns is not None:
        _reject_duplicate_column_names(data.columns)
        columns_json = [col.model_dump(mode="json") for col in data.columns]
        for i, col in enumerate(columns_json):
            col["id"] = str(col.get("id", uuid.uuid4()))
            col["order"] = col.get("order", i)
        renamed = _renamed_columns(table.columns, columns_json)
        rows = await _prune_rows_to_columns(table_id, columns_json, db, current_user.id, renamed)
        duplicate = _new_unique_duplicate(table.columns, columns_json, rows)
        if duplicate:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=duplicate)
        table.columns = columns_json

    await db.flush()
    await db.refresh(table)
    count = await _row_count(table.id, db)

    audit(
        action="data_table.update",
        actor=current_user,
        target_type="data_table",
        target_id=table.id,
        target_name=table.name,
        columns_changed=data.columns is not None,
    )
    return DataTableResponse(
        id=table.id,
        name=table.name,
        description=table.description,
        columns=table.columns,
        owner_id=table.owner_id,
        row_count=count,
        created_at=table.created_at,
        updated_at=table.updated_at,
    )


@router.delete("/{table_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_data_table(
    table_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    result = await db.execute(
        select(DataTable).where(DataTable.id == table_id, DataTable.owner_id == current_user.id)
    )
    table = result.scalar_one_or_none()
    if table is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Data table not found")
    audit(
        action="data_table.delete",
        actor=current_user,
        target_type="data_table",
        target_id=table.id,
        target_name=table.name,
    )
    await db.delete(table)


@router.post(
    "/{table_id}/clone", response_model=DataTableResponse, status_code=status.HTTP_201_CREATED
)
async def clone_data_table(
    table_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DataTableResponse:
    """Duplicate a data table (columns + all rows) into a new table owned by the user."""
    source = await _get_data_table_with_access(table_id, current_user.id, db)

    new_name = f"{source.name} (Copy)"
    count = 1
    while True:
        existing = await db.execute(
            select(DataTable).where(
                DataTable.owner_id == current_user.id,
                DataTable.name == new_name,
            )
        )
        if existing.scalar_one_or_none() is None:
            break
        count += 1
        new_name = f"{source.name} (Copy {count})"

    new_table = DataTable(
        name=new_name,
        description=source.description,
        columns=source.columns,
        owner_id=current_user.id,
    )
    db.add(new_table)
    await db.flush()

    source_rows = await db.execute(
        select(DataTableRow)
        .where(DataTableRow.table_id == source.id)
        .order_by(DataTableRow.created_at.asc(), DataTableRow.id.asc())
    )
    row_count = 0
    for src_row in source_rows.scalars():
        db.add(
            DataTableRow(
                table_id=new_table.id,
                data=src_row.data,
                created_by=current_user.id,
                updated_by=current_user.id,
                **_row_timestamps(row_count),
            )
        )
        row_count += 1

    await db.flush()
    await db.refresh(new_table)

    audit(
        action="data_table.clone",
        actor=current_user,
        target_type="data_table",
        target_id=new_table.id,
        target_name=new_table.name,
        source_id=source.id,
        source_name=source.name,
        rows_copied=row_count,
    )
    return DataTableResponse(
        id=new_table.id,
        name=new_table.name,
        description=new_table.description,
        columns=new_table.columns,
        owner_id=new_table.owner_id,
        row_count=row_count,
        created_at=new_table.created_at,
        updated_at=new_table.updated_at,
    )


# ── Row CRUD ─────────────────────────────────────────────────────────────────


@router.get("/{table_id}/rows", response_model=list[DataTableRowResponse])
async def list_rows(
    table_id: uuid.UUID,
    limit: int = Query(50, ge=0),
    offset: int = Query(0, ge=0),
    sort_by: str = Query("created_at", pattern=r"^(created_at|updated_at)$"),
    sort_direction: str = Query("desc", pattern=r"^(asc|desc)$"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[DataTableRowResponse]:
    table = await _get_data_table_with_access(table_id, current_user.id, db)
    columns = table.columns or []
    query = (
        select(DataTableRow)
        .where(DataTableRow.table_id == table_id)
        .order_by(_row_sort_clause(sort_by, sort_direction), DataTableRow.id.asc())
        .offset(offset)
    )
    if limit > 0:
        query = query.limit(limit)
    result = await db.execute(query)
    rows = result.scalars().all()
    return [
        DataTableRowResponse(
            id=r.id,
            table_id=r.table_id,
            data=_coerce_row_data(r.data, columns)[0] if columns else r.data,
            created_by=r.created_by,
            updated_by=r.updated_by,
            created_at=r.created_at,
            updated_at=r.updated_at,
        )
        for r in rows
    ]


@router.post(
    "/{table_id}/rows", response_model=DataTableRowResponse, status_code=status.HTTP_201_CREATED
)
async def create_row(
    table_id: uuid.UUID,
    row_data: DataTableRowCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DataTableRowResponse:
    table = await _get_data_table_with_access(table_id, current_user.id, db, require_write=True)
    data = _apply_defaults(row_data.data, table.columns or [])
    data, coerce_errors = _coerce_row_data(data, table.columns or [])
    errors = coerce_errors + _validate_row_data(data, table.columns or [])
    if errors:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="; ".join(errors))

    unique_errors = await _check_unique_constraints(table_id, data, table.columns or [], db)
    if unique_errors:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="; ".join(unique_errors))

    row = DataTableRow(
        table_id=table_id, data=data, created_by=current_user.id, updated_by=current_user.id
    )
    db.add(row)
    await db.flush()
    await db.refresh(row)

    audit(
        action="data_table.row_create",
        actor=current_user,
        target_type="data_table",
        target_id=table_id,
        target_name=table.name,
        row_id=row.id,
    )
    return DataTableRowResponse(
        id=row.id,
        table_id=row.table_id,
        data=row.data,
        created_by=row.created_by,
        updated_by=row.updated_by,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


@router.put("/{table_id}/rows/{row_id}", response_model=DataTableRowResponse)
async def update_row(
    table_id: uuid.UUID,
    row_id: uuid.UUID,
    row_data: DataTableRowUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DataTableRowResponse:
    table = await _get_data_table_with_access(table_id, current_user.id, db, require_write=True)
    result = await db.execute(
        select(DataTableRow).where(DataTableRow.id == row_id, DataTableRow.table_id == table_id)
    )
    row = result.scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Row not found")

    changes = _changed_values(row.data, row_data.data)
    changes, coerce_errors = _coerce_row_data(changes, table.columns or [])
    errors = coerce_errors + _validate_row_changes(changes, table.columns or [])
    if errors:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="; ".join(errors))

    unique_errors = await _check_unique_constraints(
        table_id, changes, table.columns or [], db, exclude_row_id=row_id
    )
    if unique_errors:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="; ".join(unique_errors))

    row.data = {**(row.data or {}), **changes}
    row.updated_by = current_user.id
    await db.flush()
    await db.refresh(row)

    audit(
        action="data_table.row_update",
        actor=current_user,
        target_type="data_table",
        target_id=table_id,
        target_name=table.name,
        row_id=row.id,
        fields=",".join(sorted(row_data.data)) or None,
    )
    return DataTableRowResponse(
        id=row.id,
        table_id=row.table_id,
        data=row.data,
        created_by=row.created_by,
        updated_by=row.updated_by,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


@router.delete("/{table_id}/rows/{row_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_row(
    table_id: uuid.UUID,
    row_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    table = await _get_data_table_with_access(table_id, current_user.id, db, require_write=True)
    result = await db.execute(
        select(DataTableRow).where(DataTableRow.id == row_id, DataTableRow.table_id == table_id)
    )
    row = result.scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Row not found")
    audit(
        action="data_table.row_delete",
        actor=current_user,
        target_type="data_table",
        target_id=table_id,
        target_name=table.name,
        row_id=row_id,
    )
    await db.delete(row)


@router.delete("/{table_id}/rows", status_code=status.HTTP_204_NO_CONTENT)
async def clear_rows(
    table_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Delete all rows from a data table."""
    table = await _get_data_table_with_access(table_id, current_user.id, db, require_write=True)
    audit(
        action="data_table.rows_clear",
        actor=current_user,
        target_type="data_table",
        target_id=table_id,
        target_name=table.name,
    )
    await db.execute(sa_delete(DataTableRow).where(DataTableRow.table_id == table_id))


@router.post("/{table_id}/rows/bulk", response_model=DataTableImportResponse)
async def bulk_create_rows(
    table_id: uuid.UUID,
    rows: list[DataTableRowCreate],
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DataTableImportResponse:
    table = await _get_data_table_with_access(table_id, current_user.id, db, require_write=True)
    columns = table.columns or []
    imported = 0
    errors: list[dict] = []

    for i, row_data in enumerate(rows):
        data = _apply_defaults(row_data.data, columns)
        data, coerce_errors = _coerce_row_data(data, columns)
        row_errors = coerce_errors + _validate_row_data(data, columns)
        if row_errors:
            errors.append({"row": i + 1, "errors": row_errors})
            continue
        unique_errors = await _check_unique_constraints(table_id, data, columns, db)
        if unique_errors:
            errors.append({"row": i + 1, "errors": unique_errors})
            continue
        row = DataTableRow(
            table_id=table_id,
            data=data,
            created_by=current_user.id,
            updated_by=current_user.id,
            **_row_timestamps(imported),
        )
        db.add(row)
        await db.flush()
        imported += 1

    audit(
        action="data_table.rows_bulk_create",
        actor=current_user,
        target_type="data_table",
        target_id=table_id,
        target_name=table.name,
        imported=imported,
        rejected=len(errors),
        total=len(rows),
    )
    return DataTableImportResponse(imported=imported, errors=errors, total=len(rows))


# ── CSV Import / Export ──────────────────────────────────────────────────────


@router.post("/{table_id}/import-csv", response_model=DataTableImportResponse)
async def import_csv(
    table_id: uuid.UUID,
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DataTableImportResponse:
    table = await _get_data_table_with_access(table_id, current_user.id, db, require_write=True)
    columns = table.columns or []
    col_names = {col["name"] for col in columns}

    content = await read_upload_file_limited(file)
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("latin-1")

    text = strip_leading_blank_lines(text)
    reader = csv.DictReader(io.StringIO(text, newline=""))
    # DictReader collapses duplicate keys when it builds a row. Resolve the
    # original headers first, preferring exact names over trimmed matches.
    mapped_headers: dict[str, tuple[str, int]] = {}
    for position, header in enumerate(reader.fieldnames or [], start=1):
        name = header if header in col_names else header.strip()
        if not name or name not in col_names:
            continue
        if name in mapped_headers:
            _, first = mapped_headers[name]
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"CSV headers {first} and {position} both map to column '{name}'.",
            )
        mapped_headers[name] = (header, position)

    imported = 0
    errors: list[dict] = []
    total = 0

    for i, csv_row in enumerate(reader):
        total += 1
        data = {name: csv_row[header] for name, (header, _) in mapped_headers.items()}
        data = _apply_defaults(data, columns)
        data, coerce_errors = _coerce_row_data(data, columns)
        row_errors = coerce_errors + _validate_row_data(data, columns)
        if row_errors:
            errors.append({"row": i + 1, "errors": row_errors})
            continue
        unique_errors = await _check_unique_constraints(table_id, data, columns, db)
        if unique_errors:
            errors.append({"row": i + 1, "errors": unique_errors})
            continue
        row = DataTableRow(
            table_id=table_id,
            data=data,
            created_by=current_user.id,
            updated_by=current_user.id,
            **_row_timestamps(imported),
        )
        db.add(row)
        await db.flush()
        imported += 1

    audit(
        action="data_table.import_csv",
        actor=current_user,
        target_type="data_table",
        target_id=table_id,
        target_name=table.name,
        file_name=file.filename,
        imported=imported,
        rejected=len(errors),
        total=total,
    )
    return DataTableImportResponse(imported=imported, errors=errors, total=total)


@router.get("/{table_id}/export-csv")
async def export_csv(
    table_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    table = await _get_data_table_with_access(table_id, current_user.id, db)
    columns = table.columns or []
    col_names = [col["name"] for col in sorted(columns, key=lambda c: c.get("order", 0))]
    json_cols = {col["name"] for col in columns if col.get("type") == "json"}

    result = await db.execute(
        select(DataTableRow)
        .where(DataTableRow.table_id == table_id)
        .order_by(DataTableRow.created_at.asc())
    )
    rows = result.scalars().all()

    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=col_names, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        data = dict(row.data or {})
        for name in json_cols:
            # Write JSON cells as JSON, the format import_csv reads back; str() gives Python repr.
            if data.get(name) is not None:
                data[name] = json.dumps(data[name], ensure_ascii=False)
        writer.writerow(data)

    output.seek(0)
    filename = f"{table.name}.csv".replace(" ", "_")
    audit(
        action="data_table.export_csv",
        actor=current_user,
        target_type="data_table",
        target_id=table_id,
        target_name=table.name,
        rows=len(rows),
    )
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": attachment_disposition(filename)},
    )


# ── Sharing ──────────────────────────────────────────────────────────────────


@router.get("/{table_id}/shares", response_model=list[DataTableShareResponse])
async def list_shares(
    table_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[DataTableShareResponse]:
    result = await db.execute(
        select(DataTable).where(DataTable.id == table_id, DataTable.owner_id == current_user.id)
    )
    if result.scalar_one_or_none() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Data table not found")

    shares_result = await db.execute(
        select(DataTableShare, User)
        .join(User, DataTableShare.user_id == User.id)
        .where(DataTableShare.table_id == table_id)
    )
    return [
        DataTableShareResponse(
            id=share.id,
            user_id=user.id,
            email=user.email,
            name=user.name,
            permission=share.permission,
            shared_at=share.created_at,
        )
        for share, user in shares_result.all()
    ]


@router.post("/{table_id}/shares", response_model=DataTableShareResponse)
async def create_share(
    table_id: uuid.UUID,
    share_data: DataTableShareRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DataTableShareResponse:
    result = await db.execute(
        select(DataTable).where(DataTable.id == table_id, DataTable.owner_id == current_user.id)
    )
    if result.scalar_one_or_none() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Data table not found")

    target_user = await find_user_by_email(db, share_data.email)
    if target_user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    if target_user.id == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot share with yourself"
        )

    existing_result = await db.execute(
        select(DataTableShare).where(
            DataTableShare.table_id == table_id, DataTableShare.user_id == target_user.id
        )
    )
    existing = existing_result.scalar_one_or_none()
    if existing:
        existing.permission = share_data.permission
        await db.flush()
        await db.refresh(existing)
        return DataTableShareResponse(
            id=existing.id,
            user_id=target_user.id,
            email=target_user.email,
            name=target_user.name,
            permission=existing.permission,
            shared_at=existing.created_at,
        )

    share = DataTableShare(
        table_id=table_id, user_id=target_user.id, permission=share_data.permission
    )
    db.add(share)
    await db.flush()
    await db.refresh(share)

    audit(
        action="data_table.share_add",
        actor=current_user,
        target_type="data_table",
        target_id=table_id,
        grantee_id=target_user.id,
        grantee_email=target_user.email,
        permission=share.permission,
    )
    return DataTableShareResponse(
        id=share.id,
        user_id=target_user.id,
        email=target_user.email,
        name=target_user.name,
        permission=share.permission,
        shared_at=share.created_at,
    )


@router.delete("/{table_id}/shares/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_share(
    table_id: uuid.UUID,
    user_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    result = await db.execute(
        select(DataTable).where(DataTable.id == table_id, DataTable.owner_id == current_user.id)
    )
    if result.scalar_one_or_none() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Data table not found")

    share_result = await db.execute(
        select(DataTableShare).where(
            DataTableShare.table_id == table_id, DataTableShare.user_id == user_id
        )
    )
    share = share_result.scalar_one_or_none()
    if share is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Share not found")
    audit(
        action="data_table.share_remove",
        actor=current_user,
        target_type="data_table",
        target_id=table_id,
        grantee_id=user_id,
    )
    await db.delete(share)
    await db.commit()


@router.get("/{table_id}/team-shares", response_model=list[DataTableTeamShareResponse])
async def list_team_shares(
    table_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[DataTableTeamShareResponse]:
    result = await db.execute(
        select(DataTable).where(DataTable.id == table_id, DataTable.owner_id == current_user.id)
    )
    if result.scalar_one_or_none() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Data table not found")

    shares_result = await db.execute(
        select(DataTableTeamShare, Team)
        .join(Team, Team.id == DataTableTeamShare.team_id)
        .where(DataTableTeamShare.table_id == table_id)
        .order_by(Team.name.asc())
    )
    return [
        DataTableTeamShareResponse(
            id=share.id,
            team_id=team.id,
            team_name=team.name,
            permission=share.permission,
            shared_at=share.created_at,
        )
        for share, team in shares_result.all()
    ]


@router.post("/{table_id}/team-shares", response_model=DataTableTeamShareResponse)
async def create_team_share(
    table_id: uuid.UUID,
    payload: DataTableTeamShareRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DataTableTeamShareResponse:
    result = await db.execute(
        select(DataTable).where(DataTable.id == table_id, DataTable.owner_id == current_user.id)
    )
    if result.scalar_one_or_none() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Data table not found")

    team_result = await db.execute(
        select(Team)
        .join(TeamMember, TeamMember.team_id == Team.id)
        .where(Team.id == payload.team_id, TeamMember.user_id == current_user.id)
    )
    team = team_result.scalar_one_or_none()
    if not team:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Team not found or you are not a member"
        )

    existing = await db.execute(
        select(DataTableTeamShare).where(
            DataTableTeamShare.table_id == table_id, DataTableTeamShare.team_id == payload.team_id
        )
    )
    share = existing.scalar_one_or_none()
    if share:
        share.permission = payload.permission
        await db.flush()
        await db.refresh(share)
        return DataTableTeamShareResponse(
            id=share.id,
            team_id=team.id,
            team_name=team.name,
            permission=share.permission,
            shared_at=share.created_at,
        )

    share = DataTableTeamShare(
        table_id=table_id, team_id=payload.team_id, permission=payload.permission
    )
    db.add(share)
    await db.flush()
    await db.refresh(share)
    await db.commit()
    audit(
        action="data_table.team_share_add",
        actor=current_user,
        target_type="data_table",
        target_id=table_id,
        team_id=team.id,
        team_name=team.name,
        permission=share.permission,
    )
    return DataTableTeamShareResponse(
        id=share.id,
        team_id=team.id,
        team_name=team.name,
        permission=share.permission,
        shared_at=share.created_at,
    )


@router.delete("/{table_id}/team-shares/{team_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_team_share(
    table_id: uuid.UUID,
    team_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    result = await db.execute(
        select(DataTable).where(DataTable.id == table_id, DataTable.owner_id == current_user.id)
    )
    if result.scalar_one_or_none() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Data table not found")

    share_result = await db.execute(
        select(DataTableTeamShare).where(
            DataTableTeamShare.table_id == table_id, DataTableTeamShare.team_id == team_id
        )
    )
    share = share_result.scalar_one_or_none()
    if share is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Team share not found")
    audit(
        action="data_table.team_share_remove",
        actor=current_user,
        target_type="data_table",
        target_id=table_id,
        team_id=team_id,
    )
    await db.delete(share)
    await db.commit()


@router.post("/generate-schema", response_model=DataTableSchemaSuggestionResponse)
async def generate_data_table_schema(
    request: DataTableSchemaGenerateRequest,
    http_request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DataTableSchemaSuggestionResponse | StreamingResponse:
    """Generate column suggestions for a data table from a description or JSON.

    With ``Accept: text/event-stream`` the answer is a heartbeat stream (``run_ai_operation``).
    """

    async def suggest(session: AsyncSession, user: User) -> DataTableSchemaSuggestionResponse:
        return await _suggest_data_table_schema(request, user, session)

    return await run_ai_operation(http_request, db, current_user, suggest)


async def _suggest_data_table_schema(
    request: DataTableSchemaGenerateRequest, current_user: User, db: AsyncSession
) -> DataTableSchemaSuggestionResponse:
    """The model's proposal for a new table, or for columns to add to one; nothing is saved."""
    # Imported lazily to avoid a circular import (ai_assistant -> workflow_executor
    # -> data_tables). Tests patch these at app.api.ai_assistant.<name>.
    from app.api.ai_assistant import get_credential_for_user

    credential = await get_credential_for_user(request.credential_id, current_user, db)
    if not credential:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="LLM credential not found",
        )
    if credential.type not in LLM_CREDENTIAL_TYPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Credential must be an LLM type (OpenAI, Google, or Custom)",
        )

    existing_cols = request.existing_columns or []
    existing_names = {col.name for col in existing_cols}

    config = decrypt_config(credential.encrypted_config)
    router = build_router_for_credential(
        credential_id=str(credential.id),
        credential_name=credential.name,
        credential_type=credential.type.value,
        config=config,
    )
    api_key = str(config.get("api_key") or "")
    base_url = llm_base_url(credential.type, config)
    trace_context = LLMTraceContext(
        user_id=current_user.id,
        credential_id=credential.id,
        source="data_table_ai",
        node_label="AI DataTable Extend" if existing_cols else "AI DataTable Create",
    )

    result = await execute_llm(
        credential_type=credential.type.value,
        api_key=api_key,
        base_url=base_url,
        model=request.model,
        system_instruction=_build_schema_system_prompt(bool(existing_cols)),
        user_message=_build_schema_user_prompt(request.prompt, existing_cols),
        temperature=None if is_reasoning_model(request.model) else 0.2,
        extra_body={"disable_reasoning": True},
        trace_context=trace_context,
        content_only=True,
        router=router,
    )
    content = str(result.get("text") or "")

    payload = _extract_schema_payload(content)
    if payload is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Could not parse a table schema from the model response",
        )

    columns = _normalize_generated_columns(payload.get("columns"), existing_names)
    if not columns:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="The model did not return any usable columns",
        )

    name = str(payload.get("name") or "").strip() or "New Table"
    description_raw = payload.get("description")
    description = str(description_raw).strip() if description_raw else None

    return DataTableSchemaSuggestionResponse(
        name=name,
        description=description,
        columns=columns,
    )
