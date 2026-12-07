"""Administrator stakeholder management, state transitions, and audit log services."""

from __future__ import annotations

from datetime import datetime
import json
from typing import Any

from app.db import db_transaction, fetch_all, fetch_one
from app.models.users import VALID_APPROVAL_STATUSES, VALID_ROLES

SAFE_USER_SELECT_COLUMNS = """
    u.user_id,
    u.full_name,
    u.email,
    u.phone,
    u.role,
    u.organization_name,
    u.license_number,
    u.wallet_address,
    u.wallet_ownership_verified,
    u.wallet_governance_state,
    u.onchain_role_name,
    u.onchain_role_authorized,
    u.is_active,
    u.approval_status,
    u.approved_by,
    u.approved_at,
    u.created_at,
    u.updated_at,
    adm.full_name AS approved_by_name
"""

SORT_COLUMN_MAP = {
    "created_at": "u.created_at",
    "full_name": "u.full_name",
    "email": "u.email",
    "role": "u.role",
    "approval_status": "u.approval_status",
    "user_id": "u.user_id",
}

ACCOUNT_STATUS_LABELS = {
    "pending": "Pending Review",
    "approved_active": "Approved & Active",
    "rejected": "Rejected",
    "suspended": "Suspended",
    "invalid": "Invalid State",
}


class AdminActionError(Exception):
    """Domain exception carrying an HTTP status code for admin validation failures."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def compute_account_state(user: dict[str, Any]) -> str:
    """Resolve canonical account state key from separated approval_status and is_active."""
    approval = user.get("approval_status")
    active = bool(user.get("is_active"))
    if approval == "pending":
        return "pending"
    if approval == "rejected":
        return "rejected"
    if approval == "approved":
        return "approved_active" if active else "suspended"
    return "invalid"


def enrich_user_state(user: dict[str, Any]) -> dict[str, Any]:
    """Attach canonical UI state key, label, and wallet status without altering stored fields."""
    state = compute_account_state(user)
    row = dict(user)
    row["account_state"] = state
    row["account_state_label"] = ACCOUNT_STATUS_LABELS.get(state, "Unknown")
    row["wallet_linked"] = bool(row.get("wallet_address"))
    return row


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _valid_iso_date(value: str) -> str:
    clean = (value or "").strip()
    if not clean:
        return ""
    try:
        datetime.strptime(clean, "%Y-%m-%d")
        return clean
    except ValueError:
        return ""


def _normalize_reason(raw_reason: str | None, *, required: bool, min_len: int = 5, max_len: int = 500) -> str | None:
    text = (raw_reason or "").strip()
    if required and not text:
        raise AdminActionError("A written reason is required for this administrative action.", 400)
    if text and len(text) < min_len:
        raise AdminActionError(f"Reason or remarks must be at least {min_len} characters.", 400)
    if len(text) > max_len:
        raise AdminActionError(f"Reason or remarks must not exceed {max_len} characters.", 400)
    return text or None


def _insert_audit_log_tx(
    cursor,
    *,
    actor_user_id: int,
    action: str,
    target_user_id: int,
    previous_state: str,
    new_state: str,
    reason: str | None,
    ip_address: str | None,
) -> int:
    """Append an administrative audit entry using the caller's open DB transaction."""
    details = {
        "target_user_id": target_user_id,
        "previous_state": previous_state,
        "new_state": new_state,
        "reason": reason,
    }
    cursor.execute(
        """
        INSERT INTO audit_logs (actor_user_id, action, entity_type, entity_id, details_json, ip_address)
        VALUES (%s, %s, 'user', %s, %s, %s)
        """,
        (actor_user_id, action, target_user_id, json.dumps(details), ip_address),
    )
    return int(cursor.lastrowid)


def _fetch_target_for_update(cursor, target_user_id: int) -> dict[str, Any]:
    cursor.execute(
        """
        SELECT user_id, full_name, email, role, is_active, approval_status, approved_by, approved_at
        FROM users
        WHERE user_id = %s
        FOR UPDATE
        """,
        (target_user_id,),
    )
    target = cursor.fetchone()
    if not target:
        raise AdminActionError("Stakeholder account not found.", 404)
    return target


def _verify_active_admin_tx(cursor, admin_user_id: int) -> None:
    cursor.execute(
        """
        SELECT user_id, role, is_active, approval_status
        FROM users
        WHERE user_id = %s
        """,
        (admin_user_id,),
    )
    admin = cursor.fetchone()
    if (
        not admin
        or admin.get("role") != "administrator"
        or not admin.get("is_active")
        or admin.get("approval_status") != "approved"
    ):
        raise AdminActionError("Active administrator privileges are required.", 403)


