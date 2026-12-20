"""Day 6 automated tests for registration, scrypt hashing, login, CSRF, RBAC, and rate limiting."""

from __future__ import annotations

import re
import unittest
import uuid
from unittest.mock import patch

from flask import session

from tests.test_isolation import cleanup_isolated_test_app, create_isolated_test_app
from app.auth.rate_limit import login_rate_limiter
from app.db import db_transaction
from app.models import (
    PUBLIC_REGISTRATION_ROLES,
    count_administrators,
    create_user,
    get_user_by_email,
    set_user_active_status,
    set_user_approval_status,
)

TEST_PREFIX = "test_day6_"
CSRF_RE = re.compile(rb'name="csrf_token"\s+value="([^"]+)"')


def _extract_csrf(html_bytes: bytes) -> str:
    match = CSRF_RE.search(html_bytes)
    if not match:
        raise AssertionError("Missing CSRF token input in HTML form.")
    return match.group(1).decode("utf-8")


class Day6AuthTests(unittest.TestCase):
    """Comprehensive security & functional tests for Day 6 authentication."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.app = create_isolated_test_app()
        cls.run_tag = uuid.uuid4().hex[:8].lower()
        cls._cleanup_test_users()

    @classmethod
    def tearDownClass(cls) -> None:
        cls._cleanup_test_users()
        login_rate_limiter.clear_all()
        cleanup_isolated_test_app(cls.app)

    def setUp(self) -> None:
        self.client = self.app.test_client()
        login_rate_limiter.clear_all()

    @classmethod
    def _cleanup_test_users(cls) -> None:
        with cls.app.app_context():
            with db_transaction(dictionary=False) as (_, cur):
                cur.execute(
                    "DELETE FROM audit_logs WHERE entity_type = 'user' "
                    "AND actor_user_id IN (SELECT user_id FROM users WHERE email LIKE %s)",
                    (f"{TEST_PREFIX}%",),
                )
                cur.execute(
                    "DELETE FROM audit_logs WHERE entity_type = 'user' "
                    "AND entity_id IN (SELECT user_id FROM users WHERE email LIKE %s)",
                    (f"{TEST_PREFIX}%",),
                )
                cur.execute("DELETE FROM users WHERE email LIKE %s", (f"{TEST_PREFIX}%",))

    def _email(self, label: str) -> str:
        return f"{TEST_PREFIX}{label}_{self.run_tag}@example.test"

    def _register_post(self, data: dict, include_csrf: bool = True):
        get_resp = self.client.get("/register")
        token = _extract_csrf(get_resp.data)
        payload = dict(data)
        if include_csrf:
            payload["csrf_token"] = token
        return self.client.post("/register", data=payload, follow_redirects=False)

    def _login_post(self, email: str, password: str, next_url: str = "", include_csrf: bool = True):
        path = f"/login?next={next_url}" if next_url else "/login"
        get_resp = self.client.get(path)
        token = _extract_csrf(get_resp.data)
        payload = {"email": email, "password": password}
        if next_url:
            payload["next"] = next_url
        if include_csrf:
            payload["csrf_token"] = token
        return self.client.post("/login", data=payload, follow_redirects=False)

    def test_01_valid_stakeholder_registration_and_pending_status(self) -> None:
        email = self._email("valid_farmer")
        resp = self._register_post(
            {
                "full_name": "Aarav Farmer",
                "email": f"  {email.upper()}  ",
                "role": "farmer_collector",
                "organization_name": "Nilgiri Herb Co-op",
                "password": "StrongHerb!Pass2026",
                "confirm_password": "StrongHerb!Pass2026",
            }
        )
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login", resp.headers["Location"])

        with self.app.app_context():
            user = get_user_by_email(email)
        self.assertIsNotNone(user)
        self.assertEqual(user["email"], email)
        self.assertEqual(user["role"], "farmer_collector")
        self.assertEqual(user["approval_status"], "pending")
        self.assertEqual(user["is_active"], 1)

    def test_02_invalid_email_rejected(self) -> None:
        resp = self._register_post(
            {
                "full_name": "Bad Email",
                "email": "not-an-email",
                "role": "transporter",
                "password": "StrongHerb!Pass2026",
                "confirm_password": "StrongHerb!Pass2026",
            }
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn(b"valid email address", resp.data)

    def test_03_duplicate_email_prevented(self) -> None:
        email = self._email("dup")
        self._register_post(
            {
                "full_name": "First User",
                "email": email,
                "role": "processor",
                "password": "StrongHerb!Pass2026",
                "confirm_password": "StrongHerb!Pass2026",
            }
        )
        resp = self._register_post(
            {
                "full_name": "Second User",
                "email": email.upper(),
                "role": "processor",
                "password": "StrongHerb!Pass2026",
                "confirm_password": "StrongHerb!Pass2026",
            }
        )
        self.assertEqual(resp.status_code, 409)
        self.assertIn(b"already registered", resp.data)

    def test_04_weak_password_rejected(self) -> None:
        resp = self._register_post(
            {
                "full_name": "Weak Pass",
                "email": self._email("weak"),
                "role": "processor",
                "password": "short",
                "confirm_password": "short",
            }
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn(b"at least 8 characters", resp.data)

    def test_05_password_confirmation_mismatch_rejected(self) -> None:
        resp = self._register_post(
            {
                "full_name": "Mismatch Pass",
                "email": self._email("mismatch"),
                "role": "quality_inspector",
                "password": "StrongHerb!Pass2026",
                "confirm_password": "Different!Pass2026",
            }
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn(b"do not match", resp.data)

    def test_06_scrypt_password_hashing_and_long_password_support(self) -> None:
        long_pw = "PmGen!" + ("A1b2c3d4" * 8)  # 70 chars
        email = self._email("longpw")
        resp = self._register_post(
            {
                "full_name": "Long Password User",
                "email": email,
                "role": "manufacturer",
                "password": long_pw,
                "confirm_password": long_pw,
            }
        )
        self.assertEqual(resp.status_code, 302)
        with self.app.app_context():
            user = get_user_by_email(email)
        self.assertIsNotNone(user)
        self.assertTrue(user["password_hash"].startswith("scrypt:"))
        self.assertNotIn(long_pw, user["password_hash"])

    def test_07_public_administrator_registration_rejected(self) -> None:
        email = self._email("tamper_admin")
        resp = self._register_post(
            {
                "full_name": "Tamper Admin",
                "email": email,
                "role": "administrator",
                "password": "StrongHerb!Pass2026",
                "confirm_password": "StrongHerb!Pass2026",
            }
        )
        self.assertEqual(resp.status_code, 403)
        with self.app.app_context():
            self.assertIsNone(get_user_by_email(email))
        self.assertNotIn("administrator", PUBLIC_REGISTRATION_ROLES)

    def test_08_invalid_role_rejected(self) -> None:
        email = self._email("bad_role")
        resp = self._register_post(
            {
                "full_name": "Invalid Role",
                "email": email,
                "role": "super_hacker",
                "password": "StrongHerb!Pass2026",
                "confirm_password": "StrongHerb!Pass2026",
            }
        )
        self.assertEqual(resp.status_code, 400)
        with self.app.app_context():
            self.assertIsNone(get_user_by_email(email))

    def test_09_pending_and_rejected_account_login_rejected(self) -> None:
        email_p = self._email("pending_login")
        pw = "StrongHerb!Pass2026"
        with self.app.app_context():
            create_user("Pending User", email_p, "farmer_collector", pw, approval_status="pending")
        resp = self._login_post(email_p, pw)
        self.assertEqual(resp.status_code, 403)
        self.assertIn(b"pending administrator approval", resp.data)

        email_r = self._email("rejected_login")
        with self.app.app_context():
            create_user("Rejected User", email_r, "farmer_collector", pw, approval_status="rejected")
        resp_r = self._login_post(email_r, pw)
        self.assertEqual(resp_r.status_code, 403)

    def test_10_approved_account_login_success_and_role_redirect(self) -> None:
        email = self._email("approved_inspector")
        pw = "StrongHerb!Pass2026"
        with self.app.app_context():
            uid = create_user("QA Inspector", email, "quality_inspector", pw, approval_status="pending")
            set_user_approval_status(uid, "approved")

        resp = self._login_post(email, pw)
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/dashboard/quality-inspector", resp.headers["Location"])

        dash = self.client.get("/dashboard/quality-inspector")
        self.assertEqual(dash.status_code, 200)
        self.assertIn(b"Quality Inspector Dashboard", dash.data)
        self.assertIn(b"Logout", dash.data)

    def test_11_and_12_wrong_password_and_nonexistent_generic_failure(self) -> None:
        email = self._email("wrongpw")
        with self.app.app_context():
            create_user("Valid User", email, "transporter", "StrongHerb!Pass2026", approval_status="approved")

        resp_wrong = self._login_post(email, "WrongPassword!999")
        resp_missing = self._login_post(self._email("nobody"), "WrongPassword!999")

        self.assertEqual(resp_wrong.status_code, 401)
        self.assertEqual(resp_missing.status_code, 401)
        # Same generic failure message prevents email enumeration
        self.assertIn(b"Invalid email or password, or your account is not currently eligible to sign in.", resp_wrong.data)
        self.assertIn(b"Invalid email or password, or your account is not currently eligible to sign in.", resp_missing.data)

    def test_13_disabled_account_login_rejected(self) -> None:
        email = self._email("disabled")
        pw = "StrongHerb!Pass2026"
        with self.app.app_context():
            create_user("Disabled User", email, "processor", pw, approval_status="approved", is_active=False)
        resp = self._login_post(email, pw)
        self.assertEqual(resp.status_code, 403)

    def test_14_session_minimal_data_and_cookie_flags(self) -> None:
        email = self._email("sess_flags")
        pw = "StrongHerb!Pass2026"
        with self.app.app_context():
            uid = create_user("Session Check", email, "manufacturer", pw, approval_status="approved")

        resp = self._login_post(email, pw)
        self.assertEqual(resp.status_code, 302)
        cookie_hdr = resp.headers.get("Set-Cookie", "")
        self.assertIn("HttpOnly", cookie_hdr)
        self.assertIn("SameSite=Lax", cookie_hdr)

        with self.client.session_transaction() as sess:
            self.assertEqual(sess.get("user_id"), uid)
            self.assertNotIn("password", sess)
            self.assertNotIn("password_hash", sess)

    def test_15_secure_post_logout_clears_session(self) -> None:
        email = self._email("logout")
        pw = "StrongHerb!Pass2026"
        with self.app.app_context():
            create_user("Logout User", email, "farmer_collector", pw, approval_status="approved")
        self._login_post(email, pw)

        # GET /logout must not be allowed
        get_logout = self.client.get("/logout")
        self.assertEqual(get_logout.status_code, 405)

        dash_resp = self.client.get("/dashboard/farmer")
        token = _extract_csrf(dash_resp.data)
        post_logout = self.client.post("/logout", data={"csrf_token": token}, follow_redirects=False)
        self.assertEqual(post_logout.status_code, 302)

        after_dash = self.client.get("/dashboard/farmer", follow_redirects=False)
        self.assertEqual(after_dash.status_code, 302)
        self.assertIn("/login", after_dash.headers["Location"])

    def test_16_unauthenticated_protected_routes_redirect_to_login(self) -> None:
        for path in ("/dashboard", "/dashboard/farmer", "/dashboard/admin", "/dashboard/manufacturer"):
            resp = self.client.get(path, follow_redirects=False)
            self.assertEqual(resp.status_code, 302)
            self.assertIn("/login", resp.headers["Location"])

        # Public consumer verification remains accessible without login
        self.assertEqual(self.client.get("/verify").status_code, 200)

    def test_17_unauthorized_role_returns_403_and_prevents_role_tampering(self) -> None:
        email = self._email("rbac_farmer")
        pw = "StrongHerb!Pass2026"
        with self.app.app_context():
            create_user("RBAC Farmer", email, "farmer_collector", pw, approval_status="approved")
        self._login_post(email, pw)

        # Farmer cannot access manufacturer or admin dashboards
        self.assertEqual(self.client.get("/dashboard/manufacturer").status_code, 403)
        self.assertEqual(self.client.get("/dashboard/admin").status_code, 403)
        # Passing ?role=administrator cannot override DB role
        self.assertEqual(self.client.get("/dashboard/admin?role=administrator").status_code, 403)

    def test_18_missing_or_invalid_csrf_rejected(self) -> None:
        resp_reg = self.client.post("/register", data={"email": self._email("nocsrf")})
        self.assertEqual(resp_reg.status_code, 400)

        resp_login = self.client.post("/login", data={"email": "x@example.test", "password": "y", "csrf_token": "invalid"})
        self.assertEqual(resp_login.status_code, 400)

        resp_logout = self.client.post("/logout", data={})
        self.assertEqual(resp_logout.status_code, 400)

    def test_19_create_admin_cli_validation_and_duplicate_guard(self) -> None:
        runner = self.app.test_cli_runner()
        with self.app.app_context():
            existing_admins = count_administrators()

        if existing_admins == 0:
            # First test mismatched passwords rejected
            with patch("app.getpass.getpass", side_effect=["AdminPass!2026", "Mismatch!2026"]):
                res_bad = runner.invoke(
                    args=["create-admin"],
                    input=f"CLI Admin\n{self._email('cliadmin_bad')}\nAura Org\n",
                )
            self.assertNotEqual(res_bad.exit_code, 0)

            # Valid CLI admin creation
            admin_email = self._email("cliadmin")
            with patch("app.getpass.getpass", side_effect=["AdminPass!2026", "AdminPass!2026"]):
                res_ok = runner.invoke(
                    args=["create-admin"],
                    input=f"CLI Admin\n{admin_email}\nAura Org\n",
                )
            self.assertEqual(res_ok.exit_code, 0)
            self.assertNotIn("AdminPass!2026", res_ok.output)
            with self.app.app_context():
                admin_user = get_user_by_email(admin_email)
            self.assertIsNotNone(admin_user)
            self.assertEqual(admin_user["role"], "administrator")
            self.assertEqual(admin_user["approval_status"], "approved")

        # Duplicate admin creation must now be refused
        res_dup = runner.invoke(args=["create-admin"])
        self.assertNotEqual(res_dup.exit_code, 0)
        self.assertIn("already exists", res_dup.output)

    def test_20_login_rate_limiting_blocks_excess_failures(self) -> None:
        email = self._email("ratelimit")
        max_attempts = self.app.config["LOGIN_MAX_ATTEMPTS"]
        for _ in range(max_attempts):
            r = self._login_post(email, "Wrong!123")
            self.assertEqual(r.status_code, 401)

        blocked = self._login_post(email, "Wrong!123")
        self.assertEqual(blocked.status_code, 429)
        self.assertIn(b"Too many failed login attempts", blocked.data)

    def test_21_unsafe_external_redirect_rejected(self) -> None:
        email = self._email("safe_redir")
        pw = "StrongHerb!Pass2026"
        with self.app.app_context():
            create_user("Redirect User", email, "transporter", pw, approval_status="approved")

        for evil_next in ("https://evil.example/phish", "//evil.example/phish", r"/\evil.example"):
            self.client = self.app.test_client()  # fresh client state
            resp = self._login_post(email, pw, next_url=evil_next)
            self.assertEqual(resp.status_code, 302)
            self.assertNotIn("evil.example", resp.headers["Location"])
            self.assertIn("/dashboard/transporter", resp.headers["Location"])

    def test_22_existing_session_revoked_when_account_disabled(self) -> None:
        email = self._email("revoke_mid_session")
        pw = "StrongHerb!Pass2026"
        with self.app.app_context():
            uid = create_user("MidSession User", email, "processor", pw, approval_status="approved")

        self._login_post(email, pw)
        self.assertEqual(self.client.get("/dashboard/processor").status_code, 200)

        # Admin disables account while session cookie is still held by client
        with self.app.app_context():
            set_user_active_status(uid, False)

        revoked_resp = self.client.get("/dashboard/processor", follow_redirects=False)
        self.assertEqual(revoked_resp.status_code, 302)
        self.assertIn("/login", revoked_resp.headers["Location"])
        with self.client.session_transaction() as sess:
            self.assertIsNone(sess.get("user_id"))

    def test_23_health_redacts_infrastructure_outside_dev(self) -> None:
        prod_app = create_isolated_test_app(production_like=True)
        try:
            prod_client = prod_app.test_client()
            resp = prod_client.get("/health")
            data = resp.get_json()
            self.assertIn("status", data)
            self.assertNotIn("mysql", data)
            self.assertNotIn("blockchain", data)
        finally:
            cleanup_isolated_test_app(prod_app)


if __name__ == "__main__":
    unittest.main(verbosity=2)
