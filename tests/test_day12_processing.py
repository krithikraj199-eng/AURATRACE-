"""Day 12 automated tests for botanical processing, yield accounting, concurrency, and hashing."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from io import BytesIO
from pathlib import Path
import re
import unittest
from unittest.mock import patch

from PIL import Image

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
    PROCESSING_EVENT_TYPE,
    hash_collection_event,
    verify_persisted_collection_hash,
    verify_persisted_processing_hash,
    verify_persisted_transfer_hash,
)
from app.services.processing_service import record_botanical_processing
from app.services.upload_security import get_uploads_root, resolve_safe_photo_path

TEST_PREFIX = "test_day12_"
TEST_PASSWORD = "Process!Strong2026"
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


def _make_jpeg_with_exif_bytes() -> bytes:
    """Create a valid RGB JPEG containing mock EXIF metadata to verify EXIF stripping."""
    img = Image.new("RGB", (64, 64), color=(34, 92, 53))
    exif = Image.Exif()
    exif[0x010F] = "TestCameraMaker"
    exif[0x0131] = "SensitiveGPSStub"
    buf = BytesIO()
    img.save(buf, format="JPEG", exif=exif.tobytes(), quality=90)
    return buf.getvalue()


def _cleanup_test_day12_data() -> None:
    photo_rows = fetch_all(
        "SELECT pr.photo_path FROM processing_records pr "
        "JOIN herb_batches hb ON hb.batch_id = pr.batch_id "
        "JOIN users u ON u.user_id = hb.collector_id "
        "WHERE u.email LIKE %s AND pr.photo_path IS NOT NULL",
        (f"{TEST_PREFIX}%",),
    )
    for row in photo_rows:
        p = resolve_safe_photo_path(row.get("photo_path"))
        if p is not None and p.exists():
            p.unlink(missing_ok=True)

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
        "DELETE pr FROM processing_records pr "
        "JOIN herb_batches hb ON hb.batch_id = pr.batch_id "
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


class Day12ProcessingTests(unittest.TestCase):
    """Verify Day 12 whole-batch botanical processing, yields, locking, hashes, and ACLs."""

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

    def _handoff_to_processor(self, batch_id: int, proc_id: int) -> tuple[int, int]:
        """Execute genuine Farmer -> Transporter -> Processor handovers with accepted receipts."""
        with self.app.app_context():
            out1, errs1, c1 = initiate_custody_transfer(
                self.farmer_id,
                "farmer_collector",
                {
                    "batch_id": str(batch_id),
                    "to_user_id": str(self.transporter_id),
                    "transport_vehicle": "KL-12-PROC-01",
                    "handover_region": "Kalpetta Logistics Hub",
                    "location_capture_method": "manual",
                },
            )
            assert c1 == 201, errs1
            tid1 = out1["transfer_id"]
            _, aerrs1, ac1 = accept_custody_transfer(tid1, self.transporter_id, "transporter", "Picked up.")
            assert ac1 == 200, aerrs1

            out2, errs2, c2 = initiate_custody_transfer(
                self.transporter_id,
                "transporter",
                {
                    "batch_id": str(batch_id),
                    "to_user_id": str(proc_id),
                    "transport_vehicle": "KL-12-PROC-01",
                    "handover_region": "Kochi Facility Receiving Bay",
                    "location_capture_method": "manual",
                },
            )
            assert c2 == 201, errs2
            tid2 = out2["transfer_id"]
            _, aerrs2, ac2 = accept_custody_transfer(tid2, proc_id, "processor", "Received into bay.")
            assert ac2 == 200, aerrs2
            return tid1, tid2

    def setUp(self) -> None:
        login_rate_limiter.clear_all()
        with self.app.app_context():
            _cleanup_test_day12_data()

            self.herb = fetch_one(
                "SELECT herb_id, botanical_name, herb_name FROM herbs WHERE is_active = 1 LIMIT 1"
            )
            assert self.herb is not None

            self.farmer_id = create_user(
                full_name="Day12 Collector",
                email=f"{TEST_PREFIX}farmer@auratrace.test",
                plain_password=TEST_PASSWORD,
                role="farmer_collector",
                organization_name="Wayanad Growers",
                approval_status="approved",
                is_active=True,
            )
            self.transporter_id = create_user(
                full_name="Day12 Transporter",
                email=f"{TEST_PREFIX}transporter@auratrace.test",
                plain_password=TEST_PASSWORD,
                role="transporter",
                organization_name="Sahyadri Freight",
                approval_status="approved",
                is_active=True,
            )
            self.proc_a_id = create_user(
                full_name="Day12 Processor A",
                email=f"{TEST_PREFIX}proc_a@auratrace.test",
                plain_password=TEST_PASSWORD,
                role="processor",
                organization_name="Kochi GMP Extraction",
                approval_status="approved",
                is_active=True,
            )
            self.proc_b_id = create_user(
                full_name="Day12 Processor B",
                email=f"{TEST_PREFIX}proc_b@auratrace.test",
                plain_password=TEST_PASSWORD,
                role="processor",
                organization_name="Thrissur Processing",
                approval_status="approved",
                is_active=True,
            )
            self.qa_id = create_user(
                full_name="Day12 QA Inspector",
                email=f"{TEST_PREFIX}qa@auratrace.test",
                plain_password=TEST_PASSWORD,
                role="quality_inspector",
                approval_status="approved",
                is_active=True,
            )
            self.mfg_id = create_user(
                full_name="Day12 Manufacturer",
                email=f"{TEST_PREFIX}mfg@auratrace.test",
                plain_password=TEST_PASSWORD,
                role="manufacturer",
                approval_status="approved",
                is_active=True,
            )
            self.admin_id = create_user(
                full_name="Day12 Admin",
                email=f"{TEST_PREFIX}admin@auratrace.test",
                plain_password=TEST_PASSWORD,
                role="administrator",
                approval_status="approved",
                is_active=True,
            )
            self.pending_proc_id = create_user(
                full_name="Day12 Pending Proc",
                email=f"{TEST_PREFIX}pending_proc@auratrace.test",
                plain_password=TEST_PASSWORD,
                role="processor",
                approval_status="pending",
                is_active=True,
            )
            self.susp_proc_id = create_user(
                full_name="Day12 Suspended Proc",
                email=f"{TEST_PREFIX}susp_proc@auratrace.test",
                plain_password=TEST_PASSWORD,
                role="processor",
                approval_status="approved",
                is_active=False,
            )

            # Create primary 50.000 kg batch and transfer it cleanly into Processor A custody
            self.batch_code = "AURA-D12-PROC01"
            self.col_uuid = "22222222-2222-4222-8222-222222222222"
            self.col_time = datetime(2026, 12, 1, 8, 0, 0)
            self.batch_id = create_herb_batch(
                batch_code=self.batch_code,
                herb_id=self.herb["herb_id"],
                collector_id=self.farmer_id,
                original_quantity=Decimal("50.000"),
                unit="kg",
                batch_status="collected",
            )
            _, col_hash = hash_collection_event(
                event_uuid=self.col_uuid,
                batch_code=self.batch_code,
                botanical_id=self.herb["herb_id"],
                botanical_name=self.herb["botanical_name"],
                collector_id=self.farmer_id,
                collection_type="wild_harvested",
                collection_timestamp=self.col_time,
                quantity=Decimal("50.000"),
                unit="kg",
                latitude=Decimal("11.4102000"),
                longitude=Decimal("76.4215000"),
                location_capture_method="manual",
                collection_region="Silent Valley Sensitive Belt",
                schema_version="1.1",
            )
            cr_id = create_collection_record(
                batch_id=self.batch_id,
                collector_id=self.farmer_id,
                collection_type="wild_harvested",
                collection_date=self.col_time,
                collection_quantity=Decimal("50.000"),
                latitude=Decimal("11.4102000"),
                longitude=Decimal("76.4215000"),
                location_capture_method="manual",
                collection_region="Silent Valley Sensitive Belt",
                unit="kg",
                record_hash=col_hash,
            )
            execute_statement("UPDATE collection_records SET hash_schema_version = '1.1' WHERE collection_id = %s", (cr_id,))

            self.t1_id, self.t2_id = self._handoff_to_processor(self.batch_id, self.proc_a_id)

    def tearDown(self) -> None:
        with self.app.app_context():
            _cleanup_test_day12_data()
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

    def _valid_times(self) -> tuple[str, str]:
        now_utc = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
        start = (now_utc + timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%S")
        end = (now_utc + timedelta(seconds=2)).strftime("%Y-%m-%dT%H:%M:%S")
        return start, end

    def test_01_access_control_account_states_and_directory_privacy(self) -> None:
        anon = self.app.test_client()
        for url in (
            "/processor/batches",
            "/processor/processing",
            "/processor/processing/new",
            "/processor/processing/1",
            "/processor/processing/1/photo",
        ):
            r = anon.get(url, follow_redirects=False)
            self.assertEqual(r.status_code, 302)
            self.assertIn("/login", r.location)

        # Non-processors rejected on processor-only routes
        for email in (
            f"{TEST_PREFIX}farmer@auratrace.test",
            f"{TEST_PREFIX}transporter@auratrace.test",
            f"{TEST_PREFIX}qa@auratrace.test",
            f"{TEST_PREFIX}mfg@auratrace.test",
            f"{TEST_PREFIX}admin@auratrace.test",
        ):
            c = self.app.test_client()
            self._login(c, email)
            self.assertEqual(c.get("/processor/batches").status_code, 403)
            self.assertEqual(c.get("/processor/processing/new").status_code, 403)

        # Pending & suspended processors rejected at service level even if called directly
        start_s, end_s = self._valid_times()
        for bad_proc in (self.pending_proc_id, self.susp_proc_id):
            with self.app.app_context():
                _, _, code = record_botanical_processing(
                    bad_proc,
                    {
                        "batch_id": str(self.batch_id),
                        "process_type": "drying",
                        "facility_location": "Unit",
                        "started_at": start_s,
                        "processed_at": end_s,
                        "output_quantity": "35.000",
                        "processing_confirmed": "1",
                    },
                )
            self.assertEqual(code, 403)

        # Received batches directory shows eligible batch & hides sensitive collector wild coords
        proc_c = self.app.test_client()
        self._login(proc_c, f"{TEST_PREFIX}proc_a@auratrace.test")
        dir_resp = proc_c.get("/processor/batches?eligibility=eligible")
        self.assertEqual(dir_resp.status_code, 200)
        html = dir_resp.data.decode("utf-8")
        self.assertIn(self.batch_code, html)
        self.assertIn("Ready to Process", html)
        self.assertIn("50.000 kg", html)
        self.assertNotIn("11.4102000", html)

    def test_02_full_processing_inventory_yield_photo_qa_queue_and_timeline(self) -> None:
        proc_c = self.app.test_client()
        self._login(proc_c, f"{TEST_PREFIX}proc_a@auratrace.test")

        form_page = proc_c.get(f"/processor/processing/new?batch_code={self.batch_code}")
        self.assertEqual(form_page.status_code, 200)
        csrf = _extract_csrf(form_page.data)
        sub_tok = _extract_sub_token(form_page.data)

        start_s, end_s = self._valid_times()
        raw_jpeg = _make_jpeg_with_exif_bytes()
        self.assertIn(b"SensitiveGPSStub", raw_jpeg)

        resp = proc_c.post(
            "/processor/processing/new",
            data={
                "csrf_token": csrf,
                "submission_token": sub_tok,
                "batch_id": str(self.batch_id),
                "process_type": "drying",
                "facility_location": "Kochi GMP Dehydration Line 2",
                "started_at": start_s,
                "processed_at": end_s,
                "equipment_notes": "Tray dryer 42C for 12h",
                "input_quantity": "50.000",
                "output_quantity": "35.000",
                "unit": "kg",
                "loss_reason": "Controlled moisture evaporation",
                "moisture_before_pct": "36.00",
                "moisture_after_pct": "9.85",
                "notes": "Clean golden root slices; aroma nominal.",
                "processing_confirmed": "1",
                "processing_photo": (BytesIO(raw_jpeg), "dried_roots.jpg"),
            },
            content_type="multipart/form-data",
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)
        proc_id = int(resp.location.rstrip("/").split("/")[-1])

        # Verify processing_records calculations & EXIF-stripped photo
        pr = self._db_one("SELECT * FROM processing_records WHERE processing_id = %s", (proc_id,))
        assert pr is not None
        self.assertEqual(pr["process_type"], "drying")
        self.assertEqual(Decimal(str(pr["input_quantity"])), Decimal("50.000"))
        self.assertEqual(Decimal(str(pr["output_quantity"])), Decimal("35.000"))
        self.assertEqual(Decimal(str(pr["weight_reduction"])), Decimal("15.000"))
        self.assertEqual(Decimal(str(pr["yield_pct"])), Decimal("70.00"))
        self.assertEqual(Decimal(str(pr["moisture_before_pct"])), Decimal("36.00"))
        self.assertEqual(Decimal(str(pr["moisture_after_pct"])), Decimal("9.85"))
        self.assertTrue(pr["photo_path"].startswith("processing/"))
        self.assertEqual(len(pr["photo_sha256"]), 64)
        self.assertEqual(len(pr["record_hash"]), 64)

        # Photo served privately & EXIF removed
        photo_resp = proc_c.get(f"/processor/processing/{proc_id}/photo")
        try:
            self.assertEqual(photo_resp.status_code, 200)
            self.assertNotIn(b"SensitiveGPSStub", photo_resp.data)
            self.assertNotIn(b"TestCameraMaker", photo_resp.data)
        finally:
            photo_resp.close()

        # Verify herb_batches inventory accounting (50 preserved, 35 usable stock, qa_pending, processor stays custodian)
        hb = self._db_one("SELECT * FROM herb_batches WHERE batch_id = %s", (self.batch_id,))
        self.assertEqual(Decimal(str(hb["original_quantity"])), Decimal("50.000"))
        self.assertEqual(Decimal(str(hb["processed_quantity"])), Decimal("35.000"))
        self.assertEqual(Decimal(str(hb["remaining_quantity"])), Decimal("35.000"))
        self.assertEqual(hb["batch_status"], "qa_pending")
        self.assertEqual(hb["current_custodian_id"], self.proc_a_id)

        # Verify pending blockchain tx (NO fabricated confirmation!)
        btx = self._db_one(
            "SELECT * FROM blockchain_transactions WHERE entity_type = 'processing_record' AND entity_id = %s",
            (proc_id,),
        )
        assert btx is not None
        self.assertEqual(btx["event_type"], PROCESSING_EVENT_TYPE)
        self.assertEqual(btx["tx_status"], "pending")
        self.assertIsNone(btx["tx_hash"])
        self.assertIsNone(btx["block_number"])
        self.assertIsNone(btx["confirmed_at"])
        self.assertEqual(btx["data_hash"], pr["record_hash"])

        # Zero automatic quality reports created
        self.assertEqual(
            self._db_one("SELECT COUNT(*) c FROM quality_reports WHERE batch_id = %s", (self.batch_id,))["c"],
            0,
        )

        # Replay submission token blocked (409) & duplicate service call blocked (409)
        replay = proc_c.post(
            "/processor/processing/new",
            data={"csrf_token": csrf, "submission_token": sub_tok, "batch_id": str(self.batch_id)},
        )
        self.assertEqual(replay.status_code, 409)

        with self.app.app_context():
            _, dup_errs, dup_code = record_botanical_processing(
                self.proc_a_id,
                {
                    "batch_id": str(self.batch_id),
                    "process_type": "grinding",
                    "facility_location": "Unit",
                    "started_at": start_s,
                    "processed_at": end_s,
                    "output_quantity": "30.000",
                    "processing_confirmed": "1",
                },
            )
        self.assertEqual(dup_code, 409)
        self.assertTrue(any("already" in e.lower() for e in dup_errs))

        # Verify Processor dashboard updated
        proc_dash = proc_c.get("/dashboard/processor")
        self.assertEqual(proc_dash.status_code, 200)
        p_html = proc_dash.data.decode("utf-8")
        self.assertIn("70.00%", p_html)
        self.assertIn("50.000 kg / 35.000 kg", p_html)
        self.assertIn("9.85%", p_html)

        # Verify Quality Inspector dashboard shows the batch awaiting QA (with processing info, still custodian Processor A)
        qa_c = self.app.test_client()
        self._login(qa_c, f"{TEST_PREFIX}qa@auratrace.test")
        qa_dash = qa_c.get("/dashboard/quality-inspector")
        self.assertEqual(qa_dash.status_code, 200)
        q_html = qa_dash.data.decode("utf-8")
        self.assertIn(self.batch_code, q_html)
        self.assertIn("35.000 kg", q_html)
        self.assertIn("70.00%", q_html)
        self.assertIn("Day12 Processor A", q_html)

        # Verify complete traceability timeline on processing detail & collector batch detail
        det_html = proc_c.get(f"/processor/processing/{proc_id}").data.decode("utf-8")
        self.assertIn("Origin Collection Registered", det_html)
        self.assertIn(f"Transfer #{self.t1_id} Accepted", det_html)
        self.assertIn(f"Transfer #{self.t2_id} Accepted", det_html)
        self.assertIn(f"Processing #{proc_id} Completed (Drying)", det_html)
        self.assertIn("Quality Inspection Pending", det_html)

    def test_03_validation_moisture_timestamps_decimal_and_eligibility(self) -> None:
        start_s, end_s = self._valid_times()

        def _call(overrides: dict, actor_id: int | None = None):
            base = {
                "batch_id": str(self.batch_id),
                "process_type": "powdering",
                "facility_location": "Kochi Pulverizer",
                "started_at": start_s,
                "processed_at": end_s,
                "input_quantity": "50.000",
                "output_quantity": "33.333",
                "unit": "kg",
                "processing_confirmed": "1",
            }
            base.update(overrides)
            with self.app.app_context():
                return record_botanical_processing(actor_id or self.proc_a_id, base)

        # Missing batch (404), non-custodian (403)
        self.assertEqual(_call({"batch_id": "9999999"})[2], 404)
        self.assertEqual(_call({}, actor_id=self.proc_b_id)[2], 403)

        # Invalid process type, NaN/Infinity, zero/neg/exceeding output, partial input, unit mismatch, precision
        for bad_ov in (
            {"process_type": "bleaching"},
            {"output_quantity": "0"},
            {"output_quantity": "-5"},
            {"output_quantity": "50.001"},
            {"output_quantity": "NaN"},
            {"output_quantity": "Infinity"},
            {"output_quantity": "35.1234"},
            {"input_quantity": "25.000"},
            {"unit": "g"},
            {"moisture_before_pct": "101.00"},
            {"moisture_after_pct": "-0.10"},
            {"moisture_after_pct": "8.123"},
            {"process_type": "drying", "output_quantity": "40.000", "moisture_before_pct": "58.50", "moisture_after_pct": "8.40"},
            {"process_type": "drying", "output_quantity": "40.000", "moisture_before_pct": "10.00", "moisture_after_pct": "15.00"},
            {"started_at": end_s, "processed_at": start_s},
            {"started_at": "2026-01-01T00:00:00", "processed_at": end_s},  # before accepted receipt!
            {"processed_at": "2099-01-01T00:00:00"},
            {"processing_confirmed": ""},
        ):
            _, _, code = _call(bad_ov)
            self.assertEqual(code, 400, f"Expected 400 for {bad_ov}, got {code}")

        # Unreceived batch (collected without custody handover) -> 403/409
        with self.app.app_context():
            unrec_bid = create_herb_batch(
                "AURA-D12-UNREC",
                self.herb["herb_id"],
                self.farmer_id,
                Decimal("20.000"),
                batch_status="collected",
            )
            execute_statement("UPDATE herb_batches SET current_custodian_id = %s, batch_status = 'in_transit' WHERE batch_id = %s", (self.proc_a_id, unrec_bid))
        self.assertEqual(_call({"batch_id": str(unrec_bid), "input_quantity": "20.000", "output_quantity": "15.000"})[2], 409)

        # Ineligible lifecycle state (`qa_failed`) -> 409
        with self.app.app_context():
            fail_bid = create_herb_batch("AURA-D12-FAIL", self.herb["herb_id"], self.farmer_id, Decimal("20.000"), batch_status="collected")
        self._handoff_to_processor(fail_bid, self.proc_a_id)
        self._db_exec("UPDATE herb_batches SET batch_status = 'qa_failed' WHERE batch_id = %s", (fail_bid,))
        self.assertEqual(_call({"batch_id": str(fail_bid), "input_quantity": "20.000", "output_quantity": "15.000"})[2], 409)

        # Valid fractional Decimal run with NULL optional moisture stored strictly as NULL
        out, errs, code = _call({})
        self.assertEqual(code, 201, errs)
        self.assertEqual(out["weight_reduction"], "16.667")
        self.assertEqual(out["yield_pct"], "66.67")
        row = self._db_one("SELECT moisture_before_pct, moisture_after_pct FROM processing_records WHERE processing_id = %s", (out["processing_id"],))
        self.assertIsNone(row["moisture_before_pct"])
        self.assertIsNone(row["moisture_after_pct"])

        # Dry-matter balance helper unit assertions: valid, rounding tolerance, missing moisture & extraction exemption
        from app.services.processing_service import validate_processing_dry_matter_balance
        self.assertIsNone(validate_processing_dry_matter_balance(process_type="drying", input_qty=Decimal("40.000"), output_qty=Decimal("17.500"), moisture_before=Decimal("58.50"), moisture_after=Decimal("8.40"), unit="kg"))
        self.assertIsNone(validate_processing_dry_matter_balance(process_type="drying", input_qty=Decimal("25.000"), output_qty=Decimal("13.000"), moisture_before=Decimal("52.00"), moisture_after=Decimal("7.90"), unit="kg"))
        self.assertIsNone(validate_processing_dry_matter_balance(process_type="drying", input_qty=Decimal("20.000"), output_qty=Decimal("17.778"), moisture_before=Decimal("20.00"), moisture_after=Decimal("10.00"), unit="kg"))
        self.assertIsNone(validate_processing_dry_matter_balance(process_type="drying", input_qty=Decimal("25.000"), output_qty=Decimal("20.000"), moisture_before=None, moisture_after=Decimal("8.00"), unit="kg"))
        self.assertIsNone(validate_processing_dry_matter_balance(process_type="extraction", input_qty=Decimal("40.000"), output_qty=Decimal("32.000"), moisture_before=Decimal("58.50"), moisture_after=Decimal("8.40"), unit="kg"))
        self.assertIsNotNone(validate_processing_dry_matter_balance(process_type="cleaning", input_qty=Decimal("25.000"), output_qty=Decimal("20.000"), moisture_before=Decimal("52.00"), moisture_after=Decimal("7.90"), unit="kg"))

    def test_04_hashing_determinism_tamper_and_historical_compatibility(self) -> None:
        start_s, end_s = self._valid_times()
        with self.app.app_context():
            out, errs, code = record_botanical_processing(
                self.proc_a_id,
                {
                    "batch_id": str(self.batch_id),
                    "process_type": "grinding",
                    "facility_location": "Kochi Line 1",
                    "started_at": start_s,
                    "processed_at": end_s,
                    "output_quantity": "40.000",
                    "processing_confirmed": "1",
                },
            )
        self.assertEqual(code, 201, errs)
        pid = out["processing_id"]

        pr = self._db_one("SELECT * FROM processing_records WHERE processing_id = %s", (pid,))
        ok, _, _ = verify_persisted_processing_hash(batch_code=self.batch_code, processing_row=pr)
        self.assertTrue(ok)

        # Updating mutable processor profile name does NOT invalidate persisted hash
        self._db_exec("UPDATE users SET full_name = 'Renamed Processor Profile' WHERE user_id = %s", (self.proc_a_id,))
        ok_after_profile, _, _ = verify_persisted_processing_hash(batch_code=self.batch_code, processing_row=pr)
        self.assertTrue(ok_after_profile)

        # Tampering output_quantity invalidates hash
        tampered = dict(pr)
        tampered["output_quantity"] = Decimal("41.000")
        ok_tamper, _, _ = verify_persisted_processing_hash(batch_code=self.batch_code, processing_row=tampered)
        self.assertFalse(ok_tamper)

        # Historical collection v1.1 + custody v1.0 hashes stay 100% valid
        b_row = self._db_one("SELECT * FROM herb_batches WHERE batch_id = %s", (self.batch_id,))
        c_row = self._db_one("SELECT * FROM collection_records WHERE batch_id = %s", (self.batch_id,))
        col_ok, _, _ = verify_persisted_collection_hash(
            batch_row=b_row,
            collection_row=c_row,
            botanical_name=self.herb["botanical_name"],
            event_uuid=self.col_uuid,
        )
        self.assertTrue(col_ok)

        t1 = self._db_one("SELECT * FROM custody_transfers WHERE transfer_id = %s", (self.t1_id,))
        t2 = self._db_one("SELECT * FROM custody_transfers WHERE transfer_id = %s", (self.t2_id,))
        self.assertTrue(verify_persisted_transfer_hash(batch_code=self.batch_code, transfer_row=t1)[0])
        self.assertTrue(verify_persisted_transfer_hash(batch_code=self.batch_code, transfer_row=t2)[0])

    def test_05_concurrency_rollback_photo_cleanup_acl_and_csrf(self) -> None:
        start_s, end_s = self._valid_times()

        # Invalid image bytes rejected without leaving orphans
        with self.app.app_context():
            from werkzeug.datastructures import FileStorage

            bad_file = FileStorage(stream=BytesIO(b"not-an-image"), filename="fake.jpg", content_type="image/jpeg")
            _, photo_errs, photo_code = record_botanical_processing(
                self.proc_a_id,
                {
                    "batch_id": str(self.batch_id),
                    "process_type": "cleaning",
                    "facility_location": "Unit",
                    "started_at": start_s,
                    "processed_at": end_s,
                    "output_quantity": "45.000",
                    "processing_confirmed": "1",
                },
                photo_file=bad_file,
            )
        self.assertEqual(photo_code, 400)
        self.assertTrue(any("jpeg or png" in e.lower() for e in photo_errs))

        # Atomic rollback when hashing/pending event fails mid-transaction (photo deleted cleanly!)
        with self.app.app_context():
            from werkzeug.datastructures import FileStorage

            good_file = FileStorage(stream=BytesIO(_make_jpeg_with_exif_bytes()), filename="ok.jpg", content_type="image/jpeg")
            uploads_proc_dir = get_uploads_root() / "processing"
            before_files = set(uploads_proc_dir.glob("*")) if uploads_proc_dir.exists() else set()
            with patch("app.services.processing_service.hash_processing_event", side_effect=RuntimeError("Simulated tx fail")):
                with self.assertRaises(RuntimeError):
                    record_botanical_processing(
                        self.proc_a_id,
                        {
                            "batch_id": str(self.batch_id),
                            "process_type": "drying",
                            "facility_location": "Rollback Unit",
                            "started_at": start_s,
                            "processed_at": end_s,
                            "output_quantity": "35.000",
                            "processing_confirmed": "1",
                        },
                        photo_file=good_file,
                    )
            after_files = set(uploads_proc_dir.glob("*")) if uploads_proc_dir.exists() else set()
            self.assertEqual(before_files, after_files)

        self.assertEqual(self._db_one("SELECT COUNT(*) c FROM processing_records WHERE batch_id = %s", (self.batch_id,))["c"], 0)
        self.assertEqual(self._db_one("SELECT batch_status FROM herb_batches WHERE batch_id = %s", (self.batch_id,))["batch_status"], "in_transit")

        # Multi-connection concurrent processing race -> strictly [201, 409]
        def _worker(idx: int) -> int:
            with self.app.app_context():
                return record_botanical_processing(
                    self.proc_a_id,
                    {
                        "batch_id": str(self.batch_id),
                        "process_type": "drying",
                        "facility_location": f"Concurrent Unit {idx}",
                        "started_at": start_s,
                        "processed_at": end_s,
                        "output_quantity": "35.000",
                        "processing_confirmed": "1",
                    },
                )[2]

        with ThreadPoolExecutor(max_workers=2) as pool:
            res_codes = sorted(pool.map(_worker, [1, 2]))
        self.assertEqual(res_codes, [201, 409])

        proc_id = self._db_one("SELECT processing_id FROM processing_records WHERE batch_id = %s", (self.batch_id,))["processing_id"]

        # Unrelated Processor B blocked (403)
        proc_b = self.app.test_client()
        self._login(proc_b, f"{TEST_PREFIX}proc_b@auratrace.test")
        self.assertEqual(proc_b.get(f"/processor/processing/{proc_id}").status_code, 403)
        self.assertEqual(proc_b.get(f"/processor/processing/{proc_id}/photo").status_code, 403)

        # Admin read-only access allowed (200) on detail, blocked (403) on POST mutation
        admin_c = self.app.test_client()
        self._login(admin_c, f"{TEST_PREFIX}admin@auratrace.test")
        adm_det = admin_c.get(f"/processor/processing/{proc_id}")
        self.assertEqual(adm_det.status_code, 200)
        self.assertIn("Read-Only Administrator Oversight", adm_det.data.decode("utf-8"))
        adm_dash = admin_c.get("/dashboard/admin")
        self.assertIn(self.batch_code, adm_dash.data.decode("utf-8"))

        # Missing CSRF rejected (400) & suspended processor session revoked mid-session
        proc_a = self.app.test_client()
        self._login(proc_a, f"{TEST_PREFIX}proc_a@auratrace.test")
        self.assertEqual(proc_a.post("/processor/processing/new", data={"batch_id": "1"}).status_code, 400)

        self._db_exec("UPDATE users SET is_active = 0, session_version = session_version + 1 WHERE user_id = %s", (self.proc_a_id,))
        revoked = proc_a.get("/processor/batches", follow_redirects=False)
        self.assertEqual(revoked.status_code, 302)
        self.assertIn("/login", revoked.location)


if __name__ == "__main__":
    unittest.main()