def _ensure_not_last_active_admin_tx(cursor, target_user_id: int) -> None:
    cursor.execute(
        """
        SELECT COUNT(*) AS cnt
        FROM users
        WHERE role = 'administrator'
          AND approval_status = 'approved'
          AND is_active = 1
          AND user_id <> %s
        """,
        (target_user_id,),
    )
    row = cursor.fetchone()
    if not row or int(row["cnt"]) < 1:
        raise AdminActionError(
            "Operation blocked: cannot modify or disable the last active administrator account.",
            409,
        )


def approve_stakeholder(
    target_user_id: int,
    admin_user_id: int,
    remarks: str | None = None,
    ip_address: str | None = None,
) -> dict[str, Any]:
    """Approve a pending (or rejected on formal review) stakeholder account atomically."""
    clean_remarks = _normalize_reason(remarks, required=False)

    with db_transaction(dictionary=True) as (_, cursor):
        _verify_active_admin_tx(cursor, admin_user_id)
        target = _fetch_target_for_update(cursor, target_user_id)

        if target["role"] == "administrator":
            raise AdminActionError(
                "Administrator accounts cannot be approved or altered through the stakeholder approval workflow.",
                403,
            )

        prev_state = compute_account_state(target)
        current_approval = target["approval_status"]
        current_active = bool(target["is_active"])

        if current_approval == "approved":
            if not current_active:
                raise AdminActionError(
                    "Account is suspended. Use Reactivate rather than Approve so suspended accounts are never re-enabled accidentally.",
                    409,
                )
            raise AdminActionError("Stakeholder account is already approved and active.", 409)

        if current_approval not in ("pending", "rejected"):
            raise AdminActionError("Invalid current approval status for approval transition.", 409)

        now = datetime.utcnow().replace(microsecond=0)
        cursor.execute(
            """
            UPDATE users
            SET approval_status = 'approved',
                approved_by = %s,
                approved_at = %s
            WHERE user_id = %s
              AND approval_status = %s
            """,
            (admin_user_id, now, target_user_id, current_approval),
        )
        if cursor.rowcount != 1:
            raise AdminActionError("Concurrent update detected while approving this account. Please refresh and retry.", 409)

        new_state = "approved_active" if current_active else "suspended"
        audit_id = _insert_audit_log_tx(
            cursor,
            actor_user_id=admin_user_id,
            action="USER_APPROVED",
            target_user_id=target_user_id,
            previous_state=prev_state,
            new_state=new_state,
            reason=clean_remarks,
            ip_address=ip_address,
        )

    return {
        "user_id": target_user_id,
        "full_name": target["full_name"],
        "previous_state": prev_state,
        "new_state": new_state,
        "audit_id": audit_id,
    }


def reject_stakeholder(
    target_user_id: int,
    admin_user_id: int,
    reason: str | None,
    ip_address: str | None = None,
) -> dict[str, Any]:
    """Reject a pending stakeholder registration with a mandatory documented reason."""
    clean_reason = _normalize_reason(reason, required=True)

    with db_transaction(dictionary=True) as (_, cursor):
        _verify_active_admin_tx(cursor, admin_user_id)
        target = _fetch_target_for_update(cursor, target_user_id)

        if target_user_id == admin_user_id:
            raise AdminActionError("Administrators cannot reject their own account.", 400)
        if target["role"] == "administrator":
            _ensure_not_last_active_admin_tx(cursor, target_user_id)
            raise AdminActionError(
                "Administrator accounts cannot be rejected through stakeholder moderation.",
                403,
            )

        prev_state = compute_account_state(target)
        if target["approval_status"] == "rejected":
            raise AdminActionError("Stakeholder account is already rejected.", 409)
        if target["approval_status"] == "approved":
            raise AdminActionError(
                "Already approved stakeholder accounts cannot be rejected; use Suspend instead to preserve governance history.",
                409,
            )

        now = datetime.utcnow().replace(microsecond=0)
        cursor.execute(
            """
            UPDATE users
            SET approval_status = 'rejected',
                approved_by = %s,
                approved_at = %s,
                session_version = session_version + 1
            WHERE user_id = %s
              AND approval_status = 'pending'
            """,
            (admin_user_id, now, target_user_id),
        )
        if cursor.rowcount != 1:
            raise AdminActionError("Concurrent update detected while rejecting this account. Please refresh and retry.", 409)

        audit_id = _insert_audit_log_tx(
            cursor,
            actor_user_id=admin_user_id,
            action="USER_REJECTED",
            target_user_id=target_user_id,
            previous_state=prev_state,
            new_state="rejected",
            reason=clean_reason,
            ip_address=ip_address,
        )

    return {
        "user_id": target_user_id,
        "full_name": target["full_name"],
        "previous_state": prev_state,
        "new_state": "rejected",
        "audit_id": audit_id,
    }


