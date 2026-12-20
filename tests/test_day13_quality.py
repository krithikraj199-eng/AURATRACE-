"""Day 13 automated tests for laboratory quality inspection, contamination gating, concurrency, and hashing."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from io import BytesIO
import re
import unittest
from unittest.mock import patch

from PIL import Image
from werkzeug.datastructures import FileStorage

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
    QUALITY_EVENT_TYPE,
    hash_collection_event,
    verify_persisted_collection_hash,
    verify_persisted_processing_hash,
    verify_persisted_quality_hash,
    verify_persisted_transfer_hash,
)
from app.services.processing_service import record_botanical_processing
from app.services.quality_service import (
    list_qa_pending_queue,
    record_quality_inspection,
)
from app.services.upload_security import get_uploads_root, resolve_safe_photo_path

TEST_PREFIX = "test_day13_"
TEST_PASSWORD = "Quality!Strong2026"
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
    img = Image.new("RGB", (64, 64), color=(28, 78, 52))
    exif = Image.Exif()
    exif[0x010F] = "TestLabCamera"
    exif[0x0131] = "PrivateLabGPS"
    buf = BytesIO()
    img.save(buf, format="JPEG", exif=exif.tobytes(), quality=90)
    return buf.getvalue()


def _make_valid_pdf_bytes(title: str = "COA Report") -> bytes:
    """Build a minimal valid PDF 1.4 byte payload with %PDF- header and %%EOF footer."""
    body = (
        "%PDF-1.4\n"
        "1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"
        "2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n"
        f"3 0 obj\n<< /Type /Page /Parent 2 0 R /Title ({title}) >>\nendobj\n"
        "%%EOF\n"
    )
    return body.encode("ascii")


def _cleanup_test_day13_data() -> None:
    cert_rows = fetch_all(
        "SELECT qr.certificate_path FROM quality_reports qr "
        "JOIN herb_batches hb ON hb.batch_id = qr.batch_id "
        "JOIN users u ON u.user_id = hb.collector_id "
        "WHERE u.email LIKE %s AND qr.certificate_path IS NOT NULL",
        (f"{TEST_PREFIX}%",),
    )
    for row in cert_rows:
        p = resolve_safe_photo_path(row.get("certificate_path"))
        if p is not None and p.exists():
            p.unlink(missing_ok=True)

    proc_rows = fetch_all(
        "SELECT pr.photo_path FROM processing_records pr "
        "JOIN herb_batches hb ON hb.batch_id = pr.batch_id "
        "JOIN users u ON u.user_id = hb.collector_id "
        "WHERE u.email LIKE %s AND pr.photo_path IS NOT NULL",
        (f"{TEST_PREFIX}%",),
    )
    for row in proc_rows:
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
        "DELETE qr FROM quality_reports qr "
        "JOIN herb_batches hb ON hb.batch_id = qr.batch_id "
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


class Day13QualityInspectionTestCase(unittest.TestCase):
    """Verify Day 13 QA queue, pass/fail validation, uploads, concurrency, hashing, and manufacturer gating."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.app = create_isolated_test_app()
        cls.app.config["PROPAGATE_EXCEPTIONS"] = False
        with cls.app.app_context():
            seed_botanical_catalog()

    @classmethod
    def tearDownClass(cls) -> None:
        cleanup_isolated_test_app(cls.app)

    def setUp(self) -> None:
        login_rate_limiter.clear_all()
        with self.app.app_context():
            _cleanup_test_day13_data()
            self.users = self._create_stakeholders()
            self.herb = fetch_one(
                "SELECT herb_id, herb_name, botanical_name FROM herbs WHERE is_active = 1 ORDER BY herb_id ASC LIMIT 1"
            )
            self.assertIsNotNone(self.herb)
            self.herb_id = int(self.herb["herb_id"])
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        with self.app.app_context():
            _cleanup_test_day13_data()

    def _create_stakeholders(self) -> dict[str, int]:
        specs = [
            ("farmer", "farmer_collector", "approved", True),
            ("transporter", "transporter", "approved", True),
            ("processor", "processor", "approved", True),
            ("inspector", "quality_inspector", "approved", True),
            ("inspector2", "quality_inspector", "approved", True),
            ("pending_inspector", "quality_inspector", "pending", True),
            ("suspended_inspector", "quality_inspector", "approved", False),
            ("manufacturer", "manufacturer", "approved", True),
            ("admin", "administrator", "approved", True),
        ]
        ids: dict[str, int] = {}
        for key, role, approval, is_active in specs:
            ids[key] = create_user(
                full_name=f"Day13 {key.title()}",
                email=f"{TEST_PREFIX}{key}@auratrace.test",
                plain_password=TEST_PASSWORD,
                role=role,
                organization_name=f"Org {key}",
                approval_status=approval,
                is_active=is_active,
            )
        return ids

    def _login(self, client, role_key: str, *, expect_redirect: bool = True) -> None:
        page = client.get("/login")
        csrf = _extract_csrf(page.data)
        resp = client.post(
            "/login",
            data={
                "csrf_token": csrf,
                "email": f"{TEST_PREFIX}{role_key}@auratrace.test",
                "password": TEST_PASSWORD,
            },
            follow_redirects=False,
        )
        if expect_redirect:
            self.assertEqual(resp.status_code, 302)

    def _create_collected_batch(
        self,
        suffix: str,
        qty: Decimal = Decimal("50.000"),
    ) -> dict[str, object]:
        batch_code = f"AT-D13-{suffix}"
        now_utc = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
        harvest_at = now_utc - timedelta(hours=10)
        batch_id = create_herb_batch(
            batch_code=batch_code,
            herb_id=self.herb_id,
            collector_id=self.users["farmer"],
            original_quantity=qty,
            unit="kg",
            batch_status="collected",
        )
        event_uuid = f"col-d13-{suffix}"
        _, col_hash = hash_collection_event(
            event_uuid=event_uuid,
            batch_code=batch_code,
            botanical_id=self.herb_id,
            botanical_name=self.herb["botanical_name"],
            collector_id=self.users["farmer"],
            collection_type="wild_harvested",
            collection_timestamp=harvest_at,
            quantity=qty,
            unit="kg",
            latitude=Decimal("11.3410000"),
            longitude=Decimal("77.7172000"),
            location_capture_method="manual",
            collection_region="Erode Farm Cluster, Tamil Nadu",
            schema_version="1.1",
        )
        cr_id = create_collection_record(
            batch_id=batch_id,
            collector_id=self.users["farmer"],
            collection_type="wild_harvested",
            collection_date=harvest_at,
            collection_quantity=qty,
            latitude=Decimal("11.3410000"),
            longitude=Decimal("77.7172000"),
            location_capture_method="manual",
            collection_region="Erode Farm Cluster, Tamil Nadu",
            unit="kg",
            record_hash=col_hash,
        )
        execute_statement(
            "UPDATE collection_records SET hash_schema_version = '1.1' WHERE collection_id = %s",
            (cr_id,),
        )
        return {
            "batch_id": batch_id,
            "batch_code": batch_code,
            "harvest_at": harvest_at,
            "col_event_uuid": event_uuid,
        }

    def _create_processed_qa_pending_batch(
        self,
        suffix: str,
        orig_qty: Decimal = Decimal("50.000"),
        out_qty: Decimal = Decimal("35.000"),
    ) -> dict[str, object]:
        info = self._create_collected_batch(suffix, qty=orig_qty)
        batch_id = int(info["batch_id"])
        harvest_at = info["harvest_at"]

        t1_res, t1_errs, t1_code = initiate_custody_transfer(
            self.users["farmer"],
            "farmer_collector",
            {
                "batch_id": str(batch_id),
                "to_user_id": str(self.users["transporter"]),
                "transport_vehicle": "TN-33-D13-01",
                "handover_region": "Erode Collection Hub",
                "location_capture_method": "manual",
            },
        )
        self.assertEqual(t1_code, 201, msg=f"T1 errors: {t1_errs}")
        _, a1_errs, a1_code = accept_custody_transfer(
            int(t1_res["transfer_id"]),
            self.users["transporter"],
            "transporter",
            "Loaded safely",
        )
        self.assertEqual(a1_code, 200, msg=f"A1 errors: {a1_errs}")

        t2_res, t2_errs, t2_code = initiate_custody_transfer(
            self.users["transporter"],
            "transporter",
            {
                "batch_id": str(batch_id),
                "to_user_id": str(self.users["processor"]),
                "transport_vehicle": "TN-33-D13-01",
                "handover_region": "Coimbatore Processing Unit",
                "location_capture_method": "manual",
            },
        )
        self.assertEqual(t2_code, 201, msg=f"T2 errors: {t2_errs}")
        _, a2_errs, a2_code = accept_custody_transfer(
            int(t2_res["transfer_id"]),
            self.users["processor"],
            "processor",
            "Received at processing unit",
        )
        self.assertEqual(a2_code, 200, msg=f"A2 errors: {a2_errs}")

        now_utc = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
        proc_start = now_utc + timedelta(seconds=1)
        proc_at = now_utc + timedelta(seconds=2)
        proc_res, proc_errs, proc_code = record_botanical_processing(
            self.users["processor"],
            {
                "batch_id": str(batch_id),
                "process_type": "drying",
                "facility_location": "Coimbatore Cleanroom Drying Line 1",
                "started_at": proc_start.strftime("%Y-%m-%dT%H:%M:%S"),
                "processed_at": proc_at.strftime("%Y-%m-%dT%H:%M:%S"),
                "output_quantity": str(out_qty),
                "temperature_c": "45.00",
                "moisture_after_pct": "8.40",
                "equipment_notes": "Controlled shade drying completed.",
                "processing_confirmed": "1",
            },
        )
        self.assertEqual(proc_code, 201, msg=f"Processing errors: {proc_errs}")
        info["processing_id"] = proc_res["processing_id"]
        info["processed_at"] = proc_at
        return info

    def _valid_qa_form(
        self,
        batch_id: int,
        tested_at: datetime,
        verdict: str = "passed",
        pesticide: str = "1",
        microbial: str = "1",
        visual: str = "1",
        foreign_matter: str = "0.25",
        remarks: str = "Certificate verified and all contaminant checks passed.",
    ) -> dict[str, str]:
        return {
            "batch_id": str(batch_id),
            "laboratory_name": "TN Botanical Analytical Lab, Coimbatore",
            "specification_reference": "API Monograph / Facility QA-SOP-13 v1.0",
            "acceptance_criteria": "COA verification against batch purity specs; pesticide/microbial/visual screening required clean",
            "tested_at": tested_at.strftime("%Y-%m-%dT%H:%M:%S"),
            "moisture_pct": "8.20",
            "ash_content_pct": "5.40",
            "heavy_metals_ppm": "0.180",
            "foreign_matter_pct": foreign_matter,
            "pesticide_residue_pass": pesticide,
            "microbial_pass": microbial,
            "visual_adulteration_pass": visual,
            "overall_status": verdict,
            "remarks": remarks,
            "qa_confirmed": "1",
        }

    def _pdf_storage(self, label: str = "coa.pdf") -> FileStorage:
        return FileStorage(
            stream=BytesIO(_make_valid_pdf_bytes(label)),
            filename=label,
            content_type="application/pdf",
        )

    def test_01_access_controls_and_account_gating(self) -> None:
        for path in ("/quality/queue", "/quality/reports", "/quality/reports/new"):
            resp = self.client.get(path, follow_redirects=False)
            self.assertEqual(resp.status_code, 302)
            self.assertIn("/login", resp.headers["Location"])

        for role_key in ("farmer", "transporter", "processor", "manufacturer"):
            c = self.app.test_client()
            self._login(c, role_key)
            for path in ("/quality/queue", "/quality/reports/new"):
                resp = c.get(path)
                self.assertEqual(resp.status_code, 403, msg=f"{role_key} allowed on {path}")

        # Pending & suspended inspectors cannot login or access QA routes
        for bad_key in ("pending_inspector", "suspended_inspector"):
            c = self.app.test_client()
            self._login(c, bad_key, expect_redirect=False)
            self.assertEqual(c.get("/quality/queue", follow_redirects=False).status_code, 302)
            with self.app.app_context():
                _, _, svc_code = record_quality_inspection(
                    self.users[bad_key],
                    {
                        "batch_id": "1",
                        "laboratory_name": "Lab",
                        "specification_reference": "API QA-SOP-13 v1.0",
                        "acceptance_criteria": "Documented COA clean",
                        "tested_at": datetime.now(timezone.utc).replace(tzinfo=None).strftime("%Y-%m-%dT%H:%M:%S"),
                        "moisture_pct": "8.0",
                        "ash_content_pct": "5.0",
                        "heavy_metals_ppm": "0.1",
                        "pesticide_residue_pass": "1",
                        "microbial_pass": "1",
                        "visual_adulteration_pass": "1",
                        "overall_status": "passed",
                        "qa_confirmed": "1",
                    },
                    cert_file=self._pdf_storage("bad_actor.pdf"),
                )
            self.assertEqual(svc_code, 403)

        # Mid-session revocation immediately invalidates logged-in session
        c2 = self.app.test_client()
        self._login(c2, "inspector2")
        self.assertEqual(c2.get("/quality/queue").status_code, 200)
        with self.app.app_context():
            execute_statement(
                "UPDATE users SET is_active = 0, session_version = session_version + 1 WHERE user_id = %s",
                (self.users["inspector2"],),
            )
        revoked = c2.get("/quality/queue", follow_redirects=False)
        self.assertEqual(revoked.status_code, 302)
        self.assertIn("/login", revoked.headers["Location"])

        # Admin has strictly read-only oversight access (reports monitor, not operational QA queue/submission)
        adm = self.app.test_client()
        self._login(adm, "admin")
        self.assertEqual(adm.get("/quality/queue").status_code, 403)
        self.assertEqual(adm.get("/quality/reports").status_code, 200)
        self.assertEqual(adm.get("/quality/reports/new").status_code, 403)
        admin_dash = adm.get("/dashboard/admin")
        self.assertEqual(admin_dash.status_code, 200)
        self.assertIn(b"Laboratory Quality Inspection Monitor", admin_dash.data)
        self.assertNotIn(b"/approve", admin_dash.data)
        self.assertNotIn(b"/reject", admin_dash.data)

    def test_02_queue_eligibility_excludes_unprocessed_and_intransit(self) -> None:
        with self.app.app_context():
            collected = self._create_collected_batch("COL-ONLY")
            qa_ready = self._create_processed_qa_pending_batch("QA-READY")

            in_transit = self._create_collected_batch("IN-TRANSIT")
            initiate_custody_transfer(
                self.users["farmer"],
                "farmer_collector",
                {
                    "batch_id": str(in_transit["batch_id"]),
                    "to_user_id": str(self.users["transporter"]),
                    "transport_vehicle": "TN-33-D13-02",
                    "handover_region": "Loading Bay",
                    "location_capture_method": "manual",
                },
            )

            unprocessed_qa = self._create_collected_batch("NO-PROC")
            execute_statement(
                "UPDATE herb_batches SET batch_status = 'qa_pending' WHERE batch_id = %s",
                (unprocessed_qa["batch_id"],),
            )

            queue_codes = {b["batch_code"] for b in list_qa_pending_queue()["batches"]}
            self.assertIn(qa_ready["batch_code"], queue_codes)
            self.assertNotIn(collected["batch_code"], queue_codes)
            self.assertNotIn(in_transit["batch_code"], queue_codes)
            self.assertNotIn(unprocessed_qa["batch_code"], queue_codes)

            now_dt = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
            _, errs, code = record_quality_inspection(
                self.users["inspector"],
                self._valid_qa_form(int(collected["batch_id"]), now_dt),
                cert_file=self._pdf_storage("col_only.pdf"),
            )
            self.assertEqual(code, 409)
            self.assertTrue(any("qa_pending" in e.lower() for e in errs))

            _, errs_np, code_np = record_quality_inspection(
                self.users["inspector"],
                self._valid_qa_form(int(unprocessed_qa["batch_id"]), now_dt),
                cert_file=self._pdf_storage("no_proc.pdf"),
            )
            self.assertEqual(code_np, 409)
            self.assertTrue(any("botanical processing" in e.lower() for e in errs_np))

    def test_03_valid_passed_inspection_pdf_cert_unlocks_manufacturer_and_hashes(self) -> None:
        with self.app.app_context():
            info = self._create_processed_qa_pending_batch("PASS-PDF")
        batch_id = int(info["batch_id"])
        batch_code = str(info["batch_code"])
        tested_at = info["processed_at"] + timedelta(seconds=5)

        insp_c = self.app.test_client()
        self._login(insp_c, "inspector")
        get_new = insp_c.get(f"/quality/reports/new?batch_code={batch_code}")
        self.assertEqual(get_new.status_code, 200)
        csrf = _extract_csrf(get_new.data)
        sub_token = _extract_sub_token(get_new.data)

        pdf_bytes = _make_valid_pdf_bytes(batch_code)
        form = self._valid_qa_form(batch_id, tested_at, verdict="passed", foreign_matter="")
        form["csrf_token"] = csrf
        form["submission_token"] = sub_token
        form["certificate_file"] = (BytesIO(pdf_bytes), "lab_coa.pdf", "application/pdf")

        post_resp = insp_c.post(
            "/quality/reports/new",
            data=form,
            content_type="multipart/form-data",
            follow_redirects=False,
        )
        self.assertEqual(post_resp.status_code, 302)
        self.assertIn("/quality/reports/", post_resp.headers["Location"])

        with self.app.app_context():
            report_row = fetch_one("SELECT * FROM quality_reports WHERE batch_id = %s", (batch_id,))
            self.assertIsNotNone(report_row)
            self.assertEqual(report_row["overall_status"], "passed")
            self.assertIsNone(report_row["foreign_matter_pct"])
            self.assertTrue(report_row["certificate_path"].startswith("certificates/"))
            self.assertEqual(len(report_row["certificate_sha256"]), 64)
            self.assertEqual(report_row["hash_schema_version"], "1.1")
            self.assertEqual(len(report_row["record_hash"]), 64)

            batch_row = fetch_one("SELECT * FROM herb_batches WHERE batch_id = %s", (batch_id,))
            self.assertEqual(batch_row["batch_status"], "qa_passed")
            self.assertEqual(Decimal(str(batch_row["original_quantity"])), Decimal("50.000"))
            self.assertEqual(Decimal(str(batch_row["processed_quantity"])), Decimal("35.000"))
            self.assertEqual(Decimal(str(batch_row["remaining_quantity"])), Decimal("35.000"))
            self.assertEqual(int(batch_row["current_custodian_id"]), self.users["processor"])

            btx = fetch_one(
                "SELECT * FROM blockchain_transactions WHERE entity_type = 'quality_report' AND entity_id = %s",
                (report_row["report_id"],),
            )
            self.assertIsNotNone(btx)
            self.assertEqual(btx["event_type"], QUALITY_EVENT_TYPE)
            self.assertEqual(btx["tx_status"], "pending")
            self.assertIsNone(btx["tx_hash"])
            self.assertEqual(btx["data_hash"], report_row["record_hash"])

            audit = fetch_one(
                "SELECT * FROM audit_logs WHERE entity_type = 'quality_report' AND entity_id = %s",
                (str(report_row["report_id"]),),
            )
            self.assertEqual(audit["action"], "QUALITY_REPORT_PASSED")

            col_row = fetch_one("SELECT * FROM collection_records WHERE batch_id = %s", (batch_id,))
            self.assertTrue(
                verify_persisted_collection_hash(
                    batch_row=batch_row,
                    collection_row=col_row,
                    botanical_name=self.herb["botanical_name"],
                    event_uuid=str(info["col_event_uuid"]),
                )[0]
            )
            proc_row = fetch_one("SELECT * FROM processing_records WHERE batch_id = %s", (batch_id,))
            self.assertTrue(verify_persisted_processing_hash(batch_code=batch_code, processing_row=proc_row)[0])
            for tr in fetch_all("SELECT * FROM custody_transfers WHERE batch_id = %s", (batch_id,)):
                self.assertTrue(verify_persisted_transfer_hash(batch_code=batch_code, transfer_row=tr)[0])
            self.assertTrue(verify_persisted_quality_hash(batch_code=batch_code, report_row=report_row)[0])

            tampered = dict(report_row)
            tampered["moisture_pct"] = Decimal("14.50")
            self.assertFalse(verify_persisted_quality_hash(batch_code=batch_code, report_row=tampered)[0])

        # Detail view and secure certificate download with attachment delivery + X-Content-Type-Options: nosniff
        detail_resp = insp_c.get(f"/quality/reports/{report_row['report_id']}")
        self.assertEqual(detail_resp.status_code, 200)
        self.assertIn(b"Verified Match (v1.1)", detail_resp.data)

        cert_resp = insp_c.get(f"/quality/reports/{report_row['report_id']}/certificate")
        self.assertEqual(cert_resp.status_code, 200)
        self.assertEqual(cert_resp.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertIn("attachment", cert_resp.headers.get("Content-Disposition", "").lower())
        self.assertTrue(cert_resp.data.startswith(b"%PDF-"))
        cert_resp.close()

        # Manufacturer dashboard strictly shows qa_passed batch (35.000 kg + QA report code)
        mfg_c = self.app.test_client()
        self._login(mfg_c, "manufacturer")
        mfg_dash = mfg_c.get("/dashboard/manufacturer")
        self.assertEqual(mfg_dash.status_code, 200)
        self.assertIn(batch_code.encode(), mfg_dash.data)
        self.assertIn(b"35.000 kg", mfg_dash.data)
        self.assertIn(report_row["report_code"].encode(), mfg_dash.data)

        # Farmer timeline shows Quality Inspection Passed
        farm_c = self.app.test_client()
        self._login(farm_c, "farmer")
        timeline_resp = farm_c.get(f"/farmer/batches/{batch_code}")
        self.assertEqual(timeline_resp.status_code, 200)
        self.assertIn(b"Quality Inspection Passed", timeline_resp.data)

    def test_04_failed_inspection_blocks_manufacturer_and_requires_remarks(self) -> None:
        with self.app.app_context():
            info = self._create_processed_qa_pending_batch("FAIL-GATE")
            batch_id = int(info["batch_id"])
            batch_code = str(info["batch_code"])
            tested_at = info["processed_at"] + timedelta(seconds=5)

            bad_form = self._valid_qa_form(
                batch_id,
                tested_at,
                verdict="failed",
                pesticide="0",
                remarks="no",
            )
            _, errs, code = record_quality_inspection(self.users["inspector"], bad_form)
            self.assertEqual(code, 400)
            self.assertTrue(any("remark" in e.lower() for e in errs))

            contradictory = self._valid_qa_form(
                batch_id,
                tested_at,
                verdict="passed",
                microbial="0",
                remarks="Force pass despite microbial failure",
            )
            _, errs2, code2 = record_quality_inspection(self.users["inspector"], contradictory)
            self.assertEqual(code2, 400)
            self.assertTrue(any("cannot issue passed" in e.lower() for e in errs2))

            valid_fail = self._valid_qa_form(
                batch_id,
                tested_at,
                verdict="failed",
                pesticide="0",
                remarks="Organophosphate residue detected during GC-MS screening.",
            )
            res, errs3, code3 = record_quality_inspection(self.users["inspector"], valid_fail)
            self.assertEqual(code3, 201, msg=f"Unexpected fail errors: {errs3}")
            self.assertEqual(res["overall_status"], "failed")

            batch_row = fetch_one("SELECT batch_status, remaining_quantity FROM herb_batches WHERE batch_id = %s", (batch_id,))
            self.assertEqual(batch_row["batch_status"], "qa_failed")
            self.assertEqual(Decimal(str(batch_row["remaining_quantity"])), Decimal("35.000"))

            _, dup_errs, dup_code = record_quality_inspection(self.users["inspector"], valid_fail)
            self.assertEqual(dup_code, 409)
            self.assertTrue(any("qa_failed" in e.lower() or "finalized" in e.lower() for e in dup_errs))

        mfg_c = self.app.test_client()
        self._login(mfg_c, "manufacturer")
        mfg_dash = mfg_c.get("/dashboard/manufacturer")
        self.assertNotIn(batch_code.encode(), mfg_dash.data)

        farm_c = self.app.test_client()
        self._login(farm_c, "farmer")
        tl = farm_c.get(f"/farmer/batches/{batch_code}")
        self.assertEqual(tl.status_code, 200)
        self.assertIn(b"Quality Inspection Failed", tl.data)

    def test_05_validation_bounds_timestamps_and_uploads(self) -> None:
        with self.app.app_context():
            info = self._create_processed_qa_pending_batch("VALID-RULES")
            batch_id = int(info["batch_id"])
            good_time = info["processed_at"] + timedelta(seconds=5)

            before_form = self._valid_qa_form(batch_id, info["processed_at"] - timedelta(minutes=15))
            _, errs, code = record_quality_inspection(
                self.users["inspector"],
                before_form,
                cert_file=self._pdf_storage("before_proc.pdf"),
            )
            self.assertEqual(code, 400)
            self.assertTrue(any("cannot precede processing completion" in e.lower() for e in errs))

            future_form = self._valid_qa_form(batch_id, datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=1))
            _, errs_f, code_f = record_quality_inspection(self.users["inspector"], future_form)
            self.assertEqual(code_f, 400)
            self.assertTrue(any("future" in e.lower() for e in errs_f))

            for field, val in [
                ("moisture_pct", "NaN"),
                ("moisture_pct", "105.00"),
                ("ash_content_pct", "-1.00"),
                ("heavy_metals_ppm", "-0.010"),
                ("foreign_matter_pct", "Infinity"),
            ]:
                bad_num = self._valid_qa_form(batch_id, good_time)
                bad_num[field] = val
                _, _, n_code = record_quality_inspection(self.users["inspector"], bad_num)
                self.assertEqual(n_code, 400, msg=f"Failed to reject {field}={val}")

        insp_c = self.app.test_client()
        self._login(insp_c, "inspector")
        no_csrf = insp_c.post("/quality/reports/new", data=self._valid_qa_form(batch_id, good_time))
        self.assertEqual(no_csrf.status_code, 400)

        before_files = set((get_uploads_root() / "certificates").glob("*")) if (get_uploads_root() / "certificates").exists() else set()
        get_new = insp_c.get("/quality/reports/new")
        fake_pdf = self._valid_qa_form(batch_id, good_time)
        fake_pdf["csrf_token"] = _extract_csrf(get_new.data)
        fake_pdf["submission_token"] = _extract_sub_token(get_new.data)
        fake_pdf["certificate_file"] = (BytesIO(b"MZ_FAKE_EXECUTABLE"), "malware.pdf", "application/pdf")
        bad_up = insp_c.post("/quality/reports/new", data=fake_pdf, content_type="multipart/form-data")
        self.assertEqual(bad_up.status_code, 400)
        self.assertIn(b"not a valid readable", bad_up.data)
        after_files = set((get_uploads_root() / "certificates").glob("*")) if (get_uploads_root() / "certificates").exists() else set()
        self.assertEqual(before_files, after_files)

        # Truncated %PDF- without %%EOF and active /JavaScript PDF rejected cleanly
        get_new_trunc = insp_c.get("/quality/reports/new")
        trunc_pdf = self._valid_qa_form(batch_id, good_time)
        trunc_pdf["csrf_token"] = _extract_csrf(get_new_trunc.data)
        trunc_pdf["submission_token"] = _extract_sub_token(get_new_trunc.data)
        trunc_pdf["certificate_file"] = (BytesIO(b"%PDF-1.4\n1 0 obj\n"), "truncated.pdf", "application/pdf")
        trunc_up = insp_c.post("/quality/reports/new", data=trunc_pdf, content_type="multipart/form-data")
        self.assertEqual(trunc_up.status_code, 400)
        self.assertIn(b"corrupted or truncated", trunc_up.data)
        self.assertEqual(before_files, set((get_uploads_root() / "certificates").glob("*")) if (get_uploads_root() / "certificates").exists() else set())

        get_new_js = insp_c.get("/quality/reports/new")
        js_pdf_bytes = _make_valid_pdf_bytes(batch_id).replace(b"%%EOF", b"/OpenAction << /S /JavaScript /JS (app.alert(1)) >>\n%%EOF")
        js_pdf = self._valid_qa_form(batch_id, good_time)
        js_pdf["csrf_token"] = _extract_csrf(get_new_js.data)
        js_pdf["submission_token"] = _extract_sub_token(get_new_js.data)
        js_pdf["certificate_file"] = (BytesIO(js_pdf_bytes), "active_js.pdf", "application/pdf")
        js_up = insp_c.post("/quality/reports/new", data=js_pdf, content_type="multipart/form-data")
        self.assertEqual(js_up.status_code, 400)
        self.assertIn(b"disallowed active scripts", js_up.data)
        self.assertEqual(before_files, set((get_uploads_root() / "certificates").glob("*")) if (get_uploads_root() / "certificates").exists() else set())

        # Passed verdict without supporting certificate blocked
        _, no_cert_errs, no_cert_code = record_quality_inspection(
            self.users["inspector"],
            self._valid_qa_form(batch_id, good_time, verdict="passed"),
            cert_file=None,
        )
        self.assertEqual(no_cert_code, 400)
        self.assertTrue(any("certificate" in e.lower() for e in no_cert_errs))

        get_new2 = insp_c.get("/quality/reports/new")
        form_img = self._valid_qa_form(batch_id, good_time)
        form_img["csrf_token"] = _extract_csrf(get_new2.data)
        form_img["submission_token"] = _extract_sub_token(get_new2.data)
        form_img["certificate_file"] = (BytesIO(_make_jpeg_with_exif_bytes()), "lab_microscopy.jpg", "image/jpeg")
        img_resp = insp_c.post(
            "/quality/reports/new",
            data=form_img,
            content_type="multipart/form-data",
            follow_redirects=False,
        )
        self.assertEqual(img_resp.status_code, 302)
        with self.app.app_context():
            rep = fetch_one("SELECT * FROM quality_reports WHERE batch_id = %s", (batch_id,))
            saved_path = resolve_safe_photo_path(rep["certificate_path"])
            with Image.open(saved_path) as clean_img:
                self.assertEqual(len(clean_img.getexif()), 0)

    def test_06_concurrent_inspection_race_and_atomic_rollback(self) -> None:
        with self.app.app_context():
            info = self._create_processed_qa_pending_batch("CONCURRENT")
            batch_id = int(info["batch_id"])
            tested_at = info["processed_at"] + timedelta(seconds=5)
            payload = self._valid_qa_form(batch_id, tested_at, verdict="passed")

        def _submit(inspector_id: int) -> int:
            with self.app.app_context():
                _, _, status = record_quality_inspection(
                    inspector_id,
                    dict(payload),
                    cert_file=self._pdf_storage(f"conc_{inspector_id}.pdf"),
                )
                return status

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(_submit, self.users["inspector"])
            f2 = pool.submit(_submit, self.users["inspector2"])
            statuses = sorted([f1.result(), f2.result()])

        self.assertEqual(statuses, [201, 409])
        with self.app.app_context():
            reports = fetch_all("SELECT * FROM quality_reports WHERE batch_id = %s", (batch_id,))
            self.assertEqual(len(reports), 1)

            rollback_info = self._create_processed_qa_pending_batch("ROLLBACK")
            r_batch_id = int(rollback_info["batch_id"])
            before_files = set((get_uploads_root() / "certificates").glob("*")) if (get_uploads_root() / "certificates").exists() else set()

            fake_storage = FileStorage(
                stream=BytesIO(_make_valid_pdf_bytes("RollbackTest")),
                filename="coa_rollback.pdf",
                content_type="application/pdf",
            )
            with patch("app.services.quality_service._audit_cursor", side_effect=RuntimeError("Simulated audit DB fault")):
                with self.assertRaises(RuntimeError):
                    record_quality_inspection(
                        self.users["inspector"],
                        self._valid_qa_form(r_batch_id, rollback_info["processed_at"] + timedelta(seconds=5)),
                        cert_file=fake_storage,
                    )

            after_files = set((get_uploads_root() / "certificates").glob("*")) if (get_uploads_root() / "certificates").exists() else set()
            self.assertEqual(before_files, after_files)
            self.assertIsNone(fetch_one("SELECT * FROM quality_reports WHERE batch_id = %s", (r_batch_id,)))
            b_row = fetch_one("SELECT batch_status FROM herb_batches WHERE batch_id = %s", (r_batch_id,))
            self.assertEqual(b_row["batch_status"], "qa_pending")


if __name__ == "__main__":
    unittest.main()
