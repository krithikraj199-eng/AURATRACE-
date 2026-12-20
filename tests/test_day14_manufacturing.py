"""Day 14 automated tests for multi-herb manufacturing, Processor->Manufacturer custody, inventory deductions, concurrency, and product hashing."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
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
from app.models import create_collection_record, create_herb_batch, create_user
from app.services.catalog_service import seed_botanical_catalog
from app.services.custody_service import (
    accept_custody_transfer,
    cancel_custody_transfer,
    dispute_custody_transfer,
    initiate_custody_transfer,
)
from app.services.hashing import (
    PRODUCT_EVENT_TYPE,
    PRODUCT_SCHEMA_VERSION,
    hash_collection_event,
    hash_product_event,
    verify_persisted_collection_hash,
    verify_persisted_processing_hash,
    verify_persisted_product_hash,
    verify_persisted_quality_hash,
    verify_persisted_transfer_hash,
)
from app.services.manufacturing_service import (
    record_manufactured_product,
)
from app.services.processing_service import record_botanical_processing
from app.services.quality_service import record_quality_inspection
from app.services.upload_security import get_uploads_root, resolve_safe_photo_path

TEST_PREFIX = "test_day14_"
TEST_PASSWORD = "Mfg!Strong2026"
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
    img = Image.new("RGB", (64, 64), color=(18, 66, 42))
    exif = Image.Exif()
    exif[0x010F] = "MfgCam"
    exif[0x0131] = "SecretMfgLoc"
    buf = BytesIO()
    img.save(buf, format="JPEG", exif=exif.tobytes(), quality=90)
    return buf.getvalue()


def _make_valid_pdf_bytes(title: str = "COA Report") -> bytes:
    return (
        "%PDF-1.4\n"
        "1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"
        "2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n"
        f"3 0 obj\n<< /Type /Page /Parent 2 0 R /Title ({title}) >>\nendobj\n"
        "%%EOF\n"
    ).encode("ascii")


def _cleanup_test_day14_data() -> None:
    prod_rows = fetch_all(
        "SELECT p.photo_path FROM products p "
        "JOIN users u ON u.user_id = p.manufacturer_id "
        "WHERE u.email LIKE %s AND p.photo_path IS NOT NULL",
        (f"{TEST_PREFIX}%",),
    )
    for row in prod_rows:
        p = resolve_safe_photo_path(row.get("photo_path"))
        if p is not None and p.exists():
            p.unlink(missing_ok=True)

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
        "JOIN products p ON p.product_code = bt.batch_code "
        "JOIN users u ON u.user_id = p.manufacturer_id "
        "WHERE u.email LIKE %s",
        (f"{TEST_PREFIX}%",),
    )
    execute_statement(
        "DELETE bt FROM blockchain_transactions bt "
        "JOIN herb_batches hb ON hb.batch_code = bt.batch_code "
        "JOIN users u ON u.user_id = hb.collector_id "
        "WHERE u.email LIKE %s",
        (f"{TEST_PREFIX}%",),
    )
    execute_statement(
        "DELETE pi FROM product_ingredients pi "
        "JOIN products p ON p.product_id = pi.product_id "
        "JOIN users u ON u.user_id = p.manufacturer_id "
        "WHERE u.email LIKE %s",
        (f"{TEST_PREFIX}%",),
    )
    execute_statement(
        "DELETE p FROM products p "
        "JOIN users u ON u.user_id = p.manufacturer_id "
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


class Day14ManufacturingTestCase(unittest.TestCase):
    """Verify Day 14 Processor->Manufacturer custody, inventory deductions, concurrency, and lineage."""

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
            _cleanup_test_day14_data()
            self.users = self._create_stakeholders()
            self.herbs = fetch_all(
                "SELECT herb_id, herb_name, botanical_name FROM herbs WHERE is_active = 1 ORDER BY herb_id ASC LIMIT 3"
            )
            self.assertGreaterEqual(len(self.herbs), 2)
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        with self.app.app_context():
            _cleanup_test_day14_data()

    def _create_stakeholders(self) -> dict[str, int]:
        specs = [
            ("farmer", "farmer_collector", "approved", True),
            ("transporter", "transporter", "approved", True),
            ("processor", "processor", "approved", True),
            ("inspector", "quality_inspector", "approved", True),
            ("mfg_a", "manufacturer", "approved", True),
            ("mfg_b", "manufacturer", "approved", True),
            ("pending_mfg", "manufacturer", "pending", True),
            ("suspended_mfg", "manufacturer", "approved", False),
            ("admin", "administrator", "approved", True),
        ]
        ids: dict[str, int] = {}
        for key, role, approval, is_active in specs:
            ids[key] = create_user(
                full_name=f"Day14 {key.title()}",
                email=f"{TEST_PREFIX}{key}@auratrace.test",
                plain_password=TEST_PASSWORD,
                role=role,
                organization_name=f"Facility {key}",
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

    def _pdf_storage(self, label: str = "coa.pdf") -> FileStorage:
        return FileStorage(
            stream=BytesIO(_make_valid_pdf_bytes(label)),
            filename=label,
            content_type="application/pdf",
        )

    def _build_qa_batch(
        self,
        suffix: str,
        herb_idx: int = 0,
        orig_qty: Decimal = Decimal("50.000"),
        out_qty: Decimal = Decimal("35.000"),
        verdict: str = "passed",
        transfer_to_mfg: str | None = "mfg_a",
    ) -> dict[str, object]:
        herb = self.herbs[herb_idx]
        batch_code = f"AT-D14-{suffix}"
        now_utc = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
        col_at = now_utc - timedelta(hours=10)
        batch_id = create_herb_batch(
            batch_code=batch_code,
            herb_id=int(herb["herb_id"]),
            collector_id=self.users["farmer"],
            original_quantity=orig_qty,
            unit="kg",
            batch_status="collected",
        )
        col_uuid = f"col-d14-{suffix}"
        _, col_hash = hash_collection_event(
            event_uuid=col_uuid,
            batch_code=batch_code,
            botanical_id=int(herb["herb_id"]),
            botanical_name=herb["botanical_name"],
            collector_id=self.users["farmer"],
            collection_type="wild_harvested",
            collection_timestamp=col_at,
            quantity=orig_qty,
            unit="kg",
            latitude=Decimal("11.3410000"),
            longitude=Decimal("77.7172000"),
            location_capture_method="manual",
            collection_region="Erode Collector Cluster, Tamil Nadu",
            schema_version="1.1",
        )
        cr_id = create_collection_record(
            batch_id=batch_id,
            collector_id=self.users["farmer"],
            collection_type="wild_harvested",
            collection_date=col_at,
            collection_quantity=orig_qty,
            latitude=Decimal("11.3410000"),
            longitude=Decimal("77.7172000"),
            location_capture_method="manual",
            collection_region="Erode Collector Cluster, Tamil Nadu",
            unit="kg",
            record_hash=col_hash,
        )
        execute_statement("UPDATE collection_records SET hash_schema_version = '1.1' WHERE collection_id = %s", (cr_id,))

        t1, e1, c1 = initiate_custody_transfer(
            self.users["farmer"],
            "farmer_collector",
            {
                "batch_id": str(batch_id),
                "to_user_id": str(self.users["transporter"]),
                "transport_vehicle": "TN-33-D14-01",
                "handover_region": "Erode Logistics Hub",
                "location_capture_method": "manual",
            },
        )
        self.assertEqual(c1, 201, msg=str(e1))
        accept_custody_transfer(int(t1["transfer_id"]), self.users["transporter"], "transporter", "Picked up.")

        t2, e2, c2 = initiate_custody_transfer(
            self.users["transporter"],
            "transporter",
            {
                "batch_id": str(batch_id),
                "to_user_id": str(self.users["processor"]),
                "transport_vehicle": "TN-33-D14-01",
                "handover_region": "Coimbatore Extraction Park",
                "location_capture_method": "manual",
            },
        )
        self.assertEqual(c2, 201, msg=str(e2))
        accept_custody_transfer(int(t2["transfer_id"]), self.users["processor"], "processor", "Received.")

        p_now = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
        proc_at = p_now + timedelta(seconds=2)
        p_res, p_errs, p_code = record_botanical_processing(
            self.users["processor"],
            {
                "batch_id": str(batch_id),
                "process_type": "drying",
                "facility_location": "Coimbatore Cleanroom Drying Line 1",
                "started_at": (p_now + timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%S"),
                "processed_at": proc_at.strftime("%Y-%m-%dT%H:%M:%S"),
                "output_quantity": str(out_qty),
                "moisture_after_pct": "8.10",
                "processing_confirmed": "1",
            },
        )
        self.assertEqual(p_code, 201, msg=str(p_errs))

        tested_at = proc_at + timedelta(seconds=1)
        if verdict != "uninspected":
            q_res, q_errs, q_code = record_quality_inspection(
                self.users["inspector"],
                {
                    "batch_id": str(batch_id),
                    "laboratory_name": "TN Botanical Analytical Lab",
                    "specification_reference": "API QA-SOP-13 v1.0",
                    "acceptance_criteria": "Verified COA clean across contamination screenings",
                    "tested_at": tested_at.strftime("%Y-%m-%dT%H:%M:%S"),
                    "moisture_pct": "8.10",
                    "ash_content_pct": "5.20",
                    "heavy_metals_ppm": "0.140",
                    "pesticide_residue_pass": "1" if verdict == "passed" else "0",
                    "microbial_pass": "1",
                    "visual_adulteration_pass": "1",
                    "overall_status": verdict,
                    "remarks": "Verified passed COA." if verdict == "passed" else "Pesticide residue detected in plate test.",
                    "qa_confirmed": "1",
                },
                cert_file=self._pdf_storage(f"{suffix}.pdf") if verdict == "passed" else None,
            )
            self.assertEqual(q_code, 201, msg=str(q_errs))
        else:
            q_res = None

        if verdict == "passed" and transfer_to_mfg:
            t3, e3, c3 = initiate_custody_transfer(
                self.users["processor"],
                "processor",
                {
                    "batch_id": str(batch_id),
                    "to_user_id": str(self.users[transfer_to_mfg]),
                    "transport_vehicle": "TN-33-MFG-09",
                    "handover_region": "Coimbatore GMP Intake Dock",
                    "location_capture_method": "manual",
                },
            )
            self.assertEqual(c3, 201, msg=str(e3))
            _, a3_errs, a3_code = accept_custody_transfer(
                int(t3["transfer_id"]),
                self.users[transfer_to_mfg],
                "manufacturer",
                "Verified seals and accepted QA-passed herb lot.",
            )
            self.assertEqual(a3_code, 200, msg=str(a3_errs))

        return {
            "batch_id": batch_id,
            "batch_code": batch_code,
            "herb": herb,
            "col_uuid": col_uuid,
            "processed_at": proc_at,
            "tested_at": tested_at,
            "processing_id": p_res["processing_id"],
            "report_id": q_res["report_id"] if q_res else None,
        }

    def _valid_product_form(
        self,
        *,
        name: str = "Demo Botanical Blend",
        form_type: str = "Powder",
        mfg_dt: datetime | None = None,
        output_qty: str = "14.500",
        output_unit: str = "kg",
        loss: str = "0.500",
    ) -> dict[str, str]:
        dt_val = mfg_dt or (_now_dt := datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0) + timedelta(seconds=10))
        return {
            "product_name": name,
            "formulation_type": form_type,
            "manufactured_at": dt_val.strftime("%Y-%m-%dT%H:%M:%S"),
            "expiry_date": (dt_val.date() + timedelta(days=365)).isoformat(),
            "facility_reference": "Coimbatore Ayurvedic GMP Plant",
            "production_reference": "RUN-DAY14-01",
            "product_description": "Demonstration multi-herb prototype formulation for Day 14 traceability testing.",
            "output_quantity": output_qty,
            "output_unit": output_unit,
            "manufacturing_loss": loss,
            "packaging_info": "Sealed food-grade HDPE drums",
            "formulation_notes": "Prototype demonstration output balance.",
            "mfg_confirmed": "1",
        }

    def test_01_access_controls_and_manufacturer_gating(self) -> None:
        # 1. Anonymous rejected
        for url in ("/manufacturer/ingredients", "/manufacturer/products", "/manufacturer/products/new"):
            r = self.client.get(url, follow_redirects=False)
            self.assertEqual(r.status_code, 302)
            self.assertIn("/login", r.location)

        # 2. Non-manufacturers rejected on manufacturer routes
        for role_key in ("farmer", "transporter", "processor", "inspector"):
            c = self.app.test_client()
            self._login(c, role_key)
            self.assertEqual(c.get("/manufacturer/ingredients").status_code, 403)
            self.assertEqual(c.get("/manufacturer/products/new").status_code, 403)

        # 3 & 4. Pending and suspended manufacturers rejected
        for bad_mfg in ("pending_mfg", "suspended_mfg"):
            c = self.app.test_client()
            self._login(c, bad_mfg, expect_redirect=False)
            self.assertEqual(c.get("/manufacturer/products/new", follow_redirects=False).status_code, 302)
            with self.app.app_context():
                _, _, code = record_manufactured_product(
                    self.users[bad_mfg],
                    self._valid_product_form(),
                    [{"batch_id": "1", "quantity": "1.000", "unit": "kg"}],
                )
            self.assertEqual(code, 403)

        # Mid-session suspension revokes session immediately
        c2 = self.app.test_client()
        self._login(c2, "mfg_b")
        self.assertEqual(c2.get("/manufacturer/ingredients").status_code, 200)
        with self.app.app_context():
            execute_statement(
                "UPDATE users SET is_active = 0, session_version = session_version + 1 WHERE user_id = %s",
                (self.users["mfg_b"],),
            )
        rev = c2.get("/manufacturer/ingredients", follow_redirects=False)
        self.assertEqual(rev.status_code, 302)
        self.assertIn("/login", rev.location)

        # Admin has read-only product oversight and 403 on write routes
        adm = self.app.test_client()
        self._login(adm, "admin")
        self.assertEqual(adm.get("/manufacturer/products").status_code, 200)
        self.assertEqual(adm.get("/manufacturer/products/new").status_code, 403)
        admin_dash = adm.get("/dashboard/admin")
        self.assertEqual(admin_dash.status_code, 200)
        self.assertIn(b"Ayurvedic Manufacturing Monitor", admin_dash.data)

    def test_02_processor_to_manufacturer_custody_workflow(self) -> None:
        with self.app.app_context():
            # Create QA-passed, QA-failed, uninspected, and incomplete-QA batches in processor custody
            b_pass = self._build_qa_batch("CUST-PASS", verdict="passed", transfer_to_mfg=None)
            b_fail = self._build_qa_batch("CUST-FAIL", verdict="failed", transfer_to_mfg=None)
            b_uninsp = self._build_qa_batch("CUST-PEND", verdict="uninspected", transfer_to_mfg=None)

            # 8 & 9. Transfer failed / uninspected batch to manufacturer rejected (409)
            for bad_b in (b_fail, b_uninsp):
                _, errs, code = initiate_custody_transfer(
                    self.users["processor"],
                    "processor",
                    {
                        "batch_id": str(bad_b["batch_id"]),
                        "to_user_id": str(self.users["mfg_a"]),
                        "transport_vehicle": "TN-33-BAD",
                        "handover_region": "Dock",
                        "location_capture_method": "manual",
                    },
                )
                self.assertEqual(code, 409, msg=str(errs))

            # Defective quality report (missing specification & cert) rejected
            b_defective = self._build_qa_batch("CUST-DEF", verdict="uninspected", transfer_to_mfg=None)
            execute_statement(
                """
                INSERT INTO quality_reports (batch_id, inspector_id, report_code, laboratory_name, moisture_pct, ash_content_pct, heavy_metals_ppm, overall_status, tested_at)
                VALUES (%s, %s, 'AT-QA-DEFECTIVE', 'Incomplete Lab', 8.0, 5.0, 0.1, 'passed', NOW())
                """,
                (b_defective["batch_id"], self.users["inspector"]),
            )
            execute_statement(
                "UPDATE herb_batches SET batch_status = 'qa_passed' WHERE batch_id = %s",
                (b_defective["batch_id"],),
            )
            _, def_errs, def_code = initiate_custody_transfer(
                self.users["processor"],
                "processor",
                {
                    "batch_id": str(b_defective["batch_id"]),
                    "to_user_id": str(self.users["mfg_a"]),
                    "transport_vehicle": "TN-33-DEF",
                    "handover_region": "Dock",
                    "location_capture_method": "manual",
                },
            )
            self.assertEqual(def_code, 409)
            self.assertTrue(any("specification" in e.lower() or "fingerprint" in e.lower() or "certificate" in e.lower() for e in def_errs))

            # 5. Valid Processor->Manufacturer initiation keeps custody at processor while initiated
            t_res, t_errs, t_code = initiate_custody_transfer(
                self.users["processor"],
                "processor",
                {
                    "batch_id": str(b_pass["batch_id"]),
                    "to_user_id": str(self.users["mfg_a"]),
                    "transport_vehicle": "TN-33-P2M-10",
                    "handover_region": "Coimbatore GMP Receiving Bay",
                    "location_capture_method": "manual",
                },
            )
            self.assertEqual(t_code, 201, msg=str(t_errs))
            mid_row = fetch_one("SELECT current_custodian_id, batch_status FROM herb_batches WHERE batch_id = %s", (b_pass["batch_id"],))
            self.assertEqual(int(mid_row["current_custodian_id"]), self.users["processor"])
            self.assertEqual(mid_row["batch_status"], "qa_passed")

            # Unheld batch with pending transfer cannot be manufactured before acceptance
            _, early_errs, early_code = record_manufactured_product(
                self.users["mfg_a"],
                self._valid_product_form(output_qty="5.000", loss="0.000"),
                [{"batch_id": str(b_pass["batch_id"]), "quantity": "5.000", "unit": "kg"}],
            )
            self.assertIn(early_code, (403, 409), msg=str(early_errs))

            # Test dispute -> cancel -> re-initiate -> accept flow
            _, d_errs, d_code = dispute_custody_transfer(int(t_res["transfer_id"]), self.users["mfg_a"], "Seal verification pending recheck.")
            self.assertEqual(d_code, 200, msg=str(d_errs))
            _, c_errs, c_code = cancel_custody_transfer(int(t_res["transfer_id"]), self.users["processor"], "Resealing crate prior to dispatch.")
            self.assertEqual(c_code, 200, msg=str(c_errs))

            t_res2, _, t_code2 = initiate_custody_transfer(
                self.users["processor"],
                "processor",
                {
                    "batch_id": str(b_pass["batch_id"]),
                    "to_user_id": str(self.users["mfg_a"]),
                    "transport_vehicle": "TN-33-P2M-11",
                    "handover_region": "Coimbatore GMP Receiving Bay",
                    "location_capture_method": "manual",
                },
            )
            self.assertEqual(t_code2, 201)

            # 6, 7 & 10. Manufacturer accepts: custody shifts, qa_passed preserved, quantities intact
            acc_res, acc_errs, acc_code = accept_custody_transfer(
                int(t_res2["transfer_id"]),
                self.users["mfg_a"],
                "manufacturer",
                "Verified COA and accepted into GMP warehouse.",
            )
            self.assertEqual(acc_code, 200, msg=str(acc_errs))
            self.assertEqual(acc_res["new_batch_status"], "qa_passed")

            final_row = fetch_one("SELECT * FROM herb_batches WHERE batch_id = %s", (b_pass["batch_id"],))
            self.assertEqual(int(final_row["current_custodian_id"]), self.users["mfg_a"])
            self.assertEqual(final_row["batch_status"], "qa_passed")
            self.assertEqual(Decimal(str(final_row["original_quantity"])), Decimal("50.000"))
            self.assertEqual(Decimal(str(final_row["processed_quantity"])), Decimal("35.000"))
            self.assertEqual(Decimal(str(final_row["remaining_quantity"])), Decimal("35.000"))

        # 11. Ingredient inventory shows held ready stock separately from processor-held stock
        mfg_c = self.app.test_client()
        self._login(mfg_c, "mfg_a")
        inv_resp = mfg_c.get("/manufacturer/ingredients?scope=held")
        self.assertEqual(inv_resp.status_code, 200)
        self.assertIn(b_pass["batch_code"].encode(), inv_resp.data)
        self.assertNotIn(b_fail["batch_code"].encode(), inv_resp.data)
        self.assertNotIn(b_uninsp["batch_code"].encode(), inv_resp.data)

    def test_03_single_and_multi_herb_formulation_accounting_and_lineage(self) -> None:
        with self.app.app_context():
            b_ashwa1 = self._build_qa_batch("ASHWA-1", herb_idx=0, orig_qty=Decimal("50.000"), out_qty=Decimal("35.000"))
            b_tulsi = self._build_qa_batch("TULSI-1", herb_idx=1, orig_qty=Decimal("25.000"), out_qty=Decimal("20.000"))
            b_ashwa2 = self._build_qa_batch("ASHWA-2", herb_idx=0, orig_qty=Decimal("30.000"), out_qty=Decimal("25.000"))

        # 12 & 13. Multi-herb HTTP formulation with EXIF-stripped JPEG upload (10 kg + 5 kg -> 14.500 kg + 0.500 loss)
        mfg_c = self.app.test_client()
        self._login(mfg_c, "mfg_a")
        new_page = mfg_c.get("/manufacturer/products/new")
        self.assertEqual(new_page.status_code, 200)
        csrf = _extract_csrf(new_page.data)
        sub_tok = _extract_sub_token(new_page.data)

        mfg_dt = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0) + timedelta(seconds=15)
        post_data = self._valid_product_form(name="Demo Ashwa-Tulsi Churna", form_type="Powder", mfg_dt=mfg_dt, output_qty="14.500", loss="0.500")
        post_data["csrf_token"] = csrf
        post_data["submission_token"] = sub_tok
        post_data["ingredient_batch_id[]"] = [str(b_ashwa1["batch_id"]), str(b_tulsi["batch_id"])]
        post_data["ingredient_quantity[]"] = ["10.000", "5.000"]
        post_data["ingredient_unit[]"] = ["kg", "kg"]
        raw_jpeg = _make_jpeg_with_exif_bytes()
        self.assertIn(b"SecretMfgLoc", raw_jpeg)
        post_data["product_photo"] = (BytesIO(raw_jpeg), "prod_jar.jpg", "image/jpeg")

        post_resp = mfg_c.post(
            "/manufacturer/products/new",
            data=post_data,
            content_type="multipart/form-data",
            follow_redirects=False,
        )
        self.assertEqual(post_resp.status_code, 302)
        self.assertIn("/manufacturer/products/AT-PD-", post_resp.headers["Location"])
        prod_code_1 = post_resp.headers["Location"].rstrip("/").split("/")[-1]

        with self.app.app_context():
            prod_1 = fetch_one("SELECT * FROM products WHERE product_code = %s", (prod_code_1,))
            self.assertIsNotNone(prod_1)
            self.assertTrue(prod_1["photo_path"].startswith("products/"))
            saved_img = resolve_safe_photo_path(prod_1["photo_path"])
            with Image.open(saved_img) as img_clean:
                self.assertEqual(len(img_clean.getexif()), 0)

            # 25, 26, 27, 28. Exact Decimal stock deduction, preserved original/processed, partial remains qa_passed
            r_a1 = fetch_one("SELECT * FROM herb_batches WHERE batch_id = %s", (b_ashwa1["batch_id"],))
            r_t1 = fetch_one("SELECT * FROM herb_batches WHERE batch_id = %s", (b_tulsi["batch_id"],))
            self.assertEqual(Decimal(str(r_a1["original_quantity"])), Decimal("50.000"))
            self.assertEqual(Decimal(str(r_a1["processed_quantity"])), Decimal("35.000"))
            self.assertEqual(Decimal(str(r_a1["remaining_quantity"])), Decimal("25.000"))
            self.assertEqual(r_a1["batch_status"], "qa_passed")
            self.assertEqual(Decimal(str(r_t1["remaining_quantity"])), Decimal("15.000"))
            self.assertEqual(r_t1["batch_status"], "qa_passed")

            # 14 & 29 & 31. Reuse remaining Ashwa-1 (all 25.000 kg -> exhausted 'manufactured') + Ashwa-2 (10.000 kg same herb!)
            res_2, errs_2, code_2 = record_manufactured_product(
                self.users["mfg_a"],
                self._valid_product_form(name="Demo Dual-Ashwagandha Capsules", form_type="Capsule", mfg_dt=mfg_dt + timedelta(seconds=5), output_qty="34.000", loss="1.000"),
                [
                    {"batch_id": str(b_ashwa1["batch_id"]), "quantity": "25.000", "unit": "kg"},
                    {"batch_id": str(b_ashwa2["batch_id"]), "quantity": "10.000", "unit": "kg"},
                ],
            )
            self.assertEqual(code_2, 201, msg=str(errs_2))
            self.assertIn(b_ashwa1["batch_code"], res_2["exhausted_batches"])

            r_a1_after = fetch_one("SELECT remaining_quantity, batch_status FROM herb_batches WHERE batch_id = %s", (b_ashwa1["batch_id"],))
            self.assertEqual(Decimal(str(r_a1_after["remaining_quantity"])), Decimal("0.000"))
            self.assertEqual(r_a1_after["batch_status"], "manufactured")

            # 30. Exhausted stock blocked cleanly
            _, exh_errs, exh_code = record_manufactured_product(
                self.users["mfg_a"],
                self._valid_product_form(mfg_dt=mfg_dt + timedelta(seconds=10), output_qty="1.000", loss="0.000"),
                [{"batch_id": str(b_ashwa1["batch_id"]), "quantity": "1.000", "unit": "kg"}],
            )
            self.assertEqual(exh_code, 409, msg=str(exh_errs))

        # 48, 49, 50, 51. Product detail, photo nosniff, unrelated manufacturer 403, dashboard & traceability tree
        det_resp = mfg_c.get(f"/manufacturer/products/{prod_code_1}")
        self.assertEqual(det_resp.status_code, 200)
        self.assertIn(b"Verified Match (v1.0)", det_resp.data)
        self.assertIn(b"Multi-Ingredient Traceability Tree", det_resp.data)
        self.assertIn(b_ashwa1["batch_code"].encode(), det_resp.data)
        self.assertIn(b_tulsi["batch_code"].encode(), det_resp.data)

        photo_resp = mfg_c.get(f"/manufacturer/products/{prod_code_1}/photo")
        self.assertEqual(photo_resp.status_code, 200)
        self.assertEqual(photo_resp.headers.get("X-Content-Type-Options"), "nosniff")
        photo_resp.close()

        dash_resp = mfg_c.get("/dashboard/manufacturer")
        self.assertEqual(dash_resp.status_code, 200)
        self.assertIn(prod_code_1.encode(), dash_resp.data)

        mfg_b_c = self.app.test_client()
        self._login(mfg_b_c, "mfg_b")
        self.assertEqual(mfg_b_c.get(f"/manufacturer/products/{prod_code_1}").status_code, 403)
        self.assertEqual(mfg_b_c.get(f"/manufacturer/products/{prod_code_1}/photo").status_code, 403)

        # Complete batch timeline on Farmer view shows product allocation
        farm_c = self.app.test_client()
        self._login(farm_c, "farmer")
        f_tl = farm_c.get(f"/farmer/batches/{b_ashwa1['batch_code']}")
        self.assertEqual(f_tl.status_code, 200)
        self.assertIn(prod_code_1.encode(), f_tl.data)

    def test_04_validation_rejections_csrf_and_replay(self) -> None:
        with self.app.app_context():
            b_held = self._build_qa_batch("VAL-HELD", verdict="passed", transfer_to_mfg="mfg_a")
            b_unheld = self._build_qa_batch("VAL-UNHELD", verdict="passed", transfer_to_mfg=None)
            b_fail = self._build_qa_batch("VAL-FAIL", verdict="failed", transfer_to_mfg=None)
            b_pend = self._build_qa_batch("VAL-PEND", verdict="uninspected", transfer_to_mfg=None)

            good_dt = b_held["tested_at"] + timedelta(seconds=10)

            # 16, 17, 18. Unheld (403), QA failed / uninspected rejected (403 custody or 409 state), invalid batch ID (404)
            self.assertEqual(
                record_manufactured_product(
                    self.users["mfg_a"],
                    self._valid_product_form(mfg_dt=good_dt, output_qty="5.000", loss="0.000"),
                    [{"batch_id": str(b_unheld["batch_id"]), "quantity": "5.000", "unit": "kg"}],
                )[2],
                403,
            )
            for non_mfg_bad in (b_fail, b_pend):
                self.assertIn(
                    record_manufactured_product(
                        self.users["mfg_a"],
                        self._valid_product_form(mfg_dt=good_dt, output_qty="5.000", loss="0.000"),
                        [{"batch_id": str(non_mfg_bad["batch_id"]), "quantity": "5.000", "unit": "kg"}],
                    )[2],
                    (403, 409),
                )
            # Even if batch is held by mfg_a, non-qa_passed state (qa_failed / qa_pending) is strictly blocked (409)
            execute_statement(
                "UPDATE herb_batches SET current_custodian_id = %s WHERE batch_id IN (%s, %s)",
                (self.users["mfg_a"], b_fail["batch_id"], b_pend["batch_id"]),
            )
            self.assertEqual(
                record_manufactured_product(
                    self.users["mfg_a"],
                    self._valid_product_form(mfg_dt=good_dt, output_qty="5.000", loss="0.000"),
                    [{"batch_id": str(b_fail["batch_id"]), "quantity": "5.000", "unit": "kg"}],
                )[2],
                409,
            )
            self.assertEqual(
                record_manufactured_product(
                    self.users["mfg_a"],
                    self._valid_product_form(mfg_dt=good_dt, output_qty="5.000", loss="0.000"),
                    [{"batch_id": str(b_pend["batch_id"]), "quantity": "5.000", "unit": "kg"}],
                )[2],
                409,
            )
            self.assertEqual(
                record_manufactured_product(
                    self.users["mfg_a"],
                    self._valid_product_form(mfg_dt=good_dt, output_qty="5.000", loss="0.000"),
                    [{"batch_id": "99999999", "quantity": "5.000", "unit": "kg"}],
                )[2],
                404,
            )

            # 19, 20, 21, 22, 23, 24. Zero, negative, excessive, duplicate, unit mismatch, NaN/Infinity
            for qty_val in ("0", "-1.000", "36.000", "NaN", "Infinity"):
                _, _, q_code = record_manufactured_product(
                    self.users["mfg_a"],
                    self._valid_product_form(mfg_dt=good_dt, output_qty="1.000", loss="0.000"),
                    [{"batch_id": str(b_held["batch_id"]), "quantity": qty_val, "unit": "kg"}],
                )
                self.assertEqual(q_code, 400, msg=f"Failed rejecting qty={qty_val}")

            _, dup_errs, dup_code = record_manufactured_product(
                self.users["mfg_a"],
                self._valid_product_form(mfg_dt=good_dt, output_qty="5.000", loss="0.000"),
                [
                    {"batch_id": str(b_held["batch_id"]), "quantity": "5.000", "unit": "kg"},
                    {"batch_id": str(b_held["batch_id"]), "quantity": "5.000", "unit": "kg"},
                ],
            )
            self.assertEqual(dup_code, 400)
            self.assertTrue(any("duplicate" in e.lower() for e in dup_errs))

            _, u_errs, u_code = record_manufactured_product(
                self.users["mfg_a"],
                self._valid_product_form(mfg_dt=good_dt, output_qty="5.000", loss="0.000"),
                [{"batch_id": str(b_held["batch_id"]), "quantity": "5.000", "unit": "g"}],
            )
            self.assertEqual(u_code, 400)

            # 32 & 33. Invalid timestamps & mass balance overflow rejected
            _, early_ts_errs, early_ts_code = record_manufactured_product(
                self.users["mfg_a"],
                self._valid_product_form(mfg_dt=b_held["processed_at"] - timedelta(minutes=10), output_qty="5.000", loss="0.000"),
                [{"batch_id": str(b_held["batch_id"]), "quantity": "5.000", "unit": "kg"}],
            )
            self.assertEqual(early_ts_code, 400)

            _, bal_errs, bal_code = record_manufactured_product(
                self.users["mfg_a"],
                self._valid_product_form(mfg_dt=good_dt, output_qty="12.000", loss="0.000"),
                [{"batch_id": str(b_held["batch_id"]), "quantity": "10.000", "unit": "kg"}],
            )
            self.assertEqual(bal_code, 400)
            self.assertTrue(any("mass balance" in e.lower() for e in bal_errs))

        # 52 & 53. Missing CSRF & duplicate submission_token blocked on web route
        mfg_c = self.app.test_client()
        self._login(mfg_c, "mfg_a")
        self.assertEqual(
            mfg_c.post("/manufacturer/products/new", data=self._valid_product_form(mfg_dt=good_dt)).status_code,
            400,
        )
        pg = mfg_c.get("/manufacturer/products/new")
        csrf = _extract_csrf(pg.data)
        tok = _extract_sub_token(pg.data)
        p1 = self._valid_product_form(mfg_dt=good_dt, output_qty="5.000", loss="0.000")
        p1["csrf_token"] = csrf
        p1["submission_token"] = tok
        p1["ingredient_batch_id[]"] = [str(b_held["batch_id"])]
        p1["ingredient_quantity[]"] = ["5.000"]
        self.assertEqual(mfg_c.post("/manufacturer/products/new", data=p1, follow_redirects=False).status_code, 302)
        # Replay exact same token -> 409
        self.assertEqual(mfg_c.post("/manufacturer/products/new", data=p1, follow_redirects=False).status_code, 409)

    def test_05_canonical_hashing_and_pending_blockchain_event(self) -> None:
        with self.app.app_context():
            b1 = self._build_qa_batch("HASH-1", herb_idx=0, out_qty=Decimal("20.000"))
            b2 = self._build_qa_batch("HASH-2", herb_idx=1, out_qty=Decimal("15.000"))
            mfg_dt = b2["tested_at"] + timedelta(seconds=10)

            res, errs, code = record_manufactured_product(
                self.users["mfg_a"],
                self._valid_product_form(mfg_dt=mfg_dt, output_qty="15.000", loss="0.000"),
                [
                    {"batch_id": str(b2["batch_id"]), "quantity": "5.000", "unit": "kg"},
                    {"batch_id": str(b1["batch_id"]), "quantity": "10.000", "unit": "kg"},
                ],
            )
            self.assertEqual(code, 201, msg=str(errs))

            prod = fetch_one("SELECT * FROM products WHERE product_id = %s", (res["product_id"],))
            ing_rows = fetch_all(
                "SELECT pi.*, hb.batch_code, hb.herb_id FROM product_ingredients pi "
                "JOIN herb_batches hb ON hb.batch_id = pi.batch_id WHERE pi.product_id = %s",
                (res["product_id"],),
            )
            self.assertEqual(prod["hash_schema_version"], PRODUCT_SCHEMA_VERSION)
            ok, _, _ = verify_persisted_product_hash(product_row=prod, ingredient_rows=ing_rows)
            self.assertTrue(ok)

            # Ingredient ordering invariance test vector
            _, h_order_a = hash_product_event(
                event_uuid=prod["event_uuid"],
                product_id=prod["product_id"],
                product_code=prod["product_code"],
                product_name=prod["product_name"],
                formulation_type=prod["formulation_type"],
                manufacturer_id=prod["manufacturer_id"],
                facility_reference=prod["facility_reference"],
                production_reference=prod["production_reference"],
                manufactured_at=prod["manufactured_at"],
                expiry_date_str=str(prod["expiry_date"]),
                output_quantity=prod["output_quantity"],
                output_unit=prod["output_unit"],
                package_count=None,
                net_quantity_per_package=None,
                net_package_unit=None,
                manufacturing_loss=prod["manufacturing_loss"],
                packaging_info=prod["packaging_info"],
                product_description=prod["product_description"],
                formulation_notes=prod["formulation_notes"],
                photo_sha256=None,
                ingredients=list(reversed(ing_rows)),
            )
            self.assertEqual(h_order_a, prod["record_hash"])

            # Tamper ingredient quantity -> mismatch
            tampered_ings = [dict(r) for r in ing_rows]
            tampered_ings[0]["quantity_used"] = Decimal("99.000")
            self.assertFalse(verify_persisted_product_hash(product_row=prod, ingredient_rows=tampered_ings)[0])

            # Tamper batch_id -> mismatch
            tampered_ings2 = [dict(r) for r in ing_rows]
            tampered_ings2[0]["batch_id"] = int(tampered_ings2[0]["batch_id"]) + 100
            self.assertFalse(verify_persisted_product_hash(product_row=prod, ingredient_rows=tampered_ings2)[0])

            # Pending blockchain product event created with NULL tx_hash
            btx = fetch_one(
                "SELECT * FROM blockchain_transactions WHERE entity_type = 'product' AND entity_id = %s",
                (prod["product_id"],),
            )
            self.assertIsNotNone(btx)
            self.assertEqual(btx["event_type"], PRODUCT_EVENT_TYPE)
            self.assertEqual(btx["tx_status"], "pending")
            self.assertIsNone(btx["tx_hash"])
            self.assertEqual(btx["data_hash"], prod["record_hash"])

            # Days 9-13 historical hashes verified intact
            col_row = fetch_one("SELECT * FROM collection_records WHERE batch_id = %s", (b1["batch_id"],))
            b1_row = fetch_one("SELECT * FROM herb_batches WHERE batch_id = %s", (b1["batch_id"],))
            self.assertTrue(
                verify_persisted_collection_hash(
                    batch_row=b1_row,
                    collection_row=col_row,
                    botanical_name=b1["herb"]["botanical_name"],
                    event_uuid=str(b1["col_uuid"]),
                )[0]
            )
            for tr in fetch_all("SELECT * FROM custody_transfers WHERE batch_id = %s", (b1["batch_id"],)):
                self.assertTrue(verify_persisted_transfer_hash(batch_code=b1["batch_code"], transfer_row=tr)[0])
            proc_row = fetch_one("SELECT * FROM processing_records WHERE batch_id = %s", (b1["batch_id"],))
            self.assertTrue(verify_persisted_processing_hash(batch_code=b1["batch_code"], processing_row=proc_row)[0])
            qa_row = fetch_one("SELECT * FROM quality_reports WHERE batch_id = %s", (b1["batch_id"],))
            self.assertTrue(verify_persisted_quality_hash(batch_code=b1["batch_code"], report_row=qa_row)[0])

    def test_06_concurrency_and_atomic_rollbacks(self) -> None:
        with self.app.app_context():
            b_conc = self._build_qa_batch("CONC-1", orig_qty=Decimal("40.000"), out_qty=Decimal("25.000"))
            mfg_dt = b_conc["tested_at"] + timedelta(seconds=10)

        def _consume_20kg(tag: str) -> int:
            with self.app.app_context():
                _, _, status = record_manufactured_product(
                    self.users["mfg_a"],
                    self._valid_product_form(name=f"Concurrent Blend {tag}", mfg_dt=mfg_dt, output_qty="20.000", loss="0.000"),
                    [{"batch_id": str(b_conc["batch_id"]), "quantity": "20.000", "unit": "kg"}],
                )
                return status

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(_consume_20kg, "A")
            f2 = pool.submit(_consume_20kg, "B")
            statuses = sorted([f1.result(), f2.result()])

        self.assertEqual(statuses, [201, 400])
        with self.app.app_context():
            row = fetch_one("SELECT remaining_quantity, batch_status FROM herb_batches WHERE batch_id = %s", (b_conc["batch_id"],))
            self.assertEqual(Decimal(str(row["remaining_quantity"])), Decimal("5.000"))
            self.assertEqual(row["batch_status"], "qa_passed")

            # Atomic rollback on simulated audit logging fault cleans uploaded photo & preserves stock
            before_files = set((get_uploads_root() / "products").glob("*")) if (get_uploads_root() / "products").exists() else set()
            img_storage = FileStorage(
                stream=BytesIO(_make_jpeg_with_exif_bytes()),
                filename="rollback_jar.jpg",
                content_type="image/jpeg",
            )
            with patch("app.services.manufacturing_service._audit_cursor", side_effect=RuntimeError("Simulated audit fault")):
                with self.assertRaises(RuntimeError):
                    record_manufactured_product(
                        self.users["mfg_a"],
                        self._valid_product_form(name="Rollback Blend", mfg_dt=mfg_dt + timedelta(seconds=5), output_qty="5.000", loss="0.000"),
                        [{"batch_id": str(b_conc["batch_id"]), "quantity": "5.000", "unit": "kg"}],
                        photo_file=img_storage,
                    )

            after_files = set((get_uploads_root() / "products").glob("*")) if (get_uploads_root() / "products").exists() else set()
            self.assertEqual(before_files, after_files)
            row_after = fetch_one("SELECT remaining_quantity, batch_status FROM herb_batches WHERE batch_id = %s", (b_conc["batch_id"],))
            self.assertEqual(Decimal(str(row_after["remaining_quantity"])), Decimal("5.000"))
            self.assertEqual(row_after["batch_status"], "qa_passed")
            self.assertIsNone(fetch_one("SELECT product_id FROM products WHERE product_name = 'Rollback Blend'"))


if __name__ == "__main__":
    unittest.main()