def suspend_stakeholder(
    target_user_id: int,
    admin_user_id: int,
    reason: str | None,
    ip_address: str | None = None,
) -> dict[str, Any]:
    """Suspend an active, approved stakeholder account without deleting any records."""
    clean_reason = _normalize_reason(reason, required=True)

    with db_transaction(dictionary=True) as (_, cursor):
        _verify_active_admin_tx(cursor, admin_user_id)
        target = _fetch_target_for_update(cursor, target_user_id)

        if target_user_id == admin_user_id:
            raise AdminActionError("Administrators cannot suspend their own account.", 400)
        if target["role"] == "administrator":
            _ensure_not_last_active_admin_tx(cursor, target_user_id)
            raise AdminActionError(
                "Modifying administrator accounts is blocked on stakeholder moderation endpoints.",
                403,
            )

        prev_state = compute_account_state(target)
        if target["approval_status"] != "approved":
            raise AdminActionError(
                "Only approved stakeholder accounts can be suspended; pending or rejected accounts remain blocked at login.",
                409,
            )
        if not target["is_active"]:
            raise AdminActionError("Stakeholder account is already suspended.", 409)

        cursor.execute(
            """
            UPDATE users
            SET is_active = 0,
                session_version = session_version + 1
            WHERE user_id = %s
              AND approval_status = 'approved'
              AND is_active = 1
            """,
            (target_user_id,),
        )
        if cursor.rowcount != 1:
            raise AdminActionError("Concurrent update detected while suspending this account. Please refresh and retry.", 409)

        from app.services.wallet_service import mark_revocation_pending_on_suspend_tx

        mark_revocation_pending_on_suspend_tx(
            cursor,
            target_user_id=target_user_id,
            admin_user_id=admin_user_id,
        )

        audit_id = _insert_audit_log_tx(
            cursor,
            actor_user_id=admin_user_id,
            action="USER_SUSPENDED",
            target_user_id=target_user_id,
            previous_state=prev_state,
            new_state="suspended",
            reason=clean_reason,
            ip_address=ip_address,
        )

    return {
        "user_id": target_user_id,
        "full_name": target["full_name"],
        "previous_state": prev_state,
        "new_state": "suspended",
        "audit_id": audit_id,
    }


def reactivate_stakeholder(
    target_user_id: int,
    admin_user_id: int,
    remarks: str | None = None,
    ip_address: str | None = None,
) -> dict[str, Any]:
    """Reactivate a suspended account ONLY when its approval_status remains 'approved'."""
    clean_remarks = _normalize_reason(remarks, required=False)

    with db_transaction(dictionary=True) as (_, cursor):
        _verify_active_admin_tx(cursor, admin_user_id)
        target = _fetch_target_for_update(cursor, target_user_id)

        if target["role"] == "administrator":
            raise AdminActionError(
                "Administrator accounts cannot be modified through stakeholder reactivation.",
                403,
            )

        prev_state = compute_account_state(target)
        if target["approval_status"] != "approved":
            raise AdminActionError(
                "Cannot reactivate an account unless its approval status is approved.",
                409,
            )
        if target["is_active"]:
            raise AdminActionError("Stakeholder account is already active.", 409)

        cursor.execute(
            """
            UPDATE users
            SET is_active = 1
            WHERE user_id = %s
              AND approval_status = 'approved'
              AND is_active = 0
            """,
            (target_user_id,),
        )
        if cursor.rowcount != 1:
            raise AdminActionError("Concurrent update detected while reactivating this account. Please refresh and retry.", 409)

        audit_id = _insert_audit_log_tx(
            cursor,
            actor_user_id=admin_user_id,
            action="USER_REACTIVATED",
            target_user_id=target_user_id,
            previous_state=prev_state,
            new_state="approved_active",
            reason=clean_remarks,
            ip_address=ip_address,
        )

    return {
        "user_id": target_user_id,
        "full_name": target["full_name"],
        "previous_state": prev_state,
        "new_state": "approved_active",
        "audit_id": audit_id,
    }


