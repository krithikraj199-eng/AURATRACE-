"""User data-access helpers for AURA TRACE supply-chain roles."""

from __future__ import annotations

from datetime import datetime

from werkzeug.security import check_password_hash, generate_password_hash

from app.db import execute_statement, fetch_all, fetch_one

VALID_ROLES = (
    "administrator",
    "farmer_collector",
    "transporter",
    "processor",
    "quality_inspector",
    "manufacturer",
)

PUBLIC_REGISTRATION_ROLES = (
    "farmer_collector",
    "transporter",
    "processor",
    "quality_inspector",
    "manufacturer",
)

VALID_APPROVAL_STATUSES = ("pending", "approved", "rejected")


def create_user(
    full_name: str,
    email: str,
    role: str,
    plain_password: str,
    phone: str | None = None,
    organization_name: str | None = None,
    license_number: str | None = None,
    wallet_address: str | None = None,
    approval_status: str = "pending",
    is_active: bool = True,
) -> int:
    """Create a stakeholder user with a scrypt-hashed password, validated role, and approval state."""
    if role not in VALID_ROLES:
        raise ValueError(f"Unsupported role '{role}'. Must be one of {VALID_ROLES}.")
    if approval_status not in VALID_APPROVAL_STATUSES:
        raise ValueError(f"Unsupported approval_status '{approval_status}'.")
    if not plain_password:
        raise ValueError("Password must not be empty.")

    password_hash = generate_password_hash(plain_password, method="scrypt")
    approved_at = datetime.utcnow() if approval_status == "approved" else None

    query = """
        INSERT INTO users (
            full_name, email, phone, role,
            organization_name, license_number, wallet_address,
            password_hash, is_active, approval_status, approved_at
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
    """
    return execute_statement(
        query,
        (
            full_name.strip(),
            email.strip().lower(),
            phone,
            role,
            organization_name.strip() if organization_name else None,
            license_number,
            wallet_address,
            password_hash,
            1 if is_active else 0,
            approval_status,
            approved_at,
        ),
    )


def get_user_by_id(user_id: int) -> dict | None:
    """Fetch trusted user metadata (excluding password_hash) by primary key."""
    query = """
        SELECT user_id, full_name, email, phone, role,
               organization_name, license_number, wallet_address,
               wallet_ownership_verified, wallet_governance_state,
               onchain_role_name, onchain_role_authorized,
               is_active, approval_status, approved_by, approved_at,
               session_version, created_at, updated_at
        FROM users
        WHERE user_id = %s
    """
    return fetch_one(query, (user_id,))


def get_user_by_email(email: str) -> dict | None:
    """Fetch user record by normalized email address."""
    query = """
        SELECT user_id, full_name, email, phone, role,
               organization_name, license_number, wallet_address,
               password_hash, is_active, approval_status, approved_by, approved_at,
               session_version, created_at, updated_at
        FROM users
        WHERE email = %s
    """
    return fetch_one(query, (email.strip().lower(),))


def list_users_by_role(role: str) -> list[dict]:
    """Return active, approved users matching a given supply-chain role."""
    if role not in VALID_ROLES:
        raise ValueError(f"Unsupported role '{role}'.")
    query = """
        SELECT user_id, full_name, email, role, organization_name, is_active, approval_status
        FROM users
        WHERE role = %s AND is_active = 1 AND approval_status = 'approved'
        ORDER BY full_name
    """
    return fetch_all(query, (role,))


def set_user_approval_status(
    user_id: int,
    approval_status: str,
    approved_by: int | None = None,
) -> None:
    """Update user approval status (`pending`, `approved`, `rejected`)."""
    if approval_status not in VALID_APPROVAL_STATUSES:
        raise ValueError(f"Unsupported approval_status '{approval_status}'.")
    approved_at = datetime.utcnow() if approval_status == "approved" else None
    query = """
        UPDATE users
        SET approval_status = %s, approved_by = %s, approved_at = %s
        WHERE user_id = %s
    """
    execute_statement(query, (approval_status, approved_by, approved_at, user_id))


def set_user_active_status(user_id: int, is_active: bool) -> None:
    """Enable or disable a user account (`is_active`) and bump session_version when disabled."""
    if is_active:
        execute_statement("UPDATE users SET is_active = 1 WHERE user_id = %s", (user_id,))
    else:
        execute_statement(
            "UPDATE users SET is_active = 0, session_version = session_version + 1 WHERE user_id = %s",
            (user_id,),
        )


def count_administrators() -> int:
    """Return the count of existing administrator accounts."""
    row = fetch_one(
        "SELECT COUNT(*) AS cnt FROM users WHERE role = 'administrator'"
    )
    return int(row["cnt"]) if row else 0


def verify_user_password(
    email: str, plain_password: str, require_approved: bool = False
) -> bool:
    """Verify a plain password against stored hash for active accounts."""
    user = get_user_by_email(email)
    if not user or not user.get("is_active"):
        return False
    if require_approved and user.get("approval_status") != "approved":
        return False
    return check_password_hash(user["password_hash"], plain_password)
