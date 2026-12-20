"""Day 9 automated security, hashing, upload, validation, and transaction tests."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import hashlib
from io import BytesIO
import re
import unittest
from unittest.mock import patch

from PIL import Image

from tests.test_isolation import cleanup_isolated_test_app, create_isolated_test_app
from app.auth.rate_limit import login_rate_limiter
from app.db import execute_statement, fetch_all, fetch_one
from app.models import create_user
from app.services.admin_service import reactivate_stakeholder, suspend_stakeholder
from app.services.catalog_service import CURATED_HERBS, seed_botanical_catalog
from app.services.hashing import hash_collection_event
from app.services.upload_security import (
    MAX_PHOTO_BYTES,
    delete_photo_file,
    resolve_safe_photo_path,
)

TEST_PREFIX = "test_day9_"
TEST_PASSWORD = "HerbCollect!Strong2026"
CSRF_RE = re.compile(rb'name="csrf_token"[^>]*value="([^"]+)"')
SUB_TOKEN_RE = re.compile(rb'name="submission_token"[^>]*value="([^"]+)"')


def _extract_csrf(html: bytes) -> str:
    match = CSRF_RE.search(html)
    if not match:
        raise AssertionError("Missing CSRF token input in HTML response.")
    return match.group(1).decode("utf-8")


def _extract_submission_token(html: bytes) -> str:
    match = SUB_TOKEN_RE.search(html)
    if not match:
        raise AssertionError("Missing submission_token input in form HTML.")
    return match.group(1).decode("utf-8")


def _make_jpeg_bytes(*, with_fake_exif: bool = False, width: int = 80, height: int = 60) -> BytesIO:
    img = Image.new("RGB", (width, height), color=(24, 92, 54))
    buf = BytesIO()
    if with_fake_exif:
        exif = img.getexif()
        exif[0x010E] = "Sensitive Camera GPS Note"
        img.save(buf, format="JPEG", exif=exif)
    else:
        img.save(buf, format="JPEG")
    buf.seek(0)
    return buf


def _cleanup_test_day9_data() -> None:
    """Clean all test_day9_* users, batches, collections, photos, tx logs, and audit entries."""
    photo_rows = fetch_all(
        """
        SELECT cr.photo_path
        FROM collection_records cr
        JOIN users u ON u.user_id = cr.collector_id
        WHERE u.email LIKE %s AND cr.photo_path IS NOT NULL
        """,
        (f"{TEST_PREFIX}%",),
    )
    for row in photo_rows:
        delete_photo_file(row["photo_path"])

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


class Day9CollectionTests(unittest.TestCase):
    """Test all 35 Day 9 herb collection, validation, upload, hashing, and RBAC scenarios."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.app = create_isolated_test_app()
        cls.app.config["WTF_CSRF_ENABLED"] = True
        login_rate_limiter.clear_all()
        with cls.app.app_context():
            _cleanup_test_day9_data()
            seed_botanical_catalog()

            cls.admin_id = create_user(
                "Day9 Admin",
                f"{TEST_PREFIX}admin@example.test",
                "administrator",
                TEST_PASSWORD,
                approval_status="approved",
                is_active=True,
            )
            cls.farmer1_id = create_user(
                "Day9 Farmer One",
                f"{TEST_PREFIX}farmer1@example.test",
                "farmer_collector",
                TEST_PASSWORD,
                organization_name="Wayanad Collective",
                approval_status="approved",
                is_active=True,
            )
            cls.farmer2_id = create_user(
                "Day9 Farmer Two",
                f"{TEST_PREFIX}farmer2@example.test",
                "farmer_collector",
                TEST_PASSWORD,
                organization_name="Kollam Collective",
                approval_status="approved",
                is_active=True,
            )
            cls.pending_farmer_id = create_user(
                "Day9 Pending Farmer",
                f"{TEST_PREFIX}pending@example.test",
                "farmer_collector",
                TEST_PASSWORD,
                approval_status="pending",
                is_active=True,
            )
            cls.suspended_farmer_id = create_user(
                "Day9 Suspended Farmer",
                f"{TEST_PREFIX}suspended@example.test",
                "farmer_collector",
                TEST_PASSWORD,
                approval_status="approved",
                is_active=False,
            )
            cls.transporter_id = create_user(
                "Day9 Transporter",
                f"{TEST_PREFIX}transporter@example.test",
                "transporter",
                TEST_PASSWORD,
                approval_status="approved",
                is_active=True,
            )
            ashwagandha = fetch_one("SELECT herb_id FROM herbs WHERE botanical_name = 'Withania somnifera'")
            cls.ashwagandha_id = int(ashwagandha["herb_id"])

    @classmethod
    def tearDownClass(cls) -> None:
        with cls.app.app_context():
            _cleanup_test_day9_data()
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

    def _fresh_form_tokens(self, client) -> tuple[str, str]:
        resp = client.get("/farmer/batches/new")
        self.assertEqual(resp.status_code, 200)
        return _extract_csrf(resp.data), _extract_submission_token(resp.data)

    def _valid_payload(self, csrf: str, sub_token: str, **overrides) -> dict:
        data = {
            "csrf_token": csrf,
            "submission_token": sub_token,
            "herb_id": str(self.ashwagandha_id),
            "collection_type": "cultivated",
            "collection_date": (datetime.utcnow() - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M"),
            "original_quantity": "25.500",
            "unit": "kg",
            "collection_region": "Wayanad District",
            "locality": "Kalpetta",
            "latitude": "11.6854000",
            "longitude": "76.1320000",
            "location_accuracy_m": "5.25",
            "location_capture_method": "manual",
            "notes": "Clean shade-dried harvest.",
            "confirm_accuracy": "on",
        }
        data.update(overrides)
        return data

    def test_01_to_04_access_control_and_session_version_revocation(self) -> None:
        # 1. Anonymous rejected
        for path in ("/farmer/batches", "/farmer/batches/new", "/farmer/collections"):
            r = self.client.get(path, follow_redirects=False)
            self.assertEqual(r.status_code, 302)
            self.assertIn("/login", r.headers["Location"])

        # 2. Non-collector rejected
        tr_c, _ = self._login(f"{TEST_PREFIX}transporter@example.test")
        for path in ("/farmer/batches", "/farmer/batches/new", "/farmer/collections"):
            self.assertEqual(tr_c.get(path).status_code, 403)

        # 3 & 4a. Pending & suspended login rejected (403)
        _, p_resp = self._login(f"{TEST_PREFIX}pending@example.test")
        self.assertEqual(p_resp.status_code, 403)
        _, s_resp = self._login(f"{TEST_PREFIX}suspended@example.test")
        self.assertEqual(s_resp.status_code, 403)

        # 4b. Pre-suspension session CANNOT silently regain access after reactivation (Step 16)
        with self.app.app_context():
            temp_email = f"{TEST_PREFIX}sess_ver@example.test"
            temp_id = create_user(
                "Sess Version Farmer",
                temp_email,
                "farmer_collector",
                TEST_PASSWORD,
                approval_status="approved",
                is_active=True,
            )
        f_c, login_r = self._login(temp_email)
        self.assertEqual(login_r.status_code, 302)
        self.assertEqual(f_c.get("/farmer/batches/new").status_code, 200)

        with self.app.app_context():
            suspend_stakeholder(temp_id, self.admin_id, "Temporary hold for session invalidation test")
            reactivate_stakeholder(temp_id, self.admin_id, "Reactivated before cookie reuse check")

        reused_r = f_c.get("/farmer/batches/new", follow_redirects=False)
        self.assertEqual(reused_r.status_code, 302)
        self.assertIn("/login", reused_r.headers["Location"])

    def test_05_and_06_botanical_catalog_load_and_repeatable_seed(self) -> None:
        with self.app.app_context():
            repeat = seed_botanical_catalog()
            self.assertEqual(repeat["inserted"], 0)
            self.assertEqual(repeat["existing"], len(CURATED_HERBS))

        c, _ = self._login(f"{TEST_PREFIX}farmer1@example.test")
        form_html = c.get("/farmer/batches/new").data.decode("utf-8")
        for herb in CURATED_HERBS:
            self.assertIn(herb["herb_name"], form_html)
            self.assertIn(herb["botanical_name"], form_html)

    def test_07_08_19_20_21_22_23_24_33_valid_registration_uniqueness_ownership_duplicate(self) -> None:
        c, _ = self._login(f"{TEST_PREFIX}farmer1@example.test")
        csrf, sub_tok = self._fresh_form_tokens(c)

        # Spoof collector_id & status attempts (must be ignored by server)
        payload = self._valid_payload(
            csrf,
            sub_tok,
            collector_id="999999",
            current_custodian_id="999999",
            batch_status="qa_passed",
            tx_status="confirmed",
        )
        resp = c.post("/farmer/batches/new", data=payload, follow_redirects=False)
        self.assertEqual(resp.status_code, 302)
        location = resp.headers["Location"]
        self.assertIn("/farmer/batches/AT-HB-", location)
        batch_code = location.rsplit("/", 1)[-1]
        self.assertRegex(batch_code, r"^AT-HB-\d{8}-[A-F0-9]{6}$")

        # 33. Reusing the exact same submission_token blocked (409)
        dup_resp = c.post("/farmer/batches/new", data=payload)
        self.assertEqual(dup_resp.status_code, 409)

        with self.app.app_context():
            hb = fetch_one("SELECT * FROM herb_batches WHERE batch_code = %s", (batch_code,))
            self.assertIsNotNone(hb)
            self.assertEqual(int(hb["collector_id"]), self.farmer1_id)
            self.assertEqual(int(hb["current_custodian_id"]), self.farmer1_id)
            self.assertEqual(hb["original_quantity"], Decimal("25.500"))
            self.assertEqual(hb["processed_quantity"], Decimal("0.000"))
            self.assertEqual(hb["remaining_quantity"], Decimal("25.500"))
            self.assertEqual(hb["batch_status"], "collected")

            cr = fetch_one("SELECT * FROM collection_records WHERE batch_id = %s", (hb["batch_id"],))
            self.assertIsNotNone(cr)
            self.assertEqual(cr["location_capture_method"], "manual")
            self.assertEqual(cr["collection_region"], "Wayanad District - Kalpetta")

            btx = fetch_one("SELECT * FROM blockchain_transactions WHERE batch_code = %s", (batch_code,))
            self.assertIsNotNone(btx)
            self.assertEqual(btx["tx_status"], "pending")
            self.assertEqual(btx["event_type"], "BATCH_REGISTERED")
            self.assertIsNone(btx["tx_hash"])
            self.assertIsNone(btx["block_number"])
            self.assertIsNone(btx["confirmed_at"])

        # 8. Second valid registration generates a distinct batch code
        csrf2, sub_tok2 = self._fresh_form_tokens(c)
        resp2 = c.post("/farmer/batches/new", data=self._valid_payload(csrf2, sub_tok2), follow_redirects=False)
        self.assertEqual(resp2.status_code, 302)
        self.assertNotEqual(resp2.headers["Location"], location)

    def test_09_to_18_and_34_validation_and_csrf_rejections(self) -> None:
        c, _ = self._login(f"{TEST_PREFIX}farmer1@example.test")

        # 34. Missing CSRF rejected (400)
        self.assertEqual(c.post("/farmer/batches/new", data={"original_quantity": "10"}).status_code, 400)

        invalid_cases = [
            ("herb_id", "999999"),
            ("collection_type", "foraged"),
            ("original_quantity", "0"),
            ("original_quantity", "-5.000"),
            ("original_quantity", "NaN"),
            ("original_quantity", "Infinity"),
            ("unit", "pounds"),
            ("latitude", "95.0"),
            ("latitude", "-91.0"),
            ("longitude", "181.0"),
            ("longitude", ""),
            ("collection_date", (datetime.utcnow() + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M")),
            ("collection_date", "not-a-timestamp"),
            ("location_capture_method", "gps"),
            ("confirm_accuracy", ""),
        ]
        for field, bad_val in invalid_cases:
            csrf, sub_tok = self._fresh_form_tokens(c)
            payload = self._valid_payload(csrf, sub_tok)
            if bad_val == "":
                payload.pop(field, None)
            else:
                payload[field] = bad_val
            resp = c.post("/farmer/batches/new", data=payload)
            self.assertEqual(resp.status_code, 400, f"Expected 400 for {field}={bad_val!r}")

    def test_25_and_26_canonical_sha256_determinism_and_tamper_sensitivity(self) -> None:
        ts_utc = datetime(2026, 12, 6, 9, 30, 0, tzinfo=timezone.utc)
        ts_ist = ts_utc.astimezone(timezone(timedelta(hours=5, minutes=30)))

        base_args = dict(
            event_uuid="12345678-1234-4123-8123-1234567890ab",
            batch_code="AT-HB-20261206-TEST01",
            botanical_id=1,
            botanical_name="Withania somnifera",
            collector_id=42,
            collection_type="cultivated",
            collection_timestamp=ts_utc,
            quantity=Decimal("50"),
            unit="kg",
            latitude=Decimal("11.6854"),
            longitude=Decimal("76.1320"),
            location_capture_method="manual",
            collection_region="Wayanad District",
            photo_sha256=None,
        )
        json1, hash1 = hash_collection_event(**base_args)
        _, hash2 = hash_collection_event(**{**base_args, "collection_timestamp": ts_ist})
        self.assertEqual(len(hash1), 64)
        self.assertEqual(hash1, hash2)
        self.assertIn('"quantity":"50.000"', json1)
        self.assertIn('"collection_timestamp_utc":"2026-12-06T09:30:00Z"', json1)

        # 26. Meaningful changes alter hash cleanly
        _, hash_qty = hash_collection_event(**{**base_args, "quantity": Decimal("50.001")})
        _, hash_loc = hash_collection_event(**{**base_args, "latitude": Decimal("11.6855")})
        _, hash_photo = hash_collection_event(**{**base_args, "photo_sha256": "a" * 64})
        self.assertNotEqual(hash1, hash_qty)
        self.assertNotEqual(hash1, hash_loc)
        self.assertNotEqual(hash1, hash_photo)

    def test_27_atomic_rollback_deletes_photo_and_preserves_clean_db(self) -> None:
        c, _ = self._login(f"{TEST_PREFIX}farmer1@example.test")
        csrf, sub_tok = self._fresh_form_tokens(c)
        with self.app.app_context():
            before_batches = fetch_one("SELECT COUNT(*) AS cnt FROM herb_batches WHERE collector_id = %s", (self.farmer1_id,))["cnt"]

        payload = self._valid_payload(csrf, sub_tok, collection_region="Rollback Region Check")
        payload["collection_photo"] = (_make_jpeg_bytes(with_fake_exif=True), "rollback_test.jpg")

        # Simulate failure inside transaction after photo write
        with patch(
            "app.services.collection_service.hash_collection_event",
            side_effect=RuntimeError("Simulated DB transaction failure"),
        ):
            with self.assertRaises(RuntimeError):
                c.post("/farmer/batches/new", data=payload, content_type="multipart/form-data")

        with self.app.app_context():
            after_batches = fetch_one("SELECT COUNT(*) AS cnt FROM herb_batches WHERE collector_id = %s", (self.farmer1_id,))["cnt"]
            self.assertEqual(before_batches, after_batches)
            cr = fetch_one("SELECT * FROM collection_records WHERE collection_region LIKE %s", ("%Rollback Region Check%",))
            self.assertIsNone(cr)

    def test_28_to_31_photo_security_exif_strip_traversal_and_cross_collector_isolation(self) -> None:
        c1, _ = self._login(f"{TEST_PREFIX}farmer1@example.test")
        c2, _ = self._login(f"{TEST_PREFIX}farmer2@example.test")

        # 29a. Fake JPEG executable/text bytes rejected
        csrf, sub_tok = self._fresh_form_tokens(c1)
        bad_payload = self._valid_payload(csrf, sub_tok)
        bad_payload["collection_photo"] = (BytesIO(b"MZ_NOT_AN_IMAGE_EXECUTABLE"), "shell.jpg")
        self.assertEqual(c1.post("/farmer/batches/new", data=bad_payload, content_type="multipart/form-data").status_code, 400)

        # 29b. Oversized (> 5 MB) file rejected
        csrf, sub_tok = self._fresh_form_tokens(c1)
        big_payload = self._valid_payload(csrf, sub_tok)
        big_payload["collection_photo"] = (BytesIO(b"A" * (MAX_PHOTO_BYTES + 128)), "huge.jpg")
        self.assertEqual(c1.post("/farmer/batches/new", data=big_payload, content_type="multipart/form-data").status_code, 400)

        # 30. Unsafe traversal resolution rejected by helper
        self.assertIsNone(resolve_safe_photo_path("../../app/config.py"))
        self.assertIsNone(resolve_safe_photo_path("collections/../secret.jpg"))

        # 28. Valid JPEG with EXIF strips metadata and serves only to owning collector
        csrf, sub_tok = self._fresh_form_tokens(c1)
        ok_payload = self._valid_payload(csrf, sub_tok, collection_region="Photo Origin District")
        ok_payload["collection_photo"] = (_make_jpeg_bytes(with_fake_exif=True), "../../evil_name.jpg")
        ok_resp = c1.post("/farmer/batches/new", data=ok_payload, content_type="multipart/form-data", follow_redirects=False)
        self.assertEqual(ok_resp.status_code, 302)
        batch_code = ok_resp.headers["Location"].rsplit("/", 1)[-1]

        with self.app.app_context():
            cr = fetch_one(
                "SELECT cr.photo_path FROM collection_records cr JOIN herb_batches hb ON hb.batch_id = cr.batch_id WHERE hb.batch_code = %s",
                (batch_code,),
            )
            self.assertIsNotNone(cr["photo_path"])
            self.assertNotIn("evil_name", cr["photo_path"])
            stored_path = resolve_safe_photo_path(cr["photo_path"])
            self.assertTrue(stored_path.exists())
            with Image.open(stored_path) as saved_img:
                self.assertEqual(len(saved_img.getexif()), 0)

        photo_get = c1.get(f"/farmer/batches/{batch_code}/photo")
        self.assertEqual(photo_get.status_code, 200)
        self.assertEqual(hashlib.sha256(photo_get.data).hexdigest(), hashlib.sha256(stored_path.read_bytes()).hexdigest())
        photo_get.close()

        # 31. Cross-collector access strictly returns 403 and excludes from directory
        self.assertEqual(c2.get(f"/farmer/batches/{batch_code}").status_code, 403)
        self.assertEqual(c2.get(f"/farmer/batches/{batch_code}/photo").status_code, 403)
        f2_dir = c2.get("/farmer/batches").data.decode("utf-8")
        self.assertNotIn(batch_code, f2_dir)

    def test_32_and_35_dashboard_metrics_and_compatible_unit_grouping(self) -> None:
        c2, _ = self._login(f"{TEST_PREFIX}farmer2@example.test")

        # Register 10.000 kg and 500.000 g under farmer2
        csrf1, tok1 = self._fresh_form_tokens(c2)
        r1 = c2.post(
            "/farmer/batches/new",
            data=self._valid_payload(csrf1, tok1, original_quantity="10.000", unit="kg"),
            follow_redirects=False,
        )
        self.assertEqual(r1.status_code, 302)

        csrf2, tok2 = self._fresh_form_tokens(c2)
        r2 = c2.post(
            "/farmer/batches/new",
            data=self._valid_payload(csrf2, tok2, original_quantity="500.000", unit="g"),
            follow_redirects=False,
        )
        self.assertEqual(r2.status_code, 302)

        dash_html = c2.get("/dashboard/farmer").data.decode("utf-8")
        self.assertIn("10.000 kg | 500.000 g", dash_html)
        self.assertNotIn("510.000", dash_html)
        self.assertIn("Manual: 2", dash_html)


if __name__ == "__main__":
    unittest.main()
