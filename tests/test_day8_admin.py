"""Day 8 automated security, state-machine, transaction, and UI tests for Admin Management."""

from __future__ import annotations

import re
import unittest
from unittest.mock import patch

from tests.test_isolation import cleanup_isolated_test_app, create_isolated_test_app
from app.auth.rate_limit import login_rate_limiter
from app.db import db_transaction, execute_statement, fetch_all, fetch_one
from app.models import (
    create_herb,
    create_herb_batch,
    create_user,
    get_batch_by_code,
    get_user_by_id,
)
from app.services.admin_service import (
    AdminActionError,
    _ensure_not_last_active_admin_tx,
    approve_stakeholder,
)

TEST_PREFIX = "test_day8_"
TEST_PASSWORD = "AdminGov!Strong2026"
CSRF_RE = re.compile(rb'name="csrf_token"[^>]*value="([^"]+)"')


def _extract_csrf(html: bytes) -> str:
    match = CSRF_RE.search(html)
    if not match:
        raise AssertionError("Missing CSRF token input in HTML response.")
    return match.group(1).decode("utf-8")


def _cleanup_test_day8_data() -> None:
    """Remove all test_day8_* rows cleanly in foreign-key order without touching other records."""
    execute_statement(
        "DELETE FROM audit_logs WHERE actor_user_id IN (SELECT user_id FROM users WHERE email LIKE %s) "
        "OR (entity_type = 'user' AND entity_id IN (SELECT user_id FROM users WHERE email LIKE %s))",
        (f"{TEST_PREFIX}%", f"{TEST_PREFIX}%"),
    )
    execute_statement("DELETE FROM herb_batches WHERE batch_code LIKE %s", ("D8-%",))
    execute_statement("DELETE FROM herbs WHERE herb_name LIKE %s", (f"{TEST_PREFIX}%",))
    execute_statement("DELETE FROM users WHERE email LIKE %s", (f"{TEST_PREFIX}%",))


