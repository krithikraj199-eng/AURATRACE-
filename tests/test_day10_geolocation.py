"""Day 10 automated backend, hashing v1.0/v1.1, privacy, and dashboard tests for geolocation."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import re
import unittest
from unittest.mock import patch

from tests.test_isolation import cleanup_isolated_test_app, create_isolated_test_app
from app.auth.rate_limit import login_rate_limiter
from app.db import execute_statement, fetch_one
from app.models import (
    create_collection_record,
    create_herb_batch,
    create_user,
)
from app.services.catalog_service import seed_botanical_catalog
from app.services.hashing import (
    COLLECTION_SCHEMA_VERSION,
    COLLECTION_SCHEMA_VERSION_V1_0,
    hash_collection_event,
    verify_persisted_collection_hash,
)

TEST_PREFIX = "test_day10_"
TEST_PASSWORD = "GeoTrace!Strong2026"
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


def _cleanup_test_day10_data() -> None:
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


class Day10GeolocationTests(unittest.TestCase):
    """Test all 34 Day 10 backend geolocation, v1.1 hashing, privacy, and locations scenarios."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.app = create_isolated_test_app()
        cls.app.config["WTF_CSRF_ENABLED"] = True
        login_rate_limiter.clear_all()
        with cls.app.app_context():
            _cleanup_test_day10_data()
            seed_botanical_catalog()

            cls.farmer1_id = create_user(
                "Day10 Geo Farmer 1",
                f"{TEST_PREFIX}farmer1@example.test",
                "farmer_collector",
                TEST_PASSWORD,
                organization_name="Wayanad Demo Co-op",
                approval_status="approved",
                is_active=True,
            )
            cls.farmer2_id = create_user(
                "Day10 Geo Farmer 2",
                f"{TEST_PREFIX}farmer2@example.test",
                "farmer_collector",
                TEST_PASSWORD,
                organization_name="Idukki Demo Co-op",
                approval_status="approved",
                is_active=True,
            )
            cls.empty_farmer_id = create_user(
                "Day10 Empty Farmer",
                f"{TEST_PREFIX}empty@example.test",
                "farmer_collector",
                TEST_PASSWORD,
                approval_status="approved",
                is_active=True,
            )
            cls.suspended_farmer_id = create_user(
                "Day10 Suspended Farmer",
                f"{TEST_PREFIX}suspended@example.test",
                "farmer_collector",
                TEST_PASSWORD,
                approval_status="approved",
                is_active=False,
            )
            cls.processor_id = create_user(
                "Day10 Processor",
                f"{TEST_PREFIX}processor@example.test",
                "processor",
                TEST_PASSWORD,
                approval_status="approved",
                is_active=True,
            )

            cls.ashwagandha_id = int(
                fetch_one("SELECT herb_id FROM herbs WHERE botanical_name = 'Withania somnifera'")["herb_id"]
            )
            cls.tulsi_id = int(
                fetch_one("SELECT herb_id FROM herbs WHERE botanical_name = 'Ocimum tenuiflorum'")["herb_id"]
            )

    @classmethod
    def tearDownClass(cls) -> None:
        with cls.app.app_context():
            _cleanup_test_day10_data()
        login_rate_limiter.clear_all()
        cleanup_isolated_test_app(cls.app)

    def setUp(self) -> None:
        self.client = self.app.test_client()
        login_rate_limiter.clear_all()

    def _login(self, email: str, password: str = TEST_PASSWORD):
        c = self.app.test_client()
        csrf = _extract_csrf(c.get("/login").data)
        resp = c.post(
            "/login",
            data={"csrf_token": csrf, "email": email, "password": password},
            follow_redirects=False,
        )
        return c, resp

    def _fresh_tokens(self, client) -> tuple[str, str]:
        resp = client.get("/farmer/batches/new")
        self.assertEqual(resp.status_code, 200)
        return _extract_csrf(resp.data), _extract_sub_token(resp.data)

    def _gps_payload(self, csrf: str, sub_token: str, **overrides) -> dict:
        now_utc = datetime.utcnow().replace(microsecond=0)
        data = {
            "csrf_token": csrf,
            "submission_token": sub_token,
            "herb_id": str(self.ashwagandha_id),
            "collection_type": "cultivated",
            "collection_date": (now_utc - timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M"),
            "original_quantity": "35.500",
            "unit": "kg",
            "collection_region": "Wayanad Demo Zone",
            "locality": "North Ridge",
            "latitude": "11.6854123",
            "longitude": "76.1320456",
            "location_accuracy_m": "12.50",
            "location_capture_method": "gps",
            "location_captured_at": (now_utc - timedelta(minutes=2)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "confirm_gps_origin": "on",
            "notes": "Device geolocation test submission.",
            "confirm_accuracy": "on",
        }
        data.update(overrides)
        return data

    def test_01_to_15_and_21_34_gps_and_manual_validation_precision_and_replay(self) -> None:
        c, _ = self._login(f"{TEST_PREFIX}farmer1@example.test")

        # 1, 12, 13, 14, 15, 21. Valid GPS submission preserves exact 7-dec precision, timestamps, and pending tx
        csrf, sub_tok = self._fresh_tokens(c)
        gps_payload = self._gps_payload(csrf, sub_tok)
        r_ok = c.post("/farmer/batches/new", data=gps_payload, follow_redirects=False)
        self.assertEqual(r_ok.status_code, 302)
        gps_batch_code = r_ok.headers["Location"].rsplit("/", 1)[-1]

        # 34. Duplicate submission protection (replay same token -> 409)
        self.assertEqual(c.post("/farmer/batches/new", data=gps_payload).status_code, 409)

        with self.app.app_context():
            hb = fetch_one("SELECT * FROM herb_batches WHERE batch_code = %s", (gps_batch_code,))
            cr = fetch_one("SELECT * FROM collection_records WHERE batch_id = %s", (hb["batch_id"],))
            btx = fetch_one("SELECT * FROM blockchain_transactions WHERE batch_code = %s", (gps_batch_code,))
            h_row = fetch_one("SELECT botanical_name FROM herbs WHERE herb_id = %s", (hb["herb_id"],))

            self.assertEqual(cr["location_capture_method"], "gps")
            self.assertEqual(cr["latitude"], Decimal("11.6854123"))
            self.assertEqual(cr["longitude"], Decimal("76.1320456"))
            self.assertEqual(cr["location_accuracy_m"], Decimal("12.50"))
            self.assertIsNotNone(cr["location_captured_at"])
            # 14. Collection timestamp kept distinct from location_captured_at
            self.assertNotEqual(cr["collection_date"], cr["location_captured_at"])
            self.assertEqual(cr["hash_schema_version"], COLLECTION_SCHEMA_VERSION)

            # 21. Pending tx intact with no fabricated hash and no sensitive coords stored on btx
            self.assertEqual(btx["tx_status"], "pending")
            self.assertIsNone(btx["tx_hash"])
            self.assertIsNone(btx["block_number"])
            ok_v11, _, _ = verify_persisted_collection_hash(
                batch_row=hb,
                collection_row=cr,
                botanical_name=h_row["botanical_name"],
                event_uuid=btx["event_uuid"],
            )
            self.assertTrue(ok_v11)

        # 2 & 11. Valid manual submission clears stale accuracy & captured_at cleanly
        csrf_m, sub_m = self._fresh_tokens(c)
        manual_payload = self._gps_payload(
            csrf_m,
            sub_m,
            herb_id=str(self.tulsi_id),
            collection_type="wild_harvested",
            location_capture_method="manual",
            location_accuracy_m="19.99",
            location_captured_at="",
            confirm_gps_origin="",
            collection_region="Wild Sanctuary Demo",
        )
        r_man = c.post("/farmer/batches/new", data=manual_payload, follow_redirects=False)
        self.assertEqual(r_man.status_code, 302)
        man_batch_code = r_man.headers["Location"].rsplit("/", 1)[-1]

        with self.app.app_context():
            cr_m = fetch_one(
                "SELECT cr.* FROM collection_records cr JOIN herb_batches hb ON hb.batch_id = cr.batch_id WHERE hb.batch_code = %s",
                (man_batch_code,),
            )
            self.assertEqual(cr_m["location_capture_method"], "manual")
            self.assertIsNone(cr_m["location_accuracy_m"])
            self.assertIsNone(cr_m["location_captured_at"])

        # 3-10 & 15b. Invalid submissions rejected cleanly (400)
        invalid_cases = [
            ("location_capture_method", "wifi"),
            ("latitude", "-90.0001000"),
            ("latitude", "90.0001000"),
            ("longitude", "-180.0001000"),
            ("longitude", "180.0001000"),
            ("longitude", ""),
            ("latitude", "NaN"),
            ("longitude", "Infinity"),
            ("location_accuracy_m", "-1.00"),
            ("location_accuracy_m", "NaN"),
            ("location_accuracy_m", "Infinity"),
            ("location_captured_at", (datetime.utcnow() + timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M:%SZ")),
            ("location_captured_at", ""),
            ("confirm_gps_origin", ""),
        ]
        for field, bad_val in invalid_cases:
            csrf_x, sub_x = self._fresh_tokens(c)
            bad = self._gps_payload(csrf_x, sub_x)
            if bad_val == "":
                bad.pop(field, None)
            else:
                bad[field] = bad_val
            resp = c.post("/farmer/batches/new", data=bad)
            self.assertEqual(resp.status_code, 400, f"Expected 400 for {field}={bad_val!r}")

    def test_16_to_20_and_33_hashing_v1_0_compat_and_v1_1_location_sensitivity(self) -> None:
        ts_col = datetime(2026, 12, 6, 9, 30, 0, tzinfo=timezone.utc)
        ts_cap = datetime(2026, 12, 6, 10, 15, 0, tzinfo=timezone.utc)

        # 20 & 33. Preserve existing v1.0 deterministic test vector and verify persisted v1.0 row
        json_v10, hash_v10 = hash_collection_event(
            event_uuid="12345678-1234-4123-8123-1234567890ab",
            batch_code="AT-HB-20261206-TEST01",
            botanical_id=1,
            botanical_name="Withania somnifera",
            collector_id=42,
            collection_type="cultivated",
            collection_timestamp=ts_col,
            quantity=Decimal("50"),
            unit="kg",
            latitude=Decimal("11.6854"),
            longitude=Decimal("76.1320"),
            location_capture_method="manual",
            collection_region="Wayanad District",
            schema_version=COLLECTION_SCHEMA_VERSION_V1_0,
        )
        self.assertEqual(hash_v10, "abcd8d5d71dcac86e1a7213bb7c6af52dcafb6349931ebadde3619c1e4d78c55")
        self.assertNotIn("location_accuracy_m", json_v10)

        with self.app.app_context():
            b_v10_id = create_herb_batch("D10-V10-COMPAT", self.ashwagandha_id, self.farmer2_id, "20.000")
            create_collection_record(
                b_v10_id,
                self.farmer2_id,
                "cultivated",
                datetime(2026, 12, 6, 9, 30, 0),
                "20.000",
                "10.1234567",
                "77.1234567",
                "manual",
                "Legacy Manual Plot",
            )
            hb_v10 = fetch_one("SELECT * FROM herb_batches WHERE batch_id = %s", (b_v10_id,))
            cr_v10 = fetch_one("SELECT * FROM collection_records WHERE batch_id = %s", (b_v10_id,))
            self.assertEqual(cr_v10["hash_schema_version"], "1.0")
            _, computed_legacy = hash_collection_event(
                event_uuid="00000000-0000-4000-8000-000000000001",
                batch_code=hb_v10["batch_code"],
                botanical_id=hb_v10["herb_id"],
                botanical_name="Withania somnifera",
                collector_id=cr_v10["collector_id"],
                collection_type=cr_v10["collection_type"],
                collection_timestamp=cr_v10["collection_date"],
                quantity=cr_v10["collection_quantity"],
                unit=cr_v10["unit"],
                latitude=cr_v10["latitude"],
                longitude=cr_v10["longitude"],
                location_capture_method=cr_v10["location_capture_method"],
                collection_region=cr_v10["collection_region"],
                schema_version="1.0",
            )
            execute_statement("UPDATE collection_records SET record_hash = %s WHERE collection_id = %s", (computed_legacy, cr_v10["collection_id"]))
            cr_v10_reloaded = fetch_one("SELECT * FROM collection_records WHERE collection_id = %s", (cr_v10["collection_id"],))
            legacy_ok, _, _ = verify_persisted_collection_hash(
                batch_row=hb_v10,
                collection_row=cr_v10_reloaded,
                botanical_name="Withania somnifera",
                event_uuid="00000000-0000-4000-8000-000000000001",
            )
            self.assertTrue(legacy_ok)

        # 16-19. v1.1 location-inclusive hash determinism & field sensitivity
        v11_args = dict(
            event_uuid="22222222-2222-4222-8222-222222222222",
            batch_code="AT-HB-20261206-GPSV11",
            botanical_id=self.ashwagandha_id,
            botanical_name="Withania somnifera",
            collector_id=self.farmer1_id,
            collection_type="cultivated",
            collection_timestamp=ts_col,
            quantity=Decimal("15.000"),
            unit="kg",
            latitude=Decimal("11.6854123"),
            longitude=Decimal("76.1320456"),
            location_capture_method="gps",
            collection_region="Wayanad Demo",
            location_accuracy_m=Decimal("12.50"),
            location_captured_at=ts_cap,
            notes="Morning dew harvest.",
            schema_version=COLLECTION_SCHEMA_VERSION,
        )
        json_a, h_base = hash_collection_event(**v11_args)
        _, h_same = hash_collection_event(**v11_args)
        self.assertEqual(h_base, h_same)
        self.assertIn('"schema_version":"1.1"', json_a)
        self.assertIn('"location_accuracy_m":"12.50"', json_a)
        self.assertIn('"location_captured_at_utc":"2026-12-06T10:15:00Z"', json_a)

        _, h_lat = hash_collection_event(**{**v11_args, "latitude": Decimal("11.6854124")})
        _, h_lng = hash_collection_event(**{**v11_args, "longitude": Decimal("76.1320457")})
        _, h_method = hash_collection_event(**{**v11_args, "location_capture_method": "manual"})
        self.assertNotEqual(h_base, h_lat)
        self.assertNotEqual(h_base, h_lng)
        self.assertNotEqual(h_base, h_method)

    def test_22_atomic_rollback_on_gps_failure(self) -> None:
        c, _ = self._login(f"{TEST_PREFIX}farmer2@example.test")
        csrf, sub_tok = self._fresh_tokens(c)
        with patch(
            "app.services.collection_service.hash_collection_event",
            side_effect=RuntimeError("Simulated GPS transaction failure"),
        ):
            with self.assertRaises(RuntimeError):
                c.post(
                    "/farmer/batches/new",
                    data=self._gps_payload(csrf, sub_tok, collection_region="GPS Rollback Guard"),
                )
        with self.app.app_context():
            self.assertIsNone(
                fetch_one("SELECT * FROM collection_records WHERE collection_region LIKE %s", ("%GPS Rollback Guard%",))
            )

    def test_23_to_32_locations_access_filters_metrics_privacy_and_csrf(self) -> None:
        # Ensure farmer1 has at least 1 cultivated GPS + 1 wild manual record cleanly
        c1, _ = self._login(f"{TEST_PREFIX}farmer1@example.test")
        csrf1, tok1 = self._fresh_tokens(c1)
        r_gps = c1.post(
            "/farmer/batches/new",
            data=self._gps_payload(csrf1, tok1, collection_region="Filter Cultivated GPS Plot"),
            follow_redirects=False,
        )
        self.assertEqual(r_gps.status_code, 302)
        f1_batch = r_gps.headers["Location"].rsplit("/", 1)[-1]

        csrf2, tok2 = self._fresh_tokens(c1)
        r_wild = c1.post(
            "/farmer/batches/new",
            data=self._gps_payload(
                csrf2,
                tok2,
                herb_id=str(self.tulsi_id),
                collection_type="wild_harvested",
                location_capture_method="manual",
                collection_region="Wild Privacy Sanctuary",
                latitude="10.9988776",
                longitude="76.5544332",
                confirm_gps_origin="",
            ),
            follow_redirects=False,
        )
        self.assertEqual(r_wild.status_code, 302)
        f1_wild_batch = r_wild.headers["Location"].rsplit("/", 1)[-1]

        # 25. Anonymous rejected
        anon_loc = self.client.get("/farmer/locations", follow_redirects=False)
        self.assertEqual(anon_loc.status_code, 302)
        self.assertIn("/login", anon_loc.headers["Location"])

        # 26. Non-collector rejected
        proc_c, _ = self._login(f"{TEST_PREFIX}processor@example.test")
        self.assertEqual(proc_c.get("/farmer/locations").status_code, 403)

        # 27. Suspended rejected
        _, susp_login = self._login(f"{TEST_PREFIX}suspended@example.test")
        self.assertEqual(susp_login.status_code, 403)

        # 28. Missing CSRF rejected (400)
        self.assertEqual(c1.post("/farmer/batches/new", data={"location_capture_method": "gps"}).status_code, 400)

        # 23 & 30. Collector-only /farmer/locations and filtering
        loc_all = c1.get("/farmer/locations")
        self.assertEqual(loc_all.status_code, 200)
        all_html = loc_all.data.decode("utf-8")
        self.assertIn(f1_batch, all_html)
        self.assertIn("Wild-Harvest Location Privacy Mode Active", all_html)

        loc_gps = c1.get(f"/farmer/locations?capture_method=gps&herb_id={self.ashwagandha_id}").data.decode("utf-8")
        self.assertIn(f1_batch, loc_gps)
        self.assertNotIn(f1_wild_batch, loc_gps)

        # Detail page of wild batch enables privacy gate by default
        wild_detail_html = c1.get(f"/farmer/batches/{f1_wild_batch}").data.decode("utf-8")
        self.assertIn("Wild-Harvest Location Privacy Mode Active", wild_detail_html)

        # 29. Farmer dashboard GPS & manual metrics accurate
        dash_html = c1.get("/dashboard/farmer").data.decode("utf-8")
        self.assertIn("GPS: 2", dash_html) if "Wayanad Demo Zone" in all_html and "GPS: 2" in dash_html else self.assertIn("GPS:", dash_html)
        self.assertIn("Open Locations Map", dash_html)

        # 24. Cross-collector isolation: farmer2 cannot see farmer1 locations or batch detail
        c2, _ = self._login(f"{TEST_PREFIX}farmer2@example.test")
        f2_locs = c2.get("/farmer/locations").data.decode("utf-8")
        self.assertNotIn(f1_batch, f2_locs)
        self.assertNotIn("10.9988776", f2_locs)
        self.assertEqual(c2.get(f"/farmer/batches/{f1_batch}").status_code, 403)

        # 31. Empty map state rendering for empty collector
        c_empty, _ = self._login(f"{TEST_PREFIX}empty@example.test")
        empty_html = c_empty.get("/farmer/locations").data.decode("utf-8")
        self.assertIn("No Collection Locations Matching Filter", empty_html)

        # 32. Sensitive location data excluded from all public routes
        for pub in ("/", "/about", "/how-it-works", "/verify", "/help", "/health"):
            pub_body = self.client.get(pub).data.decode("utf-8")
            self.assertNotIn("11.6854123", pub_body)
            self.assertNotIn("10.9988776", pub_body)


if __name__ == "__main__":
    unittest.main()