def list_admin_users(
    *,
    search: str = "",
    role: str = "",
    approval_status: str = "",
    active_status: str = "",
    sort_by: str = "created_at",
    sort_dir: str = "desc",
    page: int = 1,
    per_page: int = 10,
) -> dict[str, Any]:
    """Return filtered, sorted, paginated stakeholder/user rows using safe allowlisted columns."""
    clauses: list[str] = []
    params: list[Any] = []

    clean_search = (search or "").strip()
    if clean_search:
        escaped = f"%{_escape_like(clean_search)}%"
        clauses.append("(u.full_name LIKE %s OR u.email LIKE %s OR COALESCE(u.organization_name, '') LIKE %s)")
        params.extend([escaped, escaped, escaped])

    if role in VALID_ROLES:
        clauses.append("u.role = %s")
        params.append(role)

    if approval_status in VALID_APPROVAL_STATUSES:
        clauses.append("u.approval_status = %s")
        params.append(approval_status)

    if active_status == "active":
        clauses.append("u.is_active = 1")
    elif active_status == "suspended":
        clauses.append("u.is_active = 0")

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

    safe_sort_col = SORT_COLUMN_MAP.get(sort_by, "u.created_at")
    safe_sort_dir = "ASC" if (sort_dir or "").lower() == "asc" else "DESC"

    per_page = max(1, min(int(per_page), 50))
    page = max(1, int(page))

    count_row = fetch_one(f"SELECT COUNT(*) AS cnt FROM users u {where_sql}", tuple(params)) or {}
    total_items = int(count_row.get("cnt") or 0)
    total_pages = max(1, (total_items + per_page - 1) // per_page)
    if page > total_pages:
        page = total_pages
    offset = (page - 1) * per_page

    rows = fetch_all(
        f"""
        SELECT {SAFE_USER_SELECT_COLUMNS}
        FROM users u
        LEFT JOIN users adm ON adm.user_id = u.approved_by
        {where_sql}
        ORDER BY {safe_sort_col} {safe_sort_dir}, u.user_id DESC
        LIMIT %s OFFSET %s
        """,
        tuple(params) + (per_page, offset),
    )

    counts_row = fetch_one(
        """
        SELECT
            COUNT(*) AS total_users,
            COALESCE(SUM(CASE WHEN approval_status = 'pending' THEN 1 ELSE 0 END), 0) AS pending_count,
            COALESCE(SUM(CASE WHEN approval_status = 'approved' AND is_active = 1 THEN 1 ELSE 0 END), 0) AS active_count,
            COALESCE(SUM(CASE WHEN approval_status = 'rejected' THEN 1 ELSE 0 END), 0) AS rejected_count,
            COALESCE(SUM(CASE WHEN approval_status = 'approved' AND is_active = 0 THEN 1 ELSE 0 END), 0) AS suspended_count
        FROM users
        """
    ) or {}

    return {
        "users": [enrich_user_state(r) for r in rows],
        "total_items": total_items,
        "page": page,
        "per_page": per_page,
        "total_pages": total_pages,
        "counts": {
            "total_users": int(counts_row.get("total_users") or 0),
            "pending_count": int(counts_row.get("pending_count") or 0),
            "active_count": int(counts_row.get("active_count") or 0),
            "rejected_count": int(counts_row.get("rejected_count") or 0),
            "suspended_count": int(counts_row.get("suspended_count") or 0),
        },
    }


def list_pending_approvals(*, page: int = 1, per_page: int = 12) -> dict[str, Any]:
    """Return newly registered stakeholders awaiting administrator review."""
    per_page = max(1, min(int(per_page), 50))
    page = max(1, int(page))

    count_row = fetch_one("SELECT COUNT(*) AS cnt FROM users WHERE approval_status = 'pending'") or {}
    total_items = int(count_row.get("cnt") or 0)
    total_pages = max(1, (total_items + per_page - 1) // per_page)
    if page > total_pages:
        page = total_pages
    offset = (page - 1) * per_page

    rows = fetch_all(
        f"""
        SELECT {SAFE_USER_SELECT_COLUMNS}
        FROM users u
        LEFT JOIN users adm ON adm.user_id = u.approved_by
        WHERE u.approval_status = 'pending'
        ORDER BY u.created_at ASC, u.user_id ASC
        LIMIT %s OFFSET %s
        """,
        (per_page, offset),
    )

    return {
        "users": [enrich_user_state(r) for r in rows],
        "total_items": total_items,
        "page": page,
        "per_page": per_page,
        "total_pages": total_pages,
    }


def _parse_details(raw_details: Any) -> dict[str, Any]:
    if raw_details is None:
        return {}
    if isinstance(raw_details, dict):
        return raw_details
    if isinstance(raw_details, str):
        try:
            parsed = json.loads(raw_details)
            return parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


def get_stakeholder_detail(user_id: int) -> dict[str, Any] | None:
    """Return safe account metadata and administrative audit history for one user."""
    user = fetch_one(
        f"""
        SELECT {SAFE_USER_SELECT_COLUMNS}
        FROM users u
        LEFT JOIN users adm ON adm.user_id = u.approved_by
        WHERE u.user_id = %s
        """,
        (user_id,),
    )
    if not user:
        return None

    raw_history = fetch_all(
        """
        SELECT
            al.audit_id,
            al.action,
            al.entity_type,
            al.entity_id,
            al.details_json,
            al.ip_address,
            al.created_at,
            actor.full_name AS actor_name,
            actor.email AS actor_email,
            actor.role AS actor_role
        FROM audit_logs al
        LEFT JOIN users actor ON actor.user_id = al.actor_user_id
        WHERE al.entity_type = 'user' AND al.entity_id = %s
        ORDER BY al.created_at DESC, al.audit_id DESC
        LIMIT 25
        """,
        (user_id,),
    )

    history = []
    latest_reason = None
    for item in raw_history:
        details = _parse_details(item.get("details_json"))
        entry = dict(item)
        entry["details"] = details
        history.append(entry)
        if latest_reason is None and details.get("reason"):
            latest_reason = details["reason"]

    enriched = enrich_user_state(user)
    enriched["latest_reason"] = latest_reason
    enriched["history"] = history
    return enriched


def list_admin_audit_logs(
    *,
    action: str = "",
    actor_user_id: int | None = None,
    date_from: str = "",
    date_to: str = "",
    page: int = 1,
    per_page: int = 15,
) -> dict[str, Any]:
    """Return filtered, paginated audit log entries for administrator oversight."""
    clauses: list[str] = []
    params: list[Any] = []

    clean_action = (action or "").strip()
    if clean_action:
        clauses.append("al.action = %s")
        params.append(clean_action)

    if actor_user_id is not None and actor_user_id > 0:
        clauses.append("al.actor_user_id = %s")
        params.append(actor_user_id)

    clean_from = _valid_iso_date(date_from)
    if clean_from:
        clauses.append("al.created_at >= %s")
        params.append(f"{clean_from} 00:00:00")

    clean_to = _valid_iso_date(date_to)
    if clean_to:
        clauses.append("al.created_at <= %s")
        params.append(f"{clean_to} 23:59:59")

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

    per_page = max(1, min(int(per_page), 50))
    page = max(1, int(page))

    count_row = fetch_one(f"SELECT COUNT(*) AS cnt FROM audit_logs al {where_sql}", tuple(params)) or {}
    total_items = int(count_row.get("cnt") or 0)
    total_pages = max(1, (total_items + per_page - 1) // per_page)
    if page > total_pages:
        page = total_pages
    offset = (page - 1) * per_page

    rows = fetch_all(
        f"""
        SELECT
            al.audit_id,
            al.actor_user_id,
            al.action,
            al.entity_type,
            al.entity_id,
            al.details_json,
            al.ip_address,
            al.created_at,
            actor.full_name AS actor_name,
            actor.role AS actor_role,
            CASE WHEN al.entity_type = 'user' THEN tgt.full_name ELSE NULL END AS target_user_name
        FROM audit_logs al
        LEFT JOIN users actor ON actor.user_id = al.actor_user_id
        LEFT JOIN users tgt ON al.entity_type = 'user' AND tgt.user_id = al.entity_id
        {where_sql}
        ORDER BY al.created_at DESC, al.audit_id DESC
        LIMIT %s OFFSET %s
        """,
        tuple(params) + (per_page, offset),
    )

    parsed_logs = []
    for row in rows:
        item = dict(row)
        item["details"] = _parse_details(row.get("details_json"))
        parsed_logs.append(item)

    action_options = [
        r["action"]
        for r in fetch_all("SELECT DISTINCT action FROM audit_logs ORDER BY action ASC")
        if r.get("action")
    ]
    actor_options = fetch_all(
        """
        SELECT DISTINCT u.user_id, u.full_name, u.role
        FROM audit_logs al
        JOIN users u ON u.user_id = al.actor_user_id
        ORDER BY u.full_name ASC
        """
    )

    return {
        "logs": parsed_logs,
        "total_items": total_items,
        "page": page,
        "per_page": per_page,
        "total_pages": total_pages,
        "action_options": action_options,
        "actor_options": actor_options,
    }
