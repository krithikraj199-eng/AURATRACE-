"""Day 7 automated integration tests for all six role-based operational dashboards."""

from __future__ import annotations

from datetime import date, datetime, timedelta
import re
import unittest

from tests.test_isolation import cleanup_isolated_test_app, create_isolated_test_app
from app.auth.rate_limit import login_rate_limiter
from app.db import execute_statement, fetch_one
from app.models import (
    add_product_ingredient,
    create_blockchain_transaction,
    create_collection_record,
    create_herb,
    create_herb_batch,
    create_product,
    create_user,
    log_audit_event,
    record_custody_transfer,
    record_processing,
    record_quality_report,
    register_qr_code,
)


ROLE_ROUTES = {
    "farmer_collector": "/dashboard/farmer",
    "transporter": "/dashboard/transporter",
    "processor": "/dashboard/processor",
    "quality_inspector": "/dashboard/quality-inspector",
    "manufacturer": "/dashboard/manufacturer",
    "administrator": "/dashboard/admin",
}

TEST_PREFIX = "test_day7_"
TEST_PASSWORD = "HerbDash!Strong2026"


def _cleanup_test_day7_data() -> None:
    """Remove any leftover test_day7_* records cleanly in FK-safe order."""
    execute_statement("DELETE FROM audit_logs WHERE action LIKE %s OR entity_id IN (SELECT user_id FROM users WHERE email LIKE %s)", (f"{TEST_PREFIX}%", f"{TEST_PREFIX}%"))
    execute_statement("DELETE FROM blockchain_transactions WHERE batch_code LIKE %s", (f"D7-%",))
    execute_statement("DELETE FROM qr_codes WHERE qr_token LIKE %s", (f"{TEST_PREFIX}%",))
    execute_statement("DELETE FROM product_ingredients WHERE product_id IN (SELECT product_id FROM products WHERE product_code LIKE %s)", ("D7-PROD-%",))
    execute_statement("DELETE FROM products WHERE product_code LIKE %s", ("D7-PROD-%",))
    execute_statement("DELETE FROM quality_reports WHERE report_code LIKE %s", ("D7-QRPT-%",))
    execute_statement("DELETE FROM processing_records WHERE facility_location LIKE %s", (f"{TEST_PREFIX}%",))
    execute_statement("DELETE FROM custody_transfers WHERE remarks LIKE %s", (f"{TEST_PREFIX}%",))
    execute_statement("DELETE FROM collection_records WHERE collection_region LIKE %s", (f"{TEST_PREFIX}%",))
    execute_statement("DELETE FROM herb_batches WHERE batch_code LIKE %s", ("D7-%",))
    execute_statement("DELETE FROM herbs WHERE herb_name LIKE %s", (f"{TEST_PREFIX}%",))
    execute_statement("DELETE FROM users WHERE email LIKE %s", (f"{TEST_PREFIX}%",))


