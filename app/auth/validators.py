"""Input validation and safe redirect helpers for authentication."""

from __future__ import annotations

import re
from urllib.parse import urljoin, urlsplit

EMAIL_PATTERN = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")


def normalize_email(raw_email: str | None) -> str:
    """Normalize an email input string safely."""
    return (raw_email or "").strip().lower()


def is_valid_email(email: str) -> bool:
    """Validate normalized email format and reasonable length."""
    if not email or len(email) > 160:
        return False
    return bool(EMAIL_PATTERN.match(email))


def validate_password_strength(password: str) -> tuple[bool, str | None]:
    """Validate password length and character diversity without storing plaintext."""
    if not password:
        return False, "Password is required."
    if len(password) < 8:
        return False, "Password must be at least 8 characters long."
    if len(password) > 128:
        return False, "Password must not exceed 128 characters."
    if not any(ch.islower() for ch in password):
        return False, "Password must include at least one lowercase letter."
    if not any(ch.isupper() for ch in password):
        return False, "Password must include at least one uppercase letter."
    if not any(ch.isdigit() for ch in password):
        return False, "Password must include at least one digit."
    if not any(not ch.isalnum() for ch in password):
        return False, "Password must include at least one special character."
    return True, None


def is_safe_redirect_url(target: str | None, host_url: str) -> bool:
    """Allow only local relative redirects matching the current host."""
    if not target:
        return False
    cleaned = target.strip()
    if "\\" in cleaned or cleaned.startswith("//"):
        return False

    ref_url = urlsplit(host_url)
    test_url = urlsplit(urljoin(host_url, cleaned))
    return (
        test_url.scheme in ("http", "https")
        and ref_url.netloc == test_url.netloc
        and cleaned.startswith("/")
    )
