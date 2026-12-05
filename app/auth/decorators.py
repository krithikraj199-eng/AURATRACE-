"""Reusable authentication and role-based access control (RBAC) decorators."""

from __future__ import annotations

from functools import wraps

from flask import abort, flash, g, redirect, request, url_for


def login_required(view):
    """Require an active, approved authenticated session loaded from MySQL."""

    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if g.get("current_user") is None:
            flash("Please sign in to access that page.", "warning")
            next_target = request.path
            return redirect(url_for("auth.login", next=next_target))
        return view(*args, **kwargs)

    return wrapped_view


def role_required(*allowed_roles: str):
    """Require an authenticated user whose trusted DB role is in allowed_roles."""

    def decorator(view):
        @wraps(view)
        def wrapped_view(*args, **kwargs):
            user = g.get("current_user")
            if user is None:
                flash("Please sign in to access that page.", "warning")
                return redirect(url_for("auth.login", next=request.path))
            if user.get("role") not in allowed_roles:
                abort(403)
            return view(*args, **kwargs)

        return wrapped_view

    return decorator


def admin_required(view):
    """Require an authenticated administrator account."""
    return role_required("administrator")(view)