class Day8AdminTests(unittest.TestCase):
    """Comprehensive tests covering all 30 Day 8 admin governance scenarios."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.app = create_isolated_test_app()
        cls.app.config["WTF_CSRF_ENABLED"] = True
        login_rate_limiter.clear_all()
        with cls.app.app_context():
            _cleanup_test_day8_data()

            cls.admin_id = create_user(
                full_name="Test Day8 Admin",
                email=f"{TEST_PREFIX}admin@example.test",
                role="administrator",
                plain_password=TEST_PASSWORD,
                organization_name="Aura Trace Governance",
                approval_status="approved",
                is_active=True,
            )
            cls.other_admin_id = create_user(
                full_name="Test Day8 Second Admin",
                email=f"{TEST_PREFIX}admin2@example.test",
                role="administrator",
                plain_password=TEST_PASSWORD,
                organization_name="Aura Trace Governance",
                approval_status="approved",
                is_active=True,
            )
            cls.farmer_approved_id = create_user(
                full_name="Test Day8 Approved Farmer",
                email=f"{TEST_PREFIX}farmer_ok@example.test",
                role="farmer_collector",
                plain_password=TEST_PASSWORD,
                organization_name="Idukki Herbal Co-op",
                approval_status="approved",
                is_active=True,
            )
            cls.herb_id = create_herb(f"{TEST_PREFIX}Ashwagandha", "Withania somnifera D8", "Root")
            cls.preserved_batch_id = create_herb_batch(
                "D8-PRESERVE-01",
                cls.herb_id,
                cls.farmer_approved_id,
                "25.000",
                batch_status="collected",
            )

            # Extra users for search, filter, and pagination (>10 records)
            cls.paginated_ids = []
            for idx in range(1, 13):
                role = "transporter" if idx % 2 == 0 else "processor"
                uid = create_user(
                    full_name=f"Page Stakeholder {idx:02d}",
                    email=f"{TEST_PREFIX}page_{idx:02d}@example.test",
                    role=role,
                    plain_password=TEST_PASSWORD,
                    organization_name=f"Org {idx:02d}",
                    approval_status="approved" if idx <= 6 else "pending",
                    is_active=True,
                )
                cls.paginated_ids.append(uid)

    @classmethod
    def tearDownClass(cls) -> None:
        with cls.app.app_context():
            _cleanup_test_day8_data()
        login_rate_limiter.clear_all()
        cleanup_isolated_test_app(cls.app)

    def setUp(self) -> None:
        self.client = self.app.test_client()
        login_rate_limiter.clear_all()

    def _login(self, email: str, password: str = TEST_PASSWORD, client=None):
        c = client or self.app.test_client()
        page = c.get("/login")
        csrf = _extract_csrf(page.data)
        resp = c.post(
            "/login",
            data={"csrf_token": csrf, "email": email, "password": password},
            follow_redirects=False,
        )
        return c, resp

    def _get_csrf_for(self, client, path: str = "/admin/users") -> str:
        resp = client.get(path)
        self.assertEqual(resp.status_code, 200)
        return _extract_csrf(resp.data)

    def test_01_admin_management_routes_accessible(self) -> None:
        c, resp = self._login(f"{TEST_PREFIX}admin@example.test")
        self.assertEqual(resp.status_code, 302)
        for path in [
            "/admin/users",
            "/admin/approvals",
            "/admin/audit-logs",
            f"/admin/users/{self.farmer_approved_id}",
            "/dashboard/admin",
        ]:
            r = c.get(path)
            self.assertEqual(r.status_code, 200, f"Expected 200 on {path}")

    def test_02_anonymous_access_rejected(self) -> None:
        for path in [
            "/admin/users",
            "/admin/approvals",
            "/admin/audit-logs",
            f"/admin/users/{self.farmer_approved_id}",
        ]:
            r = self.client.get(path, follow_redirects=False)
            self.assertEqual(r.status_code, 302)
            self.assertIn("/login", r.headers["Location"])

        # Anonymous POST without CSRF -> 400; with valid CSRF token -> 302 redirect to /login
        login_csrf = _extract_csrf(self.client.get("/login").data)
        r_post = self.client.post(
            f"/admin/users/{self.farmer_approved_id}/suspend",
            data={"csrf_token": login_csrf, "reason": "Unauthorized anonymous attempt"},
            follow_redirects=False,
        )
        self.assertEqual(r_post.status_code, 302)
        self.assertIn("/login", r_post.headers["Location"])

    def test_03_non_admin_access_rejected_with_403(self) -> None:
        c, resp = self._login(f"{TEST_PREFIX}farmer_ok@example.test")
        self.assertEqual(resp.status_code, 302)
        for path in [
            "/admin/users",
            "/admin/approvals",
            "/admin/audit-logs",
            f"/admin/users/{self.farmer_approved_id}",
        ]:
            r = c.get(path)
            self.assertEqual(r.status_code, 403)

        csrf = _extract_csrf(c.get("/dashboard/farmer").data)
        for action in ("approve", "reject", "suspend", "reactivate"):
            r_post = c.post(
                f"/admin/users/{self.farmer_approved_id}/{action}",
                data={"csrf_token": csrf, "reason": "Non-admin tamper"},
            )
            self.assertEqual(r_post.status_code, 403)

    def test_04_to_08_queue_search_filters_and_pagination(self) -> None:
        c, _ = self._login(f"{TEST_PREFIX}admin@example.test")

        # 4. Pending queue shows pending accounts and excludes approved farmer
        q_resp = c.get("/admin/approvals")
        self.assertEqual(q_resp.status_code, 200)
        q_html = q_resp.data.decode("utf-8")
        self.assertIn("Page Stakeholder 07", q_html)
        self.assertNotIn("Test Day8 Approved Farmer", q_html)

        # 5. User search by email/name
        s_resp = c.get("/admin/users?search=farmer_ok")
        s_html = s_resp.data.decode("utf-8")
        self.assertIn("Test Day8 Approved Farmer", s_html)
        self.assertNotIn("Page Stakeholder 01", s_html)

        # 6. Role filter
        rf_resp = c.get("/admin/users?role=transporter&search=test_day8_page_")
        rf_html = rf_resp.data.decode("utf-8")
        self.assertIn("Page Stakeholder 02", rf_html)
        self.assertNotIn("Page Stakeholder 01", rf_html)

        # 7. Approval status filter
        sf_resp = c.get("/admin/users?approval_status=pending&search=test_day8_page_")
        sf_html = sf_resp.data.decode("utf-8")
        self.assertIn("Page Stakeholder 07", sf_html)
        self.assertNotIn("Page Stakeholder 01", sf_html)

        # 8. Pagination across >10 matching rows
        p1 = c.get("/admin/users?search=test_day8_page_&sort_by=user_id&sort_dir=asc&page=1").data.decode("utf-8")
        p2 = c.get("/admin/users?search=test_day8_page_&sort_by=user_id&sort_dir=asc&page=2").data.decode("utf-8")
        self.assertIn("Page Stakeholder 01", p1)
        self.assertIn("Page Stakeholder 11", p2)
        self.assertNotIn("Page Stakeholder 11", p1)

    def test_09_to_17_full_lifecycle_approval_suspension_reactivation_rejection(self) -> None:
        with self.app.app_context():
            target_email = f"{TEST_PREFIX}lifecycle_farmer@example.test"
            target_id = create_user(
                full_name="Lifecycle Farmer",
                email=target_email,
                role="farmer_collector",
                plain_password=TEST_PASSWORD,
                organization_name="Nilgiri Herbs",
                approval_status="pending",
                is_active=True,
            )
            rej_email = f"{TEST_PREFIX}reject_candidate@example.test"
            rej_id = create_user(
                full_name="Reject Candidate",
                email=rej_email,
                role="processor",
                plain_password=TEST_PASSWORD,
                approval_status="pending",
                is_active=True,
            )

        admin_c, _ = self._login(f"{TEST_PREFIX}admin@example.test")
        csrf = self._get_csrf_for(admin_c, f"/admin/users/{target_id}")

        # 9. Approve pending stakeholder
        app_resp = admin_c.post(
            f"/admin/users/{target_id}/approve",
            data={"csrf_token": csrf, "remarks": "Verified coop onboarding"},
            follow_redirects=False,
        )
        self.assertEqual(app_resp.status_code, 302)
        with self.app.app_context():
            u = get_user_by_id(target_id)
            self.assertEqual(u["approval_status"], "approved")
            self.assertEqual(u["approved_by"], self.admin_id)
            self.assertIsNotNone(u["approved_at"])
            self.assertTrue(u["is_active"])

        # 10. Approved stakeholder can log in and access farmer dashboard
        farmer_c, login_resp = self._login(target_email)
        self.assertEqual(login_resp.status_code, 302)
        self.assertIn("/dashboard/farmer", login_resp.headers["Location"])
        self.assertEqual(farmer_c.get("/dashboard/farmer").status_code, 200)

        # 13 & 15. Suspend active stakeholder and verify existing session access revocation
        csrf = self._get_csrf_for(admin_c, f"/admin/users/{target_id}")
        susp_short = admin_c.post(
            f"/admin/users/{target_id}/suspend",
            data={"csrf_token": csrf, "reason": "no"},
        )
        self.assertEqual(susp_short.status_code, 400)

        susp_resp = admin_c.post(
            f"/admin/users/{target_id}/suspend",
            data={"csrf_token": csrf, "reason": "Temporary compliance audit hold"},
            follow_redirects=False,
        )
        self.assertEqual(susp_resp.status_code, 302)

        # Existing active farmer session MUST lose access on next protected request
        revoked = farmer_c.get("/dashboard/farmer", follow_redirects=False)
        self.assertEqual(revoked.status_code, 302)
        self.assertIn("/login", revoked.headers["Location"])

        # 14. New login attempt by suspended user blocked (403)
        _, susp_login = self._login(target_email)
        self.assertEqual(susp_login.status_code, 403)

        # Verify supply-chain data preserved for another farmer even if suspended
        csrf = self._get_csrf_for(admin_c, f"/admin/users/{self.farmer_approved_id}")
        admin_c.post(
            f"/admin/users/{self.farmer_approved_id}/suspend",
            data={"csrf_token": csrf, "reason": "Preserve batches check"},
        )
        with self.app.app_context():
            self.assertIsNotNone(get_batch_by_code("D8-PRESERVE-01"))
        csrf = self._get_csrf_for(admin_c, f"/admin/users/{self.farmer_approved_id}")
        admin_c.post(
            f"/admin/users/{self.farmer_approved_id}/reactivate",
            data={"csrf_token": csrf, "remarks": "Restored after verification"},
        )

        # 16 & 17. Reactivate suspended stakeholder & verify login restored
        csrf = self._get_csrf_for(admin_c, f"/admin/users/{target_id}")
        react_resp = admin_c.post(
            f"/admin/users/{target_id}/reactivate",
            data={"csrf_token": csrf, "remarks": "Audit hold cleared"},
            follow_redirects=False,
        )
        self.assertEqual(react_resp.status_code, 302)
        with self.app.app_context():
            u2 = get_user_by_id(target_id)
            self.assertEqual(u2["approval_status"], "approved")
            self.assertTrue(u2["is_active"])
        restored_c, restored_login = self._login(target_email)
        self.assertEqual(restored_login.status_code, 302)
        self.assertEqual(restored_c.get("/dashboard/farmer").status_code, 200)

        # 11 & 12. Rejection requires reason, preserves record, blocks login
        csrf = self._get_csrf_for(admin_c, f"/admin/users/{rej_id}")
        missing_reason = admin_c.post(
            f"/admin/users/{rej_id}/reject",
            data={"csrf_token": csrf, "reason": "   "},
        )
        self.assertEqual(missing_reason.status_code, 400)

        rej_resp = admin_c.post(
            f"/admin/users/{rej_id}/reject",
            data={"csrf_token": csrf, "reason": "Incomplete processing unit registration details"},
            follow_redirects=False,
        )
        self.assertEqual(rej_resp.status_code, 302)
        with self.app.app_context():
            rej_user = get_user_by_id(rej_id)
            self.assertIsNotNone(rej_user)
            self.assertEqual(rej_user["approval_status"], "rejected")
        _, rej_login = self._login(rej_email)
        self.assertEqual(rej_login.status_code, 403)

    def test_18_to_24_invalid_ids_transitions_csrf_get_self_and_last_admin_guards(self) -> None:
        with self.app.app_context():
            pending_id = create_user(
                full_name="Transition Target",
                email=f"{TEST_PREFIX}trans@example.test",
                role="transporter",
                plain_password=TEST_PASSWORD,
                approval_status="pending",
                is_active=True,
            )

        admin_c, _ = self._login(f"{TEST_PREFIX}admin@example.test")
        csrf = self._get_csrf_for(admin_c, f"/admin/users/{pending_id}")

        # 18. Invalid user ID -> 404
        self.assertEqual(admin_c.get("/admin/users/999999999").status_code, 404)
        self.assertEqual(
            admin_c.post("/admin/users/999999999/approve", data={"csrf_token": csrf}).status_code,
            404,
        )

        # 20a. Cannot suspend or reactivate a pending user (409)
        self.assertEqual(
            admin_c.post(
                f"/admin/users/{pending_id}/suspend",
                data={"csrf_token": csrf, "reason": "Invalid pending suspend"},
            ).status_code,
            409,
        )
        self.assertEqual(
            admin_c.post(
                f"/admin/users/{pending_id}/reactivate",
                data={"csrf_token": csrf},
            ).status_code,
            409,
        )

        # Approve, then test 19. Duplicate approval -> 409; 20b. Cannot reject approved -> 409
        self.assertEqual(
            admin_c.post(f"/admin/users/{pending_id}/approve", data={"csrf_token": csrf}).status_code,
            302,
        )
        csrf = self._get_csrf_for(admin_c, f"/admin/users/{pending_id}")
        self.assertEqual(
            admin_c.post(f"/admin/users/{pending_id}/approve", data={"csrf_token": csrf}).status_code,
            409,
        )
        self.assertEqual(
            admin_c.post(
                f"/admin/users/{pending_id}/reject",
                data={"csrf_token": csrf, "reason": "Should be rejected cleanly via 409"},
            ).status_code,
            409,
        )

        # Suspend, then confirm 19b. Approve does NOT auto-reactivate suspended account (409)
        admin_c.post(
            f"/admin/users/{pending_id}/suspend",
            data={"csrf_token": csrf, "reason": "Suspension test"},
        )
        csrf = self._get_csrf_for(admin_c, f"/admin/users/{pending_id}")
        self.assertEqual(
            admin_c.post(f"/admin/users/{pending_id}/approve", data={"csrf_token": csrf}).status_code,
            409,
        )

        # 21. Missing CSRF token rejected (400)
        self.assertEqual(
            admin_c.post(f"/admin/users/{pending_id}/reactivate", data={}).status_code,
            400,
        )

        # 22. GET modification rejected (405 Method Not Allowed)
        for action in ("approve", "reject", "suspend", "reactivate"):
            self.assertEqual(admin_c.get(f"/admin/users/{pending_id}/{action}").status_code, 405)

        # 23. Administrator self-suspension prevented (400)
        self.assertEqual(
            admin_c.post(
                f"/admin/users/{self.admin_id}/suspend",
                data={"csrf_token": csrf, "reason": "Self suspension attempt"},
            ).status_code,
            400,
        )

        # 24. Unauthorized modification of another admin blocked (403) + last active admin guard (409)
        self.assertEqual(
            admin_c.post(
                f"/admin/users/{self.other_admin_id}/suspend",
                data={"csrf_token": csrf, "reason": "Other admin suspend attempt"},
            ).status_code,
            403,
        )
        class _ZeroOtherAdminsCursor:
            def execute(self, _sql, _params=()):
                return None

            def fetchone(self):
                return {"cnt": 0}

        with self.assertRaises(AdminActionError) as ctx:
            _ensure_not_last_active_admin_tx(_ZeroOtherAdminsCursor(), self.admin_id)
        self.assertEqual(ctx.exception.status_code, 409)

    def test_25_to_28_audit_logs_atomicity_rollback_and_concurrency(self) -> None:
        with self.app.app_context():
            tx_target_id = create_user(
                full_name="Rollback Candidate",
                email=f"{TEST_PREFIX}rollback@example.test",
                role="quality_inspector",
                plain_password=TEST_PASSWORD,
                approval_status="pending",
                is_active=True,
            )

            # 27. Transaction rollback if audit logging fails
            with patch(
                "app.services.admin_service._insert_audit_log_tx",
                side_effect=RuntimeError("Simulated audit log failure"),
            ):
                with self.assertRaises(RuntimeError):
                    approve_stakeholder(tx_target_id, self.admin_id, remarks="Should roll back")

            rolled_back = get_user_by_id(tx_target_id)
            self.assertEqual(rolled_back["approval_status"], "pending")
            self.assertIsNone(rolled_back["approved_by"])

            # 28. Conflicting / duplicate service call after first commit raises 409 cleanly
            first = approve_stakeholder(tx_target_id, self.admin_id, remarks="First concurrent approval")
            self.assertEqual(first["new_state"], "approved_active")
            with self.assertRaises(AdminActionError) as conflict:
                approve_stakeholder(tx_target_id, self.other_admin_id, remarks="Second conflicting approval")
            self.assertEqual(conflict.exception.status_code, 409)

            # 25 & 26. Verify audit log entry and actor recording
            logs = fetch_all(
                "SELECT action, actor_user_id, details_json FROM audit_logs WHERE entity_type='user' AND entity_id=%s",
                (tx_target_id,),
            )
            approved_logs = [l for l in logs if l["action"] == "USER_APPROVED"]
            self.assertEqual(len(approved_logs), 1)
            self.assertEqual(approved_logs[0]["actor_user_id"], self.admin_id)

        # Admin audit logs UI filters by action & actor
        admin_c, _ = self._login(f"{TEST_PREFIX}admin@example.test")
        audit_page = admin_c.get(f"/admin/audit-logs?action=USER_APPROVED&actor_user_id={self.admin_id}")
        self.assertEqual(audit_page.status_code, 200)
        self.assertIn(b"USER_APPROVED", audit_page.data)
        self.assertIn(b"Rollback Candidate", audit_page.data)

    def test_29_and_30_xss_escaping_secret_exclusion_and_tamper_prevention(self) -> None:
        with self.app.app_context():
            xss_target_id = create_user(
                full_name="Tamper Check User",
                email=f"{TEST_PREFIX}tamper@example.test",
                role="manufacturer",
                plain_password=TEST_PASSWORD,
                approval_status="pending",
                is_active=True,
                wallet_address=None,
            )

        admin_c, _ = self._login(f"{TEST_PREFIX}admin@example.test")
        csrf = self._get_csrf_for(admin_c, f"/admin/users/{xss_target_id}")

        # 30. Attempt to inject role=administrator and wallet_address while approving
        resp = admin_c.post(
            f"/admin/users/{xss_target_id}/approve",
            data={
                "csrf_token": csrf,
                "role": "administrator",
                "wallet_address": "0x1111111111111111111111111111111111111111",
                "remarks": '<script>alert("xss")</script> Checked account',
            },
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)

        with self.app.app_context():
            stored = get_user_by_id(xss_target_id)
            self.assertEqual(stored["role"], "manufacturer")
            self.assertIsNone(stored["wallet_address"])

        # 29. Verify no raw password/secrets and script tag is HTML-escaped
        for path in [f"/admin/users/{xss_target_id}", "/admin/audit-logs"]:
            html = admin_c.get(path).data.decode("utf-8")
            self.assertNotIn("password_hash", html)
            self.assertNotIn(TEST_PASSWORD, html)
            self.assertNotIn('<script>alert("xss")</script>', html)
            self.assertIn("&lt;script&gt;alert(&#34;xss&#34;)&lt;/script&gt;", html)


if __name__ == "__main__":
    unittest.main()