class Day7DashboardTests(unittest.TestCase):
    """Verify RBAC isolation, empty states, and real MySQL data across all 6 dashboards."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.app = create_isolated_test_app()
        cls.app.config["WTF_CSRF_ENABLED"] = True
        login_rate_limiter.clear_all()
        with cls.app.app_context():
            _cleanup_test_day7_data()

            # Create empty-state approved accounts for all 6 roles
            cls.empty_users = {}
            for role in ROLE_ROUTES:
                email = f"{TEST_PREFIX}empty_{role}@example.test"
                uid = create_user(
                    full_name=f"Empty {role}",
                    email=email,
                    role=role,
                    plain_password=TEST_PASSWORD,
                    organization_name="Day7 Empty Org",
                    approval_status="approved",
                    is_active=True,
                )
                cls.empty_users[role] = {"user_id": uid, "email": email}

            # Create isolated pending user for read-only admin queue verification
            cls.pending_uid = create_user(
                full_name="Pending Collector Day7",
                email=f"{TEST_PREFIX}pending_user@example.test",
                role="farmer_collector",
                plain_password=TEST_PASSWORD,
                organization_name="Wayanad Co-op",
                approval_status="pending",
                is_active=True,
            )

            # Create populated scenario actors
            cls.pop_users = {}
            for role in ROLE_ROUTES:
                email = f"{TEST_PREFIX}pop_{role}@example.test"
                uid = create_user(
                    full_name=f"Populated {role}",
                    email=email,
                    role=role,
                    plain_password=TEST_PASSWORD,
                    organization_name="Aura Pop Org",
                    approval_status="approved",
                    is_active=True,
                )
                cls.pop_users[role] = {"user_id": uid, "email": email}

            cls.other_farmer_uid = create_user(
                full_name="Other Farmer Day7",
                email=f"{TEST_PREFIX}other_farmer@example.test",
                role="farmer_collector",
                plain_password=TEST_PASSWORD,
                approval_status="approved",
                is_active=True,
            )

            # Herbs
            cls.herb_tulsi = create_herb(f"{TEST_PREFIX}Tulsi", "Ocimum tenuiflorum D7", "Leaves")
            cls.herb_neem = create_herb(f"{TEST_PREFIX}Neem", "Azadirachta indica D7", "Bark & Leaves")

            now = datetime.utcnow().replace(microsecond=0)

            # Farmer batches: 1 GPS + 1 Manual for pop farmer, plus 1 isolated batch for other farmer
            cls.batch_tulsi = create_herb_batch("D7-TULSI-01", cls.herb_tulsi, cls.pop_users["farmer_collector"]["user_id"], "50.000", batch_status="collected")
            cls.batch_neem = create_herb_batch("D7-NEEM-02", cls.herb_neem, cls.pop_users["farmer_collector"]["user_id"], "40.000", batch_status="collected")
            cls.batch_other = create_herb_batch("D7-OTHER-99", cls.herb_tulsi, cls.other_farmer_uid, "25.000", batch_status="collected")

            create_collection_record(
                cls.batch_tulsi,
                cls.pop_users["farmer_collector"]["user_id"],
                "cultivated",
                now - timedelta(days=3),
                "50.000",
                "11.6854000",
                "76.1320000",
                "gps",
                f"{TEST_PREFIX}Wayanad GPS Plot",
            )
            create_collection_record(
                cls.batch_neem,
                cls.pop_users["farmer_collector"]["user_id"],
                "wild_harvested",
                now - timedelta(days=2),
                "40.000",
                "11.1271000",
                "78.6569000",
                "manual",
                f"{TEST_PREFIX}Dindigul Manual Plot",
            )

            # Custody transfers for transporter: 1 active incoming (initiated), 1 received (transporter holds batch_neem)
            record_custody_transfer(
                cls.batch_tulsi,
                cls.pop_users["farmer_collector"]["user_id"],
                cls.pop_users["transporter"]["user_id"],
                "collection_to_transport",
                "50.000",
                now - timedelta(hours=10),
                transport_vehicle="KL-12-AT-7701",
                transfer_status="initiated",
                remarks=f"{TEST_PREFIX}incoming",
            )
            record_custody_transfer(
                cls.batch_neem,
                cls.pop_users["farmer_collector"]["user_id"],
                cls.pop_users["transporter"]["user_id"],
                "collection_to_transport",
                "40.000",
                now - timedelta(days=1),
                transport_vehicle="TN-57-AT-8820",
                transfer_status="received",
                remarks=f"{TEST_PREFIX}received",
            )

            # Batch specifically in processor custody + processing record
            cls.batch_proc = create_herb_batch("D7-PROC-03", cls.herb_tulsi, cls.pop_users["farmer_collector"]["user_id"], "40.000", batch_status="in_transit")
            execute_statement(
                "UPDATE herb_batches SET current_custodian_id = %s WHERE batch_id = %s",
                (cls.pop_users["processor"]["user_id"], cls.batch_proc),
            )
            record_processing(
                cls.batch_proc,
                cls.pop_users["processor"]["user_id"],
                "drying",
                "40.000",
                "32.500",
                f"{TEST_PREFIX}Coimbatore GMP Drying Unit",
                now - timedelta(hours=6),
                moisture_after_pct="8.25",
            )

            # Batch awaiting QA inspection
            cls.batch_qa_pending = create_herb_batch("D7-QAPEND-04", cls.herb_neem, cls.pop_users["farmer_collector"]["user_id"], "30.000", batch_status="qa_pending")

            # Batch QA passed for manufacturer + Quality Reports (1 passed, 1 failed)
            cls.batch_qa_passed = create_herb_batch("D7-QAPASS-05", cls.herb_tulsi, cls.pop_users["farmer_collector"]["user_id"], "60.000", batch_status="qa_passed")
            cls.batch_qa_failed = create_herb_batch("D7-QAFAIL-06", cls.herb_neem, cls.pop_users["farmer_collector"]["user_id"], "20.000", batch_status="qa_failed")

            record_quality_report(
                cls.batch_qa_passed,
                cls.pop_users["quality_inspector"]["user_id"],
                "D7-QRPT-PASS-01",
                now - timedelta(hours=4),
                overall_status="passed",
                moisture_pct="7.50",
                heavy_metals_ppm="0.120",
            )
            record_quality_report(
                cls.batch_qa_failed,
                cls.pop_users["quality_inspector"]["user_id"],
                "D7-QRPT-FAIL-02",
                now - timedelta(hours=3),
                overall_status="failed",
                moisture_pct="14.90",
                heavy_metals_ppm="2.450",
                pesticide_residue_pass=False,
            )

            # Manufacturer second QA-passed batch + multi-herb product + QR code with scan count 5
            cls.batch_qa_passed_2 = create_herb_batch("D7-QAPASS-07", cls.herb_neem, cls.pop_users["farmer_collector"]["user_id"], "50.000", batch_status="qa_passed")
            cls.product_id = create_product(
                "D7-PROD-01",
                "Aura Tulsi-Neem Elixir D7",
                "Kashayam Liquid",
                cls.pop_users["manufacturer"]["user_id"],
                "500.000",
                date.today(),
                date.today() + timedelta(days=365),
                batch_unit="bottles",
                product_status="released",
            )
            add_product_ingredient(cls.product_id, cls.batch_qa_passed, "10.000", percentage_share="60.00")
            add_product_ingredient(cls.product_id, cls.batch_qa_passed_2, "6.500", percentage_share="40.00")
            qr_id = register_qr_code(
                cls.product_id,
                f"{TEST_PREFIX}qr_token_001",
                f"http://127.0.0.1:5000/verify/{TEST_PREFIX}qr_token_001",
                f"static/qr/{TEST_PREFIX}qr.png",
            )
            execute_statement("UPDATE qr_codes SET scan_count = 5 WHERE qr_id = %s", (qr_id,))

            # Blockchain pending transaction + audit log
            create_blockchain_transaction(
                "herb_batch",
                cls.batch_tulsi,
                "BATCH_REGISTERED",
                "a" * 64,
                batch_code="D7-TULSI-01",
                tx_status="pending",
            )
            log_audit_event(
                f"{TEST_PREFIX}DASHBOARD_AUDIT",
                "herb_batch",
                cls.batch_tulsi,
                actor_user_id=cls.pop_users["administrator"]["user_id"],
            )

    @classmethod
    def tearDownClass(cls) -> None:
        with cls.app.app_context():
            _cleanup_test_day7_data()
        login_rate_limiter.clear_all()
        cleanup_isolated_test_app(cls.app)

    def setUp(self) -> None:
        self.client = self.app.test_client()
        login_rate_limiter.clear_all()

    def _extract_csrf(self, html: bytes) -> str:
        match = re.search(rb'name="csrf_token"[^>]*value="([^"]+)"', html)
        self.assertIsNotNone(match, "CSRF token input missing in rendered HTML")
        return match.group(1).decode("utf-8")

    def _login(self, email: str) -> None:
        self.client = self.app.test_client()
        page = self.client.get("/login")
        self.assertEqual(page.status_code, 200)
        csrf = self._extract_csrf(page.data)
        resp = self.client.post(
            "/login",
            data={"csrf_token": csrf, "email": email, "password": TEST_PASSWORD},
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)

    def test_01_unauthenticated_access_redirects_all_dashboards(self) -> None:
        for route in ["/dashboard", "/dashboard/"] + list(ROLE_ROUTES.values()):
            resp = self.client.get(route, follow_redirects=False)
            self.assertEqual(resp.status_code, 302, f"Expected 302 for unauthenticated {route}")
            self.assertIn("/login", resp.headers["Location"])

    def test_02_strict_cross_role_403_isolation(self) -> None:
        for role, own_route in ROLE_ROUTES.items():
            self._login(self.empty_users[role]["email"])
            idx = self.client.get("/dashboard/", follow_redirects=False)
            self.assertEqual(idx.status_code, 302)
            self.assertIn(own_route, idx.headers["Location"])

            ok_resp = self.client.get(own_route)
            self.assertEqual(ok_resp.status_code, 200)

            for other_role, other_route in ROLE_ROUTES.items():
                if other_role != role:
                    forbidden = self.client.get(other_route)
                    self.assertEqual(forbidden.status_code, 403, f"{role} must receive 403 on {other_route}")

    def test_03_empty_states_render_clean_zero_metrics(self) -> None:
        self._login(self.empty_users["farmer_collector"]["email"])
        farmer_resp = self.client.get("/dashboard/farmer")
        self.assertEqual(farmer_resp.status_code, 200)
        self.assertIn(b"No Herb Batches Registered Yet", farmer_resp.data)
        self.assertIn(b"Farmer / Wild Collector Dashboard", farmer_resp.data)

        self._login(self.empty_users["transporter"]["email"])
        trans_resp = self.client.get("/dashboard/transporter")
        self.assertEqual(trans_resp.status_code, 200)
        self.assertIn(b"No Custody Transfers Assigned Yet", trans_resp.data)

        self._login(self.empty_users["processor"]["email"])
        proc_resp = self.client.get("/dashboard/processor")
        self.assertEqual(proc_resp.status_code, 200)
        self.assertIn(b"No Processing Events Logged Yet", proc_resp.data)
        self.assertIn(b"N/A", proc_resp.data)

        self._login(self.empty_users["quality_inspector"]["email"])
        qa_resp = self.client.get("/dashboard/quality-inspector")
        self.assertEqual(qa_resp.status_code, 200)
        self.assertIn(b"No Quality Reports Issued Yet", qa_resp.data)

        self._login(self.empty_users["manufacturer"]["email"])
        mfg_resp = self.client.get("/dashboard/manufacturer")
        self.assertEqual(mfg_resp.status_code, 200)
        self.assertIn(b"No Formulated Products Created Yet", mfg_resp.data)

    def test_04_farmer_dashboard_real_data_and_user_isolation(self) -> None:
        self._login(self.pop_users["farmer_collector"]["email"])
        resp = self.client.get("/dashboard/farmer")
        self.assertEqual(resp.status_code, 200)
        body = resp.data.decode("utf-8")
        self.assertIn("D7-TULSI-01", body)
        self.assertIn("D7-NEEM-02", body)
        self.assertIn("90.000", body)  # 50 + 40 kg combined
        self.assertIn("GPS: 1 | Manual: 1", body)
        self.assertNotIn("D7-OTHER-99", body)  # strictly scoped to collector_id

    def test_05_transporter_dashboard_real_transfers_and_custody(self) -> None:
        self._login(self.pop_users["transporter"]["email"])
        resp = self.client.get("/dashboard/transporter")
        self.assertEqual(resp.status_code, 200)
        body = resp.data.decode("utf-8")
        self.assertIn("D7-TULSI-01", body)
        self.assertIn("D7-NEEM-02", body)
        self.assertIn("Collection To Transport", body)
        self.assertIn("Populated farmer_collector", body)

    def test_06_processor_dashboard_real_yields_and_moisture(self) -> None:
        self._login(self.pop_users["processor"]["email"])
        resp = self.client.get("/dashboard/processor")
        self.assertEqual(resp.status_code, 200)
        body = resp.data.decode("utf-8")
        self.assertIn("D7-PROC-03", body)
        self.assertIn("32.500", body)
        self.assertIn("8.25%", body)
        self.assertIn("Coimbatore GMP Drying Unit", body)

    def test_07_quality_inspector_dashboard_queue_and_reports(self) -> None:
        self._login(self.pop_users["quality_inspector"]["email"])
        resp = self.client.get("/dashboard/quality-inspector")
        self.assertEqual(resp.status_code, 200)
        body = resp.data.decode("utf-8")
        self.assertIn("D7-QAPEND-04", body)
        self.assertIn("D7-QRPT-PASS-01", body)
        self.assertIn("D7-QRPT-FAIL-02", body)

    def test_08_manufacturer_dashboard_approved_stock_and_qr(self) -> None:
        self._login(self.pop_users["manufacturer"]["email"])
        resp = self.client.get("/dashboard/manufacturer")
        self.assertEqual(resp.status_code, 200)
        body = resp.data.decode("utf-8")
        self.assertIn("D7-QAPASS-05", body)
        self.assertIn("D7-QAPASS-07", body)
        self.assertIn("D7-PROD-01", body)
        self.assertIn("Aura Tulsi-Neem Elixir D7", body)
        self.assertIn("2 herb batch(es)", body)

    def test_09_admin_dashboard_readonly_queue_audit_and_health(self) -> None:
        self._login(self.pop_users["administrator"]["email"])
        with self.app.app_context():
            log_audit_event(
                f"{TEST_PREFIX}DASHBOARD_AUDIT",
                "herb_batch",
                self.batch_tulsi,
                actor_user_id=self.pop_users["administrator"]["user_id"],
            )
        resp = self.client.get("/dashboard/admin")
        self.assertEqual(resp.status_code, 200)
        body = resp.data.decode("utf-8")
        self.assertIn("Pending Collector Day7", body)
        self.assertIn("Web3 Governance Console", body)
        self.assertIn(f"{TEST_PREFIX}DASHBOARD_AUDIT", body)
        self.assertIn("BATCH_REGISTERED", body)
        self.assertIn("Infrastructure &amp; Node Health", body)
        # Ensure Day 8 approve/reject POST forms do NOT exist yet
        self.assertNotIn("/approve", body)
        self.assertNotIn("/reject", body)

    def test_10_session_integrity_shows_no_raw_password_or_secret(self) -> None:
        self._login(self.pop_users["farmer_collector"]["email"])
        resp = self.client.get("/dashboard/farmer")
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn(TEST_PASSWORD.encode("utf-8"), resp.data)
        self.assertNotIn(b"password_hash", resp.data)

        # Also verify test DB count of TEST_PREFIX users exists prior to teardown
        with self.app.app_context():
            row = fetch_one("SELECT COUNT(*) AS cnt FROM users WHERE email LIKE %s", (f"{TEST_PREFIX}%",))
            self.assertGreater(int(row["cnt"]), 0)


if __name__ == "__main__":
    unittest.main()
