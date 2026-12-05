"""User data-access helpers for AURA TRACE supply-chain roles."""

from __future__ import annotations

from werkzeug.security import check_password_hash, generate_password_hash

from app.db import DatabaseError, execute_statement, fetch_all, fetch_one

VALID_ROLES = (
    "administrator",
    "farmer_collector",
    "transporter",
    "processor",
    "quality_inspector",
    "manufacturer",
)


def create_user(
    full_name: str,
    email: str,
    role: str,
    plain_password: str,
    phone: str | None = None,
    organization_name: str | None = None,
    license_number: str | None = None,
    wallet_address: str | None = None,
) -> int:
    """Create a stakeholder user with a hashed password and validated role."""
    if role not in VALID_ROLES:
        raise ValueError(f"Unsupported role '{role}'. Must be one of {VALID_ROLES}.")
    if not plain_password:
        raise ValueError("Password must not be empty.")

    password_hash = generate_password_hash(plain_password)
    query = """
        INSERT INTO users (
            full_name, email, phone, role,
            organization_name, license_number, wallet_address, password_hash
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
    """
    return execute_statement(
        query,
        (
            full_name.strip(),
            email.strip().lower(),
            phone,
            role,
            organization_name,
            license_number,
            wallet_address,
            password_hash,
        ),
    )


def get_user_by_id(user_id: int) -> dict | None:
    """Fetch user metadata (excluding password_hash) by primary key."""
    query = """
        SELECT user_id, full_name, email, phone, role,
               organization_name, license_number, wallet_address,
               is_active, created_at, updated_at
        FROM users
        WHERE user_id = %s
    """
    return fetch_one(query, (user_id,))


def get_user_by_email(email: str) -> dict | None:
    """Fetch user record by email address."""
    query = """
        SELECT user_id, full_name, email, phone, role,
               organization_name, license_number, wallet_address,
               password_hash, is_active, created_at, updated_at
        FROM users
        WHERE email = %s
    """
    return fetch_one(query, (email.strip().lower(),))


def list_users_by_role(role: str) -> list[dict]:
    """Return active users matching a given supply-chain role."""
    if role not in VALID_ROLES:
        raise ValueError(f"Unsupported role '{role}'.")
    query = """
        SELECT user_id, full_name, email, role, organization_name, is_active
        FROM users
        WHERE role = %s AND is_active = 1
        ORDER BY full_name
    """
    return fetch_all(query, (role,))


def verify_user_password(email: str, plain_password: str) -> bool:
    """Verify a plain password against the stored hash."""
    user = get_user_by_email(email)
    if not user or not user.get("is_active"):
        return False
    return check_password_hash(user["password_hash"], plain_password)
