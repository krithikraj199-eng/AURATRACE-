"""Day 11 automated tests for two-party custody transfers, locking, hashing, privacy, and RBAC."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal
import re
import unittest
from unittest.mock import patch

from tests.test_isolation import cleanup_isolated_test_app, create_isolated_test_app
from app.auth.rate_limit import login_rate_limiter
from app.db import execute_statement, fetch_all, fetch_one
from app.models import (
    create_collection_record,
    create_herb_batch,
    create_user,
)
from app.services.catalog_service import seed_botanical_catalog
from app.services.custody_service import (
    accept_custody_transfer,
    initiate_custody_transfer,
)
from app.services.hashing import (
    TRANSFER_EVENT_TYPE,
    TRANSFER_SCHEMA_VERSION,
    hash_collection_event,
    verify_persisted_collection_hash,
    verify_persisted_transfer_hash,
)

TEST_PREFIX = "test_day11_"
TEST_PASSWORD = "Custody!Strong2026"
CSRF_RE = re.compile(rb'name="csrf_token"[^>]*value="([^"]+)"')
SUB_TOKEN_RE = re.compile(rb'name="submission_token"[^>]*value="([^"]+)"')


def _extract_csrf(html: bytes) -> str:
    match = CSRF_RE.search(html)
    if not match:
        raise AssertionError("Missing CSRF token input.")
    return match.group(1).decode("utf-8")


def _extract_sub_token(html: bytes) -> str:
    match = SUB_TOKEN_RE.search(html)
    if not match:
        raise AssertionError("Missing submission_token input.")
    return match.group(1).decode("utf-8")


def _cleanup_test_day11_data() -> None:
    execute_statement(
        "DELETE FROM audit_logs WHERE actor_user_id IN (SELECT user_id FROM users WHERE email LIKE %s) "
        "OR (entity_type = 'user' AND entity_id IN (SELECT user_id FROM users WHERE email LIKE %s))",
        (f"{TEST_PREFIX}%", f"{TEST_PREFIX}%"),
    )
    execute_statement(
        "DELETE bt FROM blockchain_transactions bt "
        "JOIN herb_batches hb ON hb.batch_code = bt.batch_code "
        "JOIN users u ON u.user_id = hb.collector_id "
        "WHERE u.email LIKE %s",
        (f"{TEST_PREFIX}%",),
    )
    execute_statement(
        "DELETE ct FROM custody_transfers ct "
        "JOIN herb_batches hb ON hb.batch_id = ct.batch_id "
        "JOIN users u ON u.user_id = hb.collector_id "
        "WHERE u.email LIKE %s",
        (f"{TEST_PREFIX}%",),
    )
    execute_statement(
        "DELETE cr FROM collection_records cr "
        "JOIN users u ON u.user_id = cr.collector_id "
        "WHERE u.email LIKE %s",
        (f"{TEST_PREFIX}%",),
    )
    execute_statement(
        "DELETE hb FROM herb_batches hb "
        "JOIN users u ON u.user_id = hb.collector_id "
        "WHERE u.email LIKE %s",
        (f"{TEST_PREFIX}%",),
    )
    execute_statement("DELETE FROM users WHERE email LIKE %s", (f"{TEST_PREFIX}%",))


class Day11CustodyTransferTests(unittest.TestCase):
    """Verify full two-party custody workflows, concurrency locks, hashing, and RBAC."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.app = create_isolated_test_app()
        with cls.app.app_context():
            seed_botanical_catalog()

    @classmethod
    def tearDownClass(cls) -> None:
        cleanup_isolated_test_app(cls.app)

    def _db_one(self, query: str, params=()):
        with self.app.app_context():
            return fetch_one(query, params)

    def _db_exec(self, query: str, params=()):
        with self.app.app_context():
            return execute_statement(query, params)

    def _srv_init(self, sender_id: int, role: str, form_data: dict):
        with self.app.app_context():
            return initiate_custody_transfer(sender_id, role, form_data)

    def _srv_accept(self, tid: int, actor_id: int, role: str, note: str = ""):
        with self.app.app_context():
            return accept_custody_transfer(tid, actor_id, role, note)

    def setUp(self) -> None:
        login_rate_limiter.clear_all()
        with self.app.app_context():
            _cleanup_test_day11_data()

            self.herb = fetch_one("SELECT herb_id, botanical_name, herb_name FROM herbs WHERE is_active = 1 LIMIT 1")
            assert self.herb is not None

            self.farmer_id = create_user(
                full_name="Day11 Farmer A",
                email=f"{TEST_PREFIX}farmer_a@auratrace.test",
                plain_password=TEST_PASSWORD,
                role="farmer_collector",
                organization_name="Wayanad Collective",
                approval_status="approved",
                is_active=True,
            )
            self.other_farmer_id = create_user(
                full_name="Day11 Farmer B",
                email=f"{TEST_PREFIX}farmer_b@auratrace.test",
                plain_password=TEST_PASSWORD,
                role="farmer_collector",
                organization_name="Idukki Co-op",
                approval_status="approved",
                is_active=True,
            )
            self.transporter_id = create_user(
                full_name="Day11 Transporter A",
                email=f"{TEST_PREFIX}transporter_a@auratrace.test",
                plain_password=TEST_PASSWORD,
                role="transporter",
                organization_name="Sahyadri Cold Freight",
                approval_status="approved",
                is_active=True,
            )
            self.other_transporter_id = create_user(
                full_name="Day11 Transporter B",
                email=f"{TEST_PREFIX}transporter_b@auratrace.test",
                plain_password=TEST_PASSWORD,
                role="transporter",
                organization_name="Nilgiri Logistics",
                approval_status="approved",
                is_active=True,
            )
            self.processor_id = create_user(
                full_name="Day11 Processor A",
                email=f"{TEST_PREFIX}processor_a@auratrace.test",
                plain_password=TEST_PASSWORD,
                role="processor",
                organization_name="Kochi Herbal Unit",
                approval_status="approved",
                is_active=True,
            )
            self.qa_id = create_user(
                full_name="Day11 QA Inspector",
                email=f"{TEST_PREFIX}qa@auratrace.test",
                plain_password=TEST_PASSWORD,
                role="quality_inspector",
                approval_status="approved",
                is_active=True,
            )
            self.mfg_id = create_user(
                full_name="Day11 Manufacturer",
                email=f"{TEST_PREFIX}mfg@auratrace.test",
                plain_password=TEST_PASSWORD,
                role="manufacturer",
                approval_status="approved",
                is_active=True,
            )
            self.admin_id = create_user(
                full_name="Day11 Admin",
                email=f"{TEST_PREFIX}admin@auratrace.test",
                plain_password=TEST_PASSWORD,
                role="administrator",
                approval_status="approved",
                is_active=True,
            )
            self.pending_transporter_id = create_user(
                full_name="Day11 Pending Transporter",
                email=f"{TEST_PREFIX}pending_trans@auratrace.test",
                plain_password=TEST_PASSWORD,
                role="transporter",
                approval_status="pending",
                is_active=True,
            )
            self.suspended_transporter_id = create_user(
                full_name="Day11 Suspended Transporter",
                email=f"{TEST_PREFIX}susp_trans@auratrace.test",
                plain_password=TEST_PASSWORD,
                role="transporter",
                approval_status="approved",
                is_active=False,
            )

            self.batch_code = "AURA-D11-CULT01"
            self.batch_id = create_herb_batch(
                batch_code=self.batch_code,
                herb_id=self.herb["herb_id"],
                collector_id=self.farmer_id,
                original_quantity=Decimal("42.500"),
                unit="kg",
                batch_status="collected",
            )
            _, col_hash = hash_collection_event(
                event_uuid="11111111-1111-4111-8111-111111111111",
                batch_code=self.batch_code,
                botanical_id=self.herb["herb_id"],
                botanical_name=self.herb["botanical_name"],
                collector_id=self.farmer_id,
                collection_type="cultivated",
                collection_timestamp=datetime(2026, 12, 1, 9, 0, 0),
                quantity=Decimal("42.500"),
                unit="kg",
                latitude=Decimal("11.6854000"),
                longitude=Decimal("76.1320000"),
                location_capture_method="manual",
                collection_region="Wayanad District, Kerala",
                schema_version="1.1",
            )
            cr_id = create_collection_record(
                batch_id=self.batch_id,
                collector_id=self.farmer_id,
                collection_type="cultivated",
                collection_quantity=Decimal("42.500"),
                unit="kg",
                latitude=Decimal("11.6854000"),
                longitude=Decimal("76.1320000"),
                location_capture_method="manual",
                collection_region="Wayanad District, Kerala",
                collection_date=datetime(2026, 12, 1, 9, 0, 0),
                record_hash=col_hash,
            )
            execute_statement("UPDATE collection_records SET hash_schema_version = '1.1' WHERE collection_id = %s", (cr_id,))

            self.wild_batch_code = "AURA-D11-WILD02"
            self.wild_batch_id = create_herb_batch(
                batch_code=self.wild_batch_code,
                herb_id=self.herb["herb_id"],
                collector_id=self.farmer_id,
                original_quantity=Decimal("12.000"),
                unit="kg",
                batch_status="collected",
            )
            cr_wild_id = create_collection_record(
                batch_id=self.wild_batch_id,
                collector_id=self.farmer_id,
                collection_type="wild_harvested",
                collection_quantity=Decimal("12.000"),
                unit="kg",
                latitude=Decimal("11.4102000"),
                longitude=Decimal("76.4215000"),
                location_capture_method="manual",
                collection_region="Silent Valley Buffer Zone",
                collection_date=datetime(2026, 12, 1, 10, 0, 0),
                record_hash="b" * 64,
            )
            execute_statement("UPDATE collection_records SET hash_schema_version = '1.1' WHERE collection_id = %s", (cr_wild_id,))

    def tearDown(self) -> None:
        with self.app.app_context():
            _cleanup_test_day11_data()
        login_rate_limiter.clear_all()

    def _login(self, client, email: str) -> None:
        page = client.get("/login")
        csrf = _extract_csrf(page.data)
        resp = client.post(
            "/login",
            data={"csrf_token": csrf, "email": email, "password": TEST_PASSWORD},
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)

    def test_01_unauthenticated_redirects(self) -> None:
        client = self.app.test_client()
        for url in (
            "/custody/transfers",
            "/custody/transfers/new",
            "/custody/transfers/incoming",
            "/custody/transfers/outgoing",
            "/custody/transfers/1",
        ):
            resp = client.get(url, follow_redirects=False)
            self.assertEqual(resp.status_code, 302)
            self.assertIn("/login", resp.location)

    def test_02_role_restrictions_and_ineligible_initiators(self) -> None:
        # QA inspector, manufacturer, and admin remain unauthorized to initiate transfers
        for role_email in (
            f"{TEST_PREFIX}qa@auratrace.test",
            f"{TEST_PREFIX}mfg@auratrace.test",
            f"{TEST_PREFIX}admin@auratrace.test",
        ):
            c = self.app.test_client()
            self._login(c, role_email)
            resp = c.get("/custody/transfers/new")
            self.assertEqual(resp.status_code, 403)

        # Processor can open Day 14 Processor->Manufacturer dispatch page, but sees no pre-QA batches
        pc = self.app.test_client()
        self._login(pc, f"{TEST_PREFIX}processor_a@auratrace.test")
        p_resp = pc.get("/custody/transfers/new")
        self.assertEqual(p_resp.status_code, 200)
        self.assertIn(b"No Eligible Batches Available", p_resp.data)

    def test_03_full_two_party_chain_farmer_transporter_processor(self) -> None:
        farmer_c = self.app.test_client()
        trans_c = self.app.test_client()
        proc_c = self.app.test_client()

        # 1. Farmer initiates transfer to approved Transporter (GPS mode)
        self._login(farmer_c, f"{TEST_PREFIX}farmer_a@auratrace.test")
        new_page = farmer_c.get(f"/custody/transfers/new?batch_code={self.batch_code}")
        self.assertEqual(new_page.status_code, 200)
        csrf = _extract_csrf(new_page.data)
        sub_tok = _extract_sub_token(new_page.data)

        resp = farmer_c.post(
            "/custody/transfers/new",
            data={
                "csrf_token": csrf,
                "submission_token": sub_tok,
                "batch_id": str(self.batch_id),
                "to_user_id": str(self.transporter_id),
                "transferred_quantity": "42.500",
                "unit": "kg",
                "transport_vehicle": "KL-12-AT-4092",
                "handover_region": "Kalpetta Logistics Hub",
                "location_capture_method": "gps",
                "transfer_latitude": "11.6103000",
                "transfer_longitude": "76.0825000",
                "location_accuracy_m": "18.50",
                "location_captured_at": "2026-12-06T08:15:00Z",
                "gps_confirmed": "1",
                "remarks": "Moisture-sealed jute sacks, seal #991.",
            },
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)
        transfer_id = int(resp.location.rstrip("/").split("/")[-1])

        # Verify initiated state: NO custodian change yet, NO blockchain row yet!
        t1 = self._db_one("SELECT * FROM custody_transfers WHERE transfer_id = %s", (transfer_id,))
        assert t1 is not None
        self.assertEqual(t1["transfer_status"], "initiated")
        self.assertIsNone(t1["record_hash"])
        b1 = self._db_one("SELECT current_custodian_id, batch_status FROM herb_batches WHERE batch_id = %s", (self.batch_id,))
        assert b1 is not None
        self.assertEqual(b1["current_custodian_id"], self.farmer_id)
        self.assertEqual(b1["batch_status"], "collected")
        self.assertEqual(
            self._db_one("SELECT COUNT(*) AS cnt FROM blockchain_transactions WHERE batch_code = %s", (self.batch_code,))["cnt"],
            0,
        )

        # Replay submission_token blocked cleanly (409)
        replay = farmer_c.post(
            "/custody/transfers/new",
            data={
                "csrf_token": csrf,
                "submission_token": sub_tok,
                "batch_id": str(self.batch_id),
                "to_user_id": str(self.transporter_id),
            },
        )
        self.assertEqual(replay.status_code, 409)

        # Duplicate dispatch while initiated is blocked (409)
        _, dup_errs, dup_code = self._srv_init(
            self.farmer_id,
            "farmer_collector",
            {
                "batch_id": str(self.batch_id),
                "to_user_id": str(self.other_transporter_id),
                "transferred_quantity": "42.500",
                "unit": "kg",
                "transport_vehicle": "KL-01-XX-1111",
                "handover_region": "Kozhikode Checkpoint",
                "location_capture_method": "manual",
            },
        )
        self.assertEqual(dup_code, 409)
        self.assertTrue(any("unresolved" in e.lower() or "active" in e.lower() for e in dup_errs))

        # 2. Transporter logs in, accepts transfer -> shifts custody, creates SHA-256 hash & pending blockchain tx
        self._login(trans_c, f"{TEST_PREFIX}transporter_a@auratrace.test")
        detail_page = trans_c.get(f"/custody/transfers/{transfer_id}")
        self.assertEqual(detail_page.status_code, 200)
        t_csrf = _extract_csrf(detail_page.data)

        acc_resp = trans_c.post(
            f"/custody/transfers/{transfer_id}/accept",
            data={"csrf_token": t_csrf, "decision_reason": "Seal #991 verified intact."},
            follow_redirects=False,
        )
        self.assertEqual(acc_resp.status_code, 302)

        t1_after = self._db_one("SELECT * FROM custody_transfers WHERE transfer_id = %s", (transfer_id,))
        assert t1_after is not None
        self.assertEqual(t1_after["transfer_status"], "received")
        self.assertIsNotNone(t1_after["received_time"])
        self.assertEqual(len(t1_after["record_hash"]), 64)

        b1_after = self._db_one("SELECT current_custodian_id, batch_status, remaining_quantity, original_quantity FROM herb_batches WHERE batch_id = %s", (self.batch_id,))
        assert b1_after is not None
        self.assertEqual(b1_after["current_custodian_id"], self.transporter_id)
        self.assertEqual(b1_after["batch_status"], "in_transit")
        self.assertEqual(b1_after["remaining_quantity"], b1_after["original_quantity"])

        # Deterministic hash verification
        hash_ok, _, _ = verify_persisted_transfer_hash(batch_code=self.batch_code, transfer_row=t1_after)
        self.assertTrue(hash_ok)

        # Pending blockchain transaction check
        btx = self._db_one(
            "SELECT * FROM blockchain_transactions WHERE entity_type = 'custody_transfer' AND entity_id = %s",
            (transfer_id,),
        )
        assert btx is not None
        self.assertEqual(btx["event_type"], TRANSFER_EVENT_TYPE)
        self.assertEqual(btx["tx_status"], "pending")
        self.assertIsNone(btx["tx_hash"])
        self.assertEqual(btx["data_hash"], t1_after["record_hash"])

        # Duplicate accept or dispute on already accepted transfer -> 409
        dup_acc = trans_c.post(
            f"/custody/transfers/{transfer_id}/accept",
            data={"csrf_token": t_csrf},
        )
        self.assertEqual(dup_acc.status_code, 409)

        # 3. Transporter initiates onward handover to approved Processor (Manual map checkpoint)
        t_new_page = trans_c.get(f"/custody/transfers/new?batch_code={self.batch_code}")
        self.assertEqual(t_new_page.status_code, 200)
        t_new_csrf = _extract_csrf(t_new_page.data)
        t_new_tok = _extract_sub_token(t_new_page.data)

        resp2 = trans_c.post(
            "/custody/transfers/new",
            data={
                "csrf_token": t_new_csrf,
                "submission_token": t_new_tok,
                "batch_id": str(self.batch_id),
                "to_user_id": str(self.processor_id),
                "transferred_quantity": "42.500",
                "unit": "kg",
                "transport_vehicle": "KL-12-AT-4092",
                "handover_region": "Kochi Processing Dock",
                "location_capture_method": "manual",
                "transfer_latitude": "9.9312000",
                "transfer_longitude": "76.2673000",
                "remarks": "Delivered to receiving bay 2.",
            },
            follow_redirects=False,
        )
        self.assertEqual(resp2.status_code, 302)
        transfer2_id = int(resp2.location.rstrip("/").split("/")[-1])

        # 4. Processor accepts custody
        self._login(proc_c, f"{TEST_PREFIX}processor_a@auratrace.test")
        p_detail = proc_c.get(f"/custody/transfers/{transfer2_id}")
        self.assertEqual(p_detail.status_code, 200)
        p_csrf = _extract_csrf(p_detail.data)
        p_acc = proc_c.post(
            f"/custody/transfers/{transfer2_id}/accept",
            data={"csrf_token": p_csrf, "decision_reason": "Received into quarantine bay."},
            follow_redirects=False,
        )
        self.assertEqual(p_acc.status_code, 302)

        b_final = self._db_one("SELECT current_custodian_id, original_quantity, remaining_quantity FROM herb_batches WHERE batch_id = %s", (self.batch_id,))
        assert b_final is not None
        self.assertEqual(b_final["current_custodian_id"], self.processor_id)
        self.assertEqual(b_final["remaining_quantity"], b_final["original_quantity"])

        # Farmer's batch detail displays complete chronological timeline
        f_batch_page = farmer_c.get(f"/farmer/batches/{self.batch_code}")
        self.assertEqual(f_batch_page.status_code, 200)
        html_text = f_batch_page.data.decode("utf-8")
        self.assertIn("Origin Collection Registered", html_text)
        self.assertIn(f"Transfer #{transfer_id} Initiated", html_text)
        self.assertIn(f"Transfer #{transfer_id} Accepted", html_text)
        self.assertIn(f"Transfer #{transfer2_id} Initiated", html_text)
        self.assertIn(f"Transfer #{transfer2_id} Accepted", html_text)

    def test_04_dispute_and_cancel_workflow_unlocks_redispatch(self) -> None:
        outcome, errs, code = self._srv_init(
            self.farmer_id,
            "farmer_collector",
            {
                "batch_id": str(self.batch_id),
                "to_user_id": str(self.transporter_id),
                "transferred_quantity": "42.500",
                "unit": "kg",
                "transport_vehicle": "KL-12-AT-1001",
                "handover_region": "Sulthan Bathery Hub",
                "location_capture_method": "manual",
            },
        )
        self.assertEqual(code, 201, errs)
        tid = outcome["transfer_id"]

        trans_c = self.app.test_client()
        self._login(trans_c, f"{TEST_PREFIX}transporter_a@auratrace.test")
        detail = trans_c.get(f"/custody/transfers/{tid}")
        csrf = _extract_csrf(detail.data)

        # Dispute without reason rejected (400)
        bad_disp = trans_c.post(f"/custody/transfers/{tid}/dispute", data={"csrf_token": csrf, "decision_reason": "No"})
        self.assertEqual(bad_disp.status_code, 400)

        # Valid dispute preserves custody with Farmer & logs no blockchain record
        disp = trans_c.post(
            f"/custody/transfers/{tid}/dispute",
            data={"csrf_token": csrf, "decision_reason": "Damaged moisture seal observed at dock."},
            follow_redirects=False,
        )
        self.assertEqual(disp.status_code, 302)
        t_row = self._db_one("SELECT * FROM custody_transfers WHERE transfer_id = %s", (tid,))
        self.assertEqual(t_row["transfer_status"], "disputed")
        b_row = self._db_one("SELECT current_custodian_id, batch_status FROM herb_batches WHERE batch_id = %s", (self.batch_id,))
        self.assertEqual(b_row["current_custodian_id"], self.farmer_id)
        self.assertEqual(b_row["batch_status"], "collected")
        self.assertEqual(self._db_one("SELECT COUNT(*) AS cnt FROM blockchain_transactions WHERE batch_code = %s", (self.batch_code,))["cnt"], 0)

        # Recipient cannot cancel sender's transfer (403)
        self.assertEqual(
            trans_c.post(f"/custody/transfers/{tid}/cancel", data={"csrf_token": csrf, "decision_reason": "Cancel attempt"}).status_code,
            403,
        )

        # Farmer cancels disputed transfer -> allows re-dispatch to another approved transporter
        farmer_c = self.app.test_client()
        self._login(farmer_c, f"{TEST_PREFIX}farmer_a@auratrace.test")
        f_detail = farmer_c.get(f"/custody/transfers/{tid}")
        f_csrf = _extract_csrf(f_detail.data)
        cancel_resp = farmer_c.post(
            f"/custody/transfers/{tid}/cancel",
            data={"csrf_token": f_csrf, "decision_reason": "Repackaged batch into new sealed sacks."},
            follow_redirects=False,
        )
        self.assertEqual(cancel_resp.status_code, 302)
        self.assertEqual(self._db_one("SELECT transfer_status FROM custody_transfers WHERE transfer_id = %s", (tid,))["transfer_status"], "cancelled")

        # Now initiating a replacement transfer succeeds cleanly!
        outcome2, errs2, code2 = self._srv_init(
            self.farmer_id,
            "farmer_collector",
            {
                "batch_id": str(self.batch_id),
                "to_user_id": str(self.other_transporter_id),
                "transferred_quantity": "42.500",
                "unit": "kg",
                "transport_vehicle": "KL-12-AT-2002",
                "handover_region": "Kalpetta Hub Gate 2",
                "location_capture_method": "manual",
            },
        )
        self.assertEqual(code2, 201, errs2)
        self.assertNotEqual(outcome2["transfer_id"], tid)

    def test_05_validation_security_and_cross_party_isolation(self) -> None:
        # Partial transfer rejected
        _, errs, code = self._srv_init(
            self.farmer_id,
            "farmer_collector",
            {
                "batch_id": str(self.batch_id),
                "to_user_id": str(self.transporter_id),
                "transferred_quantity": "10.000",
                "unit": "kg",
                "transport_vehicle": "KL-12-AT-1001",
                "handover_region": "Hub",
                "location_capture_method": "manual",
            },
        )
        self.assertEqual(code, 400)
        self.assertTrue(any("whole-batch" in e.lower() for e in errs))

        # Pending, suspended, wrong-role, and self-transfer rejected
        for bad_target, expected_code in (
            (self.pending_transporter_id, 403),
            (self.suspended_transporter_id, 403),
            (self.processor_id, 403),  # farmer cannot skip transporter
            (self.farmer_id, 400),     # self-transfer blocked
        ):
            _, _, res_code = self._srv_init(
                self.farmer_id,
                "farmer_collector",
                {
                    "batch_id": str(self.batch_id),
                    "to_user_id": str(bad_target),
                    "transferred_quantity": "42.500",
                    "unit": "kg",
                    "transport_vehicle": "KL-12-AT-1001",
                    "handover_region": "Hub",
                    "location_capture_method": "manual",
                },
            )
            self.assertEqual(res_code, expected_code)

        # Ineligible batch statuses rejected (qa_failed, recalled, qa_pending)
        for bad_status in ("qa_failed", "recalled", "qa_pending"):
            with self.app.app_context():
                bad_bid = create_herb_batch(
                    batch_code=f"AURA-D11-{bad_status.upper()}",
                    herb_id=self.herb["herb_id"],
                    collector_id=self.farmer_id,
                    original_quantity=Decimal("10.000"),
                    unit="kg",
                    batch_status=bad_status,
                )
            _, _, bad_code = self._srv_init(
                self.farmer_id,
                "farmer_collector",
                {
                    "batch_id": str(bad_bid),
                    "to_user_id": str(self.transporter_id),
                    "transferred_quantity": "10.000",
                    "unit": "kg",
                    "transport_vehicle": "KL-12-AT-1001",
                    "handover_region": "Hub",
                    "location_capture_method": "manual",
                },
            )
            self.assertEqual(bad_code, 409)

        # GPS spoofing checks: GPS without confirmation or negative accuracy -> 400
        _, gps_errs, gps_code = self._srv_init(
            self.farmer_id,
            "farmer_collector",
            {
                "batch_id": str(self.batch_id),
                "to_user_id": str(self.transporter_id),
                "transferred_quantity": "42.500",
                "unit": "kg",
                "transport_vehicle": "KL-12-AT-1001",
                "handover_region": "Hub",
                "location_capture_method": "gps",
                "transfer_latitude": "11.6103000",
                "transfer_longitude": "76.0825000",
                "location_accuracy_m": "-5",
                "location_captured_at": "2026-12-06T08:00:00Z",
                "gps_confirmed": "",
            },
        )
        self.assertEqual(gps_code, 400)
        self.assertGreaterEqual(len(gps_errs), 2)

        # Create valid wild-harvested transfer to test privacy gate + cross-party 403 + admin read-only
        wild_out, wild_errs, wild_code = self._srv_init(
            self.farmer_id,
            "farmer_collector",
            {
                "batch_id": str(self.wild_batch_id),
                "to_user_id": str(self.transporter_id),
                "transferred_quantity": "12.000",
                "unit": "kg",
                "transport_vehicle": "KL-12-AT-7777",
                "handover_region": "Nilambur Logistics Gate",
                "location_capture_method": "manual",
                "transfer_latitude": "11.2790000",
                "transfer_longitude": "76.2250000",
            },
        )
        self.assertEqual(wild_code, 201, wild_errs)
        wild_tid = wild_out["transfer_id"]

        # Unrelated farmer & unrelated transporter receive 403
        other_f = self.app.test_client()
        self._login(other_f, f"{TEST_PREFIX}farmer_b@auratrace.test")
        self.assertEqual(other_f.get(f"/custody/transfers/{wild_tid}").status_code, 403)

        other_t = self.app.test_client()
        self._login(other_t, f"{TEST_PREFIX}transporter_b@auratrace.test")
        self.assertEqual(other_t.get(f"/custody/transfers/{wild_tid}").status_code, 403)

        # Transporter view enforces wild-harvest map gate and hides raw wild origin coordinates
        trans_c = self.app.test_client()
        self._login(trans_c, f"{TEST_PREFIX}transporter_a@auratrace.test")
        wild_view = trans_c.get(f"/custody/transfers/{wild_tid}")
        self.assertEqual(wild_view.status_code, 200)
        wild_html = wild_view.data.decode("utf-8")
        self.assertIn('data-sensitive-wild="true"', wild_html)
        self.assertIn("Wild-Harvest Location Privacy Mode Active", wild_html)
        self.assertNotIn("11.4102000", wild_html)

        # Admin sees read-only oversight view without decision forms; POST endpoints return 403
        admin_c = self.app.test_client()
        self._login(admin_c, f"{TEST_PREFIX}admin@auratrace.test")
        adm_view = admin_c.get(f"/custody/transfers/{wild_tid}")
        self.assertEqual(adm_view.status_code, 200)
        adm_html = adm_view.data.decode("utf-8")
        self.assertIn("Read-Only Oversight View", adm_html)
        self.assertNotIn(f"/custody/transfers/{wild_tid}/accept", adm_html)
        self.assertNotIn(f"/custody/transfers/{wild_tid}/dispute", adm_html)

        adm_dash = admin_c.get("/dashboard/admin")
        csrf_adm = _extract_csrf(adm_dash.data)
        self.assertEqual(
            admin_c.post(f"/custody/transfers/{wild_tid}/accept", data={"csrf_token": csrf_adm}).status_code,
            403,
        )

    def test_06_multi_connection_concurrency_and_rollback(self) -> None:
        outcome, errs, code = self._srv_init(
            self.farmer_id,
            "farmer_collector",
            {
                "batch_id": str(self.batch_id),
                "to_user_id": str(self.transporter_id),
                "transferred_quantity": "42.500",
                "unit": "kg",
                "transport_vehicle": "KL-12-CONC-1",
                "handover_region": "Concurrency Checkpoint",
                "location_capture_method": "manual",
            },
        )
        self.assertEqual(code, 201, errs)
        tid = outcome["transfer_id"]

        # Simulate two parallel connections calling accept_custody_transfer concurrently
        def _worker(_idx: int) -> int:
            return self._srv_accept(tid, self.transporter_id, "transporter", f"Worker {_idx}")[2]

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = sorted(pool.map(_worker, [1, 2]))

        self.assertEqual(results, [200, 409])
        self.assertEqual(
            self._db_one(
                "SELECT COUNT(*) AS cnt FROM blockchain_transactions WHERE entity_type = 'custody_transfer' AND entity_id = %s",
                (tid,),
            )["cnt"],
            1,
        )

        # Simulate concurrent initiation of transport_to_processor by Transporter -> only 1 succeeds
        def _init_worker(idx: int) -> int:
            return self._srv_init(
                self.transporter_id,
                "transporter",
                {
                    "batch_id": str(self.batch_id),
                    "to_user_id": str(self.processor_id),
                    "transferred_quantity": "42.500",
                    "unit": "kg",
                    "transport_vehicle": f"KL-12-CONC-{idx}",
                    "handover_region": "Concurrent Dock",
                    "location_capture_method": "manual",
                },
            )[2]

        with ThreadPoolExecutor(max_workers=2) as pool:
            init_results = sorted(pool.map(_init_worker, [10, 11]))
        self.assertEqual(init_results, [201, 409])

        tid2 = self._db_one(
            "SELECT transfer_id FROM custody_transfers WHERE batch_id = %s AND transfer_status = 'initiated'",
            (self.batch_id,),
        )["transfer_id"]

        with patch("app.services.custody_service.hash_custody_transfer_event", side_effect=RuntimeError("Simulated failure")):
            with self.assertRaises(RuntimeError):
                self._srv_accept(tid2, self.processor_id, "processor", "Should rollback")

        self.assertEqual(self._db_one("SELECT transfer_status FROM custody_transfers WHERE transfer_id = %s", (tid2,))["transfer_status"], "initiated")
        self.assertEqual(self._db_one("SELECT current_custodian_id FROM herb_batches WHERE batch_id = %s", (self.batch_id,))["current_custodian_id"], self.transporter_id)
        self.assertEqual(
            self._db_one(
                "SELECT COUNT(*) AS cnt FROM blockchain_transactions WHERE entity_type = 'custody_transfer' AND entity_id = %s",
                (tid2,),
            )["cnt"],
            0,
        )

    def test_07_collection_hash_compatibility_and_suspended_session_revocation(self) -> None:
        # Collection v1.1 hash remains valid after custody operations
        b_row = self._db_one("SELECT * FROM herb_batches WHERE batch_id = %s", (self.batch_id,))
        c_row = self._db_one("SELECT * FROM collection_records WHERE batch_id = %s", (self.batch_id,))
        ok, _, _ = verify_persisted_collection_hash(
            batch_row=b_row,
            collection_row=c_row,
            botanical_name=self.herb["botanical_name"],
            event_uuid="11111111-1111-4111-8111-111111111111",
        )
        self.assertTrue(ok)

        # Mid-session suspended user is immediately blocked from /custody/transfers
        c = self.app.test_client()
        self._login(c, f"{TEST_PREFIX}transporter_a@auratrace.test")
        self.assertEqual(c.get("/custody/transfers").status_code, 200)

        self._db_exec("UPDATE users SET is_active = 0, session_version = session_version + 1 WHERE user_id = %s", (self.transporter_id,))
        revoked = c.get("/custody/transfers", follow_redirects=False)
        self.assertEqual(revoked.status_code, 302)
        self.assertIn("/login", revoked.location)


if __name__ == "__main__":
    unittest.main()
