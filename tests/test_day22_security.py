"""Day 22: Comprehensive Security Audit, Application Hardening & Isolated Recovery Tests."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
import uuid

from eth_account import Account
from eth_account.messages import encode_defunct
from PIL import Image
from werkzeug.datastructures import FileStorage

from app import create_app
from app.auth.rate_limit import login_rate_limiter, wallet_rate_limiter
from app.blockchain import ROLE_ENUM_MAP, sha256_hex_to_bytes32
from app.config import ProductionConfig
from app.db import db_transaction, fetch_all, fetch_one
from app.models.users import create_user, get_user_by_id
from app.services.admin_service import suspend_stakeholder
from app.services.collection_service import CollectionValidationError, register_herb_collection
from app.services.consumer_portal_service import public_verify_rate_limiter
from app.services.custody_service import accept_custody_transfer, initiate_custody_transfer
from app.services.manufacturing_service import record_manufactured_product
from app.services.processing_service import record_botanical_processing
from app.services.qr_service import generate_product_qr, get_validated_public_base_url, revoke_product_qr
from app.services.quality_service import record_quality_inspection
from app.services.tamper_demo_service import (
    TamperDemoGuardError,
    _anchor_isolated_event,
    assert_isolated_tamper_target,
    deploy_isolated_demo_contract,
)
from app.services.upload_security import PreparedPhoto, resolve_safe_photo_path, sanitize_and_prepare_photo
from app.services.wallet_service import WalletGovernanceError, create_wallet_challenge, verify_wallet_challenge
from tests.blockchain_test_utils import EphemeralAnvilNode
from tests.test_isolation import TestIsolationError, assert_isolated_test_environment, cleanup_isolated_test_app, create_isolated_test_app


def _extract_csrf(html: str) -> str:
    m = re.search(r'<meta\s+name="csrf-token"\s+content="([^"]+)"', html)
    if m:
        return m.group(1)
    m = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
    if m:
        return m.group(1)
    raise AssertionError("CSRF token not found in HTML response.")


def _jpeg_bytes(color: tuple[int, int, int] = (34, 102, 54), with_gps_exif: bool = False) -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGB", (32, 32), color=color)
    if with_gps_exif:
        exif = Image.Exif()
        exif[0x010F] = "SyntheticExifCamera"
        exif[0x8825] = {1: "N", 2: (11.0, 20.0, 30.0), 3: "E", 4: (77.0, 10.0, 15.0)}
        img.save(buf, format="JPEG", exif=exif.tobytes())
    else:
        img.save(buf, format="JPEG")
    return buf.getvalue()


def _pdf_storage(name: str, extra: bytes = b"") -> FileStorage:
    data = (
        b"%PDF-1.4\n1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
        b"2 0 obj << /Type /Pages /Kids [] /Count 0 >> endobj\n"
        + extra
        + b"\ntrailer << /Root 1 0 R >>\n%%EOF\n"
    )
    return FileStorage(stream=io.BytesIO(data), filename=name, content_type="application/pdf")


def _event_hash(event_uuid: str) -> str:
    row = fetch_one("SELECT data_hash FROM blockchain_transactions WHERE event_uuid = %s", (event_uuid,))
    assert row and row.get("data_hash")
    return str(row["data_hash"])


class Day22SecurityHardeningTests(unittest.TestCase):
    """Comprehensive automated security audit & hardening verification against auratrace_test."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.ephemeral_rpc = EphemeralAnvilNode().start()
        cls.app = create_isolated_test_app(rpc_url=cls.ephemeral_rpc.rpc_url)
        cls.w3 = cls.ephemeral_rpc.w3
        assert cls.w3 is not None

        cls.run_tag = uuid.uuid4().hex[:8].upper()
        cls.prefix = f"test_day22_{cls.run_tag.lower()}"
        cls.password = f"D22Sec!{cls.run_tag}#Pass99"
        with cls.app.app_context():
            cls.contract, cls.iso_deploy = deploy_isolated_demo_contract(cls.w3, cls.w3.eth.accounts[0])
            gen_hex = cls.w3.eth.get_block(0)["hash"].hex()
            cls.iso_deploy["deployment_block_hash"] = gen_hex if gen_hex.startswith("0x") else "0x" + gen_hex
            cls.app.config["CONTRACT_ADDRESS"] = cls.iso_deploy["contract_address"]
            cls.admin_addr = cls.w3.eth.accounts[0]

            cls.herbs = fetch_all("SELECT herb_id, herb_name FROM herbs ORDER BY herb_id ASC LIMIT 2")
            assert len(cls.herbs) >= 2

            with db_transaction() as (_c, cur):
                cur.execute("DELETE qr FROM qr_codes qr JOIN products p ON p.product_id = qr.product_id JOIN users u ON u.user_id = p.manufacturer_id WHERE u.email LIKE 'test_day22_%'")
                cur.execute("DELETE bt FROM blockchain_transactions bt JOIN products p ON bt.entity_type = 'product' AND bt.entity_id = p.product_id JOIN users u ON u.user_id = p.manufacturer_id WHERE u.email LIKE 'test_day22_%'")
                cur.execute("DELETE pi FROM product_ingredients pi JOIN products p ON p.product_id = pi.product_id JOIN users u ON u.user_id = p.manufacturer_id WHERE u.email LIKE 'test_day22_%'")
                cur.execute("DELETE p FROM products p JOIN users u ON u.user_id = p.manufacturer_id WHERE u.email LIKE 'test_day22_%'")
                cur.execute("DELETE bt FROM blockchain_transactions bt JOIN herb_batches hb ON bt.batch_code = hb.batch_code JOIN users u ON u.user_id = hb.collector_id WHERE u.email LIKE 'test_day22_%'")
                cur.execute("DELETE qa FROM quality_reports qa JOIN users u ON u.user_id = qa.inspector_id WHERE u.email LIKE 'test_day22_%'")
                cur.execute("DELETE pr FROM processing_records pr JOIN users u ON u.user_id = pr.processor_id WHERE u.email LIKE 'test_day22_%'")
                cur.execute("DELETE ct FROM custody_transfers ct JOIN users u ON u.user_id = ct.from_user_id WHERE u.email LIKE 'test_day22_%'")
                cur.execute("DELETE cr FROM collection_records cr JOIN users u ON u.user_id = cr.collector_id WHERE u.email LIKE 'test_day22_%'")
                cur.execute("DELETE hb FROM herb_batches hb JOIN users u ON u.user_id = hb.collector_id WHERE u.email LIKE 'test_day22_%'")
                cur.execute("DELETE al FROM audit_logs al JOIN users u ON u.user_id = al.actor_user_id WHERE u.email LIKE 'test_day22_%'")
                cur.execute("DELETE wc FROM wallet_challenges wc JOIN users u ON u.user_id = wc.user_id WHERE u.email LIKE 'test_day22_%'")
                cur.execute("DELETE FROM users WHERE email LIKE 'test_day22_%'")

            cls.actors: dict[str, dict] = {}
            for role_key in ("administrator", "farmer_collector", "transporter", "processor", "quality_inspector", "manufacturer"):
                cls.actors[role_key] = cls._make_actor(role_key, f"{cls.prefix}_{role_key}@synthetic.local")

            # Secondary farmer & manufacturer in a separate org for cross-org IDOR assertions
            cls.other_farmer = cls._make_actor("farmer_collector", f"{cls.prefix}_farmer2@synthetic.local")
            cls.other_mfg = cls._make_actor("manufacturer", f"{cls.prefix}_mfg2@synthetic.local")

            cls.pipeline = cls._create_verified_pipeline()

    @classmethod
    def _make_actor(cls, role_key: str, email: str) -> dict:
        acct = Account.create()
        cls.w3.eth.wait_for_transaction_receipt(
            cls.w3.eth.send_transaction({"from": cls.admin_addr, "to": acct.address, "value": cls.w3.to_wei(2, "ether")})
        )
        cls.w3.eth.wait_for_transaction_receipt(
            cls.contract.functions.registerAccount(acct.address, ROLE_ENUM_MAP[role_key]).transact({"from": cls.admin_addr})
        )
        uid = create_user(
            full_name=f"D22 {role_key} {cls.run_tag}",
            email=email,
            role=role_key,
            plain_password=cls.password,
            organization_name=f"D22 Synthetic Org ({email})",
            wallet_address=acct.address,
            approval_status="approved",
            is_active=True,
        )
        return {"user_id": uid, "email": email, "address": acct.address, "key": acct.key.hex(), "role": role_key}

    @classmethod
    def _create_verified_pipeline(cls) -> dict:
        now = datetime.now(timezone.utc).replace(microsecond=0)
        f = cls.actors["farmer_collector"]
        t = cls.actors["transporter"]
        p = cls.actors["processor"]
        q = cls.actors["quality_inspector"]
        m = cls.actors["manufacturer"]

        photo = FileStorage(stream=io.BytesIO(_jpeg_bytes(with_gps_exif=True)), filename="harvest.jpg", content_type="image/jpeg")
        col = register_herb_collection(
            collector_id=f["user_id"],
            form_data={
                "herb_id": str(cls.herbs[0]["herb_id"]),
                "collection_date": (now - timedelta(days=3)).strftime("%Y-%m-%dT%H:%M"),
                "collection_type": "wild_harvested",
                "collection_region": "Nilgiris District, Tamil Nadu",
                "latitude": "11.4123456",
                "longitude": "76.6987654",
                "location_capture_method": "gps",
                "location_accuracy_m": "12.50",
                "location_captured_at": (now - timedelta(days=3)).strftime("%Y-%m-%dT%H:%M"),
                "confirm_gps_origin": "on",
                "original_quantity": "40.000",
                "unit": "kg",
                "notes": "PRIVATE-COLLECTOR-SECRET-NOTE",
                "confirm_accuracy": "on",
            },
            photo_file=photo,
        )
        bid = int(col["batch_id"])
        bcode = col["batch_code"]
        _anchor_isolated_event(
            contract=cls.contract, w3=cls.w3, deploy_ctx=cls.iso_deploy, event_uuid=col["event_uuid"],
            fn_name="registerHerbBatch",
            args=(bcode, col["event_uuid"], cls.herbs[0]["herb_name"], sha256_hex_to_bytes32(col["data_hash"])),
            signer_addr=f["address"], private_key=f["key"], signer_user_id=f["user_id"],
        )

        tr1, errs, _ = initiate_custody_transfer(
            f["user_id"], "farmer_collector",
            {"batch_id": str(bid), "to_user_id": str(t["user_id"]), "transport_vehicle": "D22-TR1", "handover_region": "Erode Hub", "location_capture_method": "manual", "transferred_quantity": "40.000", "unit": "kg", "transfer_notes": "PRIVATE-TRANSFER-NOTE"},
        )
        assert not errs, errs
        tr1_acc, errs, _ = accept_custody_transfer(tr1["transfer_id"], t["user_id"], "transporter")
        assert not errs, errs
        _anchor_isolated_event(
            contract=cls.contract, w3=cls.w3, deploy_ctx=cls.iso_deploy, event_uuid=tr1_acc["event_uuid"],
            fn_name="recordCustodyTransfer",
            args=(bcode, tr1_acc["event_uuid"], t["address"], sha256_hex_to_bytes32(_event_hash(tr1_acc["event_uuid"])), "f2t"),
            signer_addr=f["address"], private_key=f["key"], signer_user_id=f["user_id"],
        )

        tr2, errs, _ = initiate_custody_transfer(
            t["user_id"], "transporter",
            {"batch_id": str(bid), "to_user_id": str(p["user_id"]), "transport_vehicle": "D22-TR2", "handover_region": "Coimbatore Unit", "location_capture_method": "manual", "transferred_quantity": "40.000", "unit": "kg"},
        )
        assert not errs, errs
        tr2_acc, errs, _ = accept_custody_transfer(tr2["transfer_id"], p["user_id"], "processor")
        assert not errs, errs
        _anchor_isolated_event(
            contract=cls.contract, w3=cls.w3, deploy_ctx=cls.iso_deploy, event_uuid=tr2_acc["event_uuid"],
            fn_name="recordCustodyTransfer",
            args=(bcode, tr2_acc["event_uuid"], p["address"], sha256_hex_to_bytes32(_event_hash(tr2_acc["event_uuid"])), "t2p"),
            signer_addr=t["address"], private_key=t["key"], signer_user_id=t["user_id"],
        )

        t_stage = now
        proc_photo = FileStorage(stream=io.BytesIO(_jpeg_bytes((80, 90, 60))), filename="proc.jpg", content_type="image/jpeg")
        pr, errs, _ = record_botanical_processing(p["user_id"], {
            "batch_id": str(bid), "process_type": "drying",
            "facility_location": "D22 Drying Lab",
            "started_at": (t_stage + timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M"),
            "processed_at": (t_stage + timedelta(minutes=2)).strftime("%Y-%m-%dT%H:%M"),
            "input_quantity": "40.000", "output_quantity": "17.500", "unit": "kg",
            "moisture_before_pct": "58.50", "moisture_after_pct": "8.40",
            "remarks": "PRIVATE-PROC-NOTE", "processing_confirmed": "on",
        }, photo_file=proc_photo)
        assert pr and not errs, errs
        _anchor_isolated_event(
            contract=cls.contract, w3=cls.w3, deploy_ctx=cls.iso_deploy, event_uuid=pr["event_uuid"],
            fn_name="recordProcessing",
            args=(bcode, pr["event_uuid"], "drying", sha256_hex_to_bytes32(_event_hash(pr["event_uuid"])), "drying"),
            signer_addr=p["address"], private_key=p["key"], signer_user_id=p["user_id"],
        )

        qa, errs, _ = record_quality_inspection(q["user_id"], {
            "batch_id": str(bid), "laboratory_name": "D22 QA Lab",
            "specification_reference": "API-D22-SPEC",
            "tested_at": (t_stage + timedelta(minutes=3)).strftime("%Y-%m-%dT%H:%M"),
            "overall_status": "passed", "moisture_pct": "8.40", "ash_content_pct": "4.80",
            "heavy_metals_ppm": "0.420", "foreign_matter_pct": "0.15",
            "pesticide_residue_pass": "1", "microbial_pass": "1", "visual_adulteration_pass": "1",
            "acceptance_criteria": "Moisture <= 12%", "remarks": "PRIVATE-QA-REMARK",
            "qa_confirmed": "on",
        }, cert_file=_pdf_storage("coa.pdf"))
        assert qa and not errs, errs
        _anchor_isolated_event(
            contract=cls.contract, w3=cls.w3, deploy_ctx=cls.iso_deploy, event_uuid=qa["event_uuid"],
            fn_name="recordQualityInspection",
            args=(bcode, qa["event_uuid"], True, sha256_hex_to_bytes32(_event_hash(qa["event_uuid"])), "passed"),
            signer_addr=q["address"], private_key=q["key"], signer_user_id=q["user_id"],
        )

        tr3, errs, _ = initiate_custody_transfer(
            p["user_id"], "processor",
            {"batch_id": str(bid), "to_user_id": str(m["user_id"]), "transport_vehicle": "D22-TR3", "handover_region": "Madurai GMP", "location_capture_method": "manual", "transferred_quantity": "17.500", "unit": "kg"},
        )
        assert not errs, errs
        tr3_acc, errs, _ = accept_custody_transfer(tr3["transfer_id"], m["user_id"], "manufacturer")
        assert not errs, errs
        _anchor_isolated_event(
            contract=cls.contract, w3=cls.w3, deploy_ctx=cls.iso_deploy, event_uuid=tr3_acc["event_uuid"],
            fn_name="recordCustodyTransfer",
            args=(bcode, tr3_acc["event_uuid"], m["address"], sha256_hex_to_bytes32(_event_hash(tr3_acc["event_uuid"])), "p2m"),
            signer_addr=p["address"], private_key=p["key"], signer_user_id=p["user_id"],
        )

        prod_photo = FileStorage(stream=io.BytesIO(_jpeg_bytes((100, 120, 70))), filename="prod.jpg", content_type="image/jpeg")
        prod, errs, _ = record_manufactured_product(m["user_id"], {
            "product_name": f"D22 Hardened Blend <script>alert(1)</script> {cls.run_tag}",
            "formulation_type": "Powder", "facility_reference": "D22-GMP",
            "manufactured_at": (t_stage + timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M"),
            "expiry_date": (t_stage + timedelta(days=365)).date().isoformat(),
            "output_quantity": "11.500", "output_unit": "kg",
            "package_count": "46", "net_quantity_per_package": "250.000", "net_package_unit": "g",
            "product_description": "PRIVATE-OR-PUBLIC-DESC", "mfg_confirmed": "on",
        }, ingredient_items=[{"batch_id": str(bid), "quantity": "12.000", "unit": "kg"}], photo_file=prod_photo)
        assert prod and not errs, errs
        _anchor_isolated_event(
            contract=cls.contract, w3=cls.w3, deploy_ctx=cls.iso_deploy, event_uuid=prod["event_uuid"],
            fn_name="registerProduct",
            args=(prod["product_code"], prod["event_uuid"], [bcode], sha256_hex_to_bytes32(_event_hash(prod["event_uuid"]))),
            signer_addr=m["address"], private_key=m["key"], signer_user_id=m["user_id"],
        )

        qr_active = generate_product_qr(product_code=prod["product_code"], manufacturer_user_id=int(m["user_id"]))
        return {
            "batch": col, "transfer": tr1, "processing": pr, "qa": qa, "product": prod, "qr_active": qr_active,
        }

    @classmethod
    def tearDownClass(cls) -> None:
        try:
            with cls.app.app_context():
                with db_transaction() as (_c, cur):
                    cur.execute("DELETE qr FROM qr_codes qr JOIN products p ON p.product_id = qr.product_id JOIN users u ON u.user_id = p.manufacturer_id WHERE u.email LIKE 'test_day22_%'")
                    cur.execute("DELETE bt FROM blockchain_transactions bt JOIN products p ON bt.entity_type = 'product' AND bt.entity_id = p.product_id JOIN users u ON u.user_id = p.manufacturer_id WHERE u.email LIKE 'test_day22_%'")
                    cur.execute("DELETE pi FROM product_ingredients pi JOIN products p ON p.product_id = pi.product_id JOIN users u ON u.user_id = p.manufacturer_id WHERE u.email LIKE 'test_day22_%'")
                    cur.execute("DELETE p FROM products p JOIN users u ON u.user_id = p.manufacturer_id WHERE u.email LIKE 'test_day22_%'")
                    cur.execute("DELETE bt FROM blockchain_transactions bt JOIN herb_batches hb ON bt.batch_code = hb.batch_code JOIN users u ON u.user_id = hb.collector_id WHERE u.email LIKE 'test_day22_%'")
                    cur.execute("DELETE qa FROM quality_reports qa JOIN users u ON u.user_id = qa.inspector_id WHERE u.email LIKE 'test_day22_%'")
                    cur.execute("DELETE pr FROM processing_records pr JOIN users u ON u.user_id = pr.processor_id WHERE u.email LIKE 'test_day22_%'")
                    cur.execute("DELETE ct FROM custody_transfers ct JOIN users u ON u.user_id = ct.from_user_id WHERE u.email LIKE 'test_day22_%'")
                    cur.execute("DELETE cr FROM collection_records cr JOIN users u ON u.user_id = cr.collector_id WHERE u.email LIKE 'test_day22_%'")
                    cur.execute("DELETE hb FROM herb_batches hb JOIN users u ON u.user_id = hb.collector_id WHERE u.email LIKE 'test_day22_%'")
                    cur.execute("DELETE al FROM audit_logs al JOIN users u ON u.user_id = al.actor_user_id WHERE u.email LIKE 'test_day22_%'")
                    cur.execute("DELETE wc FROM wallet_challenges wc JOIN users u ON u.user_id = wc.user_id WHERE u.email LIKE 'test_day22_%'")
                    cur.execute("DELETE FROM users WHERE email LIKE 'test_day22_%'")
        finally:
            cleanup_isolated_test_app(cls.app)
            cls.ephemeral_rpc.stop()

    def _login(self, email: str, password: str | None = None):
        client = self.app.test_client()
        login_html = client.get("/login").get_data(as_text=True)
        resp = client.post(
            "/login",
            data={"csrf_token": _extract_csrf(login_html), "email": email, "password": password or self.password},
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)
        return client

    def test_01_environment_isolation_and_production_config_guards(self) -> None:
        """Fail-closed guards must reject operational DB/RPC/uploads and unsafe ProductionConfig."""
        base = {
            "MYSQL_PORT": 3307, "MYSQL_DATABASE": "auratrace_test",
            "MYSQL_USER": "auratrace_test_user", "MYSQL_PASSWORD": "x",
            "UPLOADS_ROOT": self.app.config["UPLOADS_ROOT"],
            "DEPLOYMENT_META_PATH": self.app.config["DEPLOYMENT_META_PATH"],
            "ETH_RPC_URL": self.ephemeral_rpc.rpc_url,
        }
        for bad_patch in (
            {"MYSQL_DATABASE": "auratrace"},
            {"MYSQL_USER": "root"},
            {"MYSQL_USER": "auratrace_user"},
            {"UPLOADS_ROOT": str(Path("uploads").resolve())},
            {"DEPLOYMENT_META_PATH": str(Path("app/contracts/deployment.json").resolve())},
            {"ETH_RPC_URL": "http://127.0.0.1:8545"},
        ):
            cfg = dict(base)
            cfg.update(bad_patch)
            with self.assertRaises(TestIsolationError):
                assert_isolated_test_environment(cfg, require_isolated_rpc=True)

        class WeakProdConfig(ProductionConfig):
            SECRET_KEY = "dev-placeholder-change-in-env"

        with self.assertRaises(RuntimeError):
            create_app(WeakProdConfig)

        class StrongProdConfig(ProductionConfig):
            SECRET_KEY = "S" * 48
            MYSQL_PASSWORD = "non-empty-test-placeholder"

        prod_app = create_app(StrongProdConfig)
        self.assertFalse(prod_app.debug)
        self.assertFalse(prod_app.testing)
        self.assertTrue(prod_app.config["SESSION_COOKIE_SECURE"])
        self.assertTrue(prod_app.config["SESSION_COOKIE_HTTPONLY"])
        self.assertEqual(prod_app.config["SESSION_COOKIE_SAMESITE"], "Lax")
        self.assertEqual(prod_app.config["MAX_CONTENT_LENGTH"], 8 * 1024 * 1024)

    def test_02_security_response_headers_csp_nonces_and_host_hardening(self) -> None:
        """All responses carry nonce-based CSP (no script unsafe-inline), strict headers, and host checks."""
        anon = self.app.test_client()
        r = anon.get("/")
        self.assertEqual(r.status_code, 200)
        csp = r.headers.get("Content-Security-Policy", "")
        self.assertIn("default-src 'self'", csp)
        self.assertRegex(csp, r"script-src 'self' 'nonce-[A-Za-z0-9_-]+'")
        self.assertNotIn("'unsafe-eval'", csp)
        script_part = csp.split("script-src", 1)[1].split(";", 1)[0]
        self.assertNotIn("'unsafe-inline'", script_part)
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertIn("object-src 'none'", csp)
        self.assertEqual(r.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(r.headers.get("X-Frame-Options"), "DENY")
        self.assertEqual(r.headers.get("Referrer-Policy"), "strict-origin-when-cross-origin")
        self.assertIn("geolocation=(self)", r.headers.get("Permissions-Policy", ""))

        # Host-header & unsolicited X-Forwarded-Host injection must return 400
        self.assertEqual(anon.get("/", headers={"Host": "evil.attacker.invalid"}).status_code, 400)
        self.assertEqual(anon.get("/", headers={"Host": "127.0.0.1:5000", "X-Forwarded-Host": "evil.attacker.invalid"}).status_code, 400)
        json_err = anon.get("/", headers={"Host": "evil.attacker.invalid", "Accept": "application/json"})
        self.assertEqual(json_err.status_code, 400)
        self.assertFalse(json_err.get_json()["ok"])
        self.assertNotIn("Traceback", json_err.get_data(as_text=True))

        # Authenticated HTML responses include Cache-Control: no-store
        farmer = self._login(self.actors["farmer_collector"]["email"])
        dash = farmer.get("/dashboard/farmer")
        self.assertEqual(dash.status_code, 200)
        self.assertIn("no-store", dash.headers.get("Cache-Control", ""))

    def test_03_authentication_session_rotation_rate_limit_and_open_redirect(self) -> None:
        """Enforce scrypt storage, open-redirect blocks, session wipe/revocation, and login throttling."""
        with self.app.app_context():
            user = fetch_one("SELECT user_id, password_hash FROM users WHERE user_id = %s", (self.actors["farmer_collector"]["user_id"],))
        self.assertTrue(str(user["password_hash"]).startswith("scrypt:"))
        self.assertNotIn(self.password, str(user["password_hash"]))

        # Open redirect blocking on external, backslash, and protocol-relative targets
        for bad_next in ("https://evil.example/phish", "//evil.example/phish", "\\\\evil.example"):
            c_redir = self.app.test_client()
            login_page = c_redir.get("/login").get_data(as_text=True)
            resp = c_redir.post(
                "/login",
                data={"csrf_token": _extract_csrf(login_page), "email": self.actors["farmer_collector"]["email"], "password": self.password, "next": bad_next},
                follow_redirects=False,
            )
            self.assertEqual(resp.status_code, 302)
            self.assertTrue(resp.headers["Location"].endswith("/dashboard/farmer"))

        # Pre-existing polluted session data is wiped on login (anti-session-fixation)
        anon = self.app.test_client()
        with anon.session_transaction() as sess:
            sess["pre_fixation_marker"] = "stale-value"
        login_page = anon.get("/login").get_data(as_text=True)
        anon.post("/login", data={"csrf_token": _extract_csrf(login_page), "email": self.actors["farmer_collector"]["email"], "password": self.password})
        with anon.session_transaction() as sess:
            self.assertNotIn("pre_fixation_marker", sess)
            self.assertEqual(sess["user_id"], self.actors["farmer_collector"]["user_id"])

        # POST-only logout requires CSRF and clears session
        self.assertEqual(anon.get("/logout").status_code, 405)
        dash_html = anon.get("/dashboard/farmer").get_data(as_text=True)
        self.assertEqual(anon.post("/logout", data={"csrf_token": _extract_csrf(dash_html)}).status_code, 302)
        self.assertEqual(anon.get("/dashboard/farmer").status_code, 302)

        # Suspension immediately invalidates active authenticated session via session_version
        with self.app.app_context():
            susp_actor = self._make_actor("transporter", f"{self.prefix}_susp@synthetic.local")
        susp_client = self._login(susp_actor["email"])
        self.assertEqual(susp_client.get("/dashboard/transporter").status_code, 200)
        with self.app.app_context():
            suspend_stakeholder(
                susp_actor["user_id"],
                self.actors["administrator"]["user_id"],
                "Day 22 revocation check",
            )
        self.assertEqual(susp_client.get("/dashboard/transporter").status_code, 302)

        # Login rate limiter enforces 429 after threshold
        login_rate_limiter.clear_all()
        brute = self.app.test_client()
        for idx in range(int(self.app.config["LOGIN_MAX_ATTEMPTS"]) + 1):
            html = brute.get("/login").get_data(as_text=True)
            r = brute.post("/login", data={"csrf_token": _extract_csrf(html), "email": f"no_user_{self.run_tag}@synthetic.local", "password": "Wrong!Password9"})
            if idx < int(self.app.config["LOGIN_MAX_ATTEMPTS"]):
                self.assertEqual(r.status_code, 401)
            else:
                self.assertEqual(r.status_code, 429)
        login_rate_limiter.clear_all()

    def test_04_rbac_and_cross_organization_idor_protection(self) -> None:
        """All 6 roles strictly block unauthorized cross-role and cross-org record access."""
        bcode = self.pipeline["batch"]["batch_code"]
        tr_id = self.pipeline["transfer"]["transfer_id"]
        pr_id = self.pipeline["processing"]["processing_id"]
        qa_id = self.pipeline["qa"]["report_id"]
        pcode = self.pipeline["product"]["product_code"]

        # Cross-org farmer cannot view/download batch, photo, or integrity page of primary farmer
        f2 = self._login(self.other_farmer["email"])
        for url in (f"/farmer/batches/{bcode}", f"/farmer/batches/{bcode}/photo", f"/integrity/batches/{bcode}"):
            res = f2.get(url)
            self.assertEqual(res.status_code, 403, url)
            self.assertNotIn("PRIVATE-COLLECTOR-SECRET-NOTE", res.get_data(as_text=True))

        # Cross-org manufacturer cannot view product, photo, QR preview/download, or generate/revoke QR
        m2 = self._login(self.other_mfg["email"])
        for url in (
            f"/manufacturer/products/{pcode}",
            f"/manufacturer/products/{pcode}/photo",
            f"/manufacturer/products/{pcode}/qr/label",
            f"/manufacturer/products/{pcode}/qr/preview/png",
            f"/manufacturer/products/{pcode}/qr/download/svg",
            "/admin/audit-logs",
        ):
            self.assertEqual(m2.get(url).status_code, 403, url)

        # Cross-role access to private records returns 403
        trans = self._login(self.actors["transporter"]["email"])
        self.assertEqual(trans.get(f"/processor/processing/{pr_id}").status_code, 403)
        self.assertEqual(trans.get(f"/processor/processing/{pr_id}/photo").status_code, 403)
        self.assertEqual(trans.get(f"/quality/reports/{qa_id}").status_code, 403)
        self.assertEqual(trans.get(f"/quality/reports/{qa_id}/certificate").status_code, 403)
        self.assertEqual(trans.get("/admin/users").status_code, 403)

        # Even quality inspector cannot download another farmer's private photo or view custody transfer
        qi = self._login(self.actors["quality_inspector"]["email"])
        self.assertEqual(qi.get(f"/farmer/batches/{bcode}/photo").status_code, 403)
        self.assertEqual(qi.get(f"/custody/transfers/{tr_id}").status_code, 403)

        # Unauthenticated status endpoint fails closed when not debug & local admin
        with self.app.test_client() as anon:
            orig_dbg, orig_tst = self.app.debug, self.app.testing
            try:
                self.app.debug = False
                self.app.testing = False
                self.assertEqual(anon.get("/status").status_code, 403)
                health_res = anon.get("/health").get_json()
                self.assertNotIn("mysql", health_res)
                self.assertNotIn("blockchain", health_res)
            finally:
                self.app.debug, self.app.testing = orig_dbg, orig_tst

    def test_05_sql_injection_xss_escaping_csrf_and_business_logic_limits(self) -> None:
        """SQLi payloads stay parameterized, XSS escapes cleanly, CSRF is enforced, and dry-matter/QA rules hold."""
        admin = self._login(self.actors["administrator"]["email"])
        sqli = "' OR '1'='1' -- "
        res_sqli = admin.get(f"/admin/users?search={sqli}")
        self.assertEqual(res_sqli.status_code, 200)
        sqli_body = res_sqli.get_data(as_text=True)
        self.assertNotIn(self.actors["farmer_collector"]["email"], sqli_body)
        self.assertNotIn("Traceback", sqli_body)

        # CSRF missing on POST mutation must fail with 400
        farmer = self._login(self.actors["farmer_collector"]["email"])
        no_csrf = farmer.post("/farmer/batches/new", data={"quantity": "10"})
        self.assertEqual(no_csrf.status_code, 400)

        # XSS payload stored in product_name renders HTML-escaped in manufacturer & public consumer HTML
        mfg = self._login(self.actors["manufacturer"]["email"])
        prod_html = mfg.get(f"/manufacturer/products/{self.pipeline['product']['product_code']}").get_data(as_text=True)
        self.assertNotIn("<script>alert(1)</script>", prod_html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", prod_html)

        # Invalid business quantities & coordinates rejected server-side
        with self.app.app_context():
            with self.assertRaises(CollectionValidationError) as ctx_err:
                register_herb_collection(
                    collector_id=self.actors["farmer_collector"]["user_id"],
                    form_data={
                        "herb_id": str(self.herbs[0]["herb_id"]),
                        "collection_date": "2026-12-18T10:00",
                        "collection_type": "cultivated",
                        "collection_region": "Erode",
                        "latitude": "95.000",
                        "longitude": "77.000",
                        "location_capture_method": "manual",
                        "original_quantity": "NaN",
                        "unit": "kg",
                        "confirm_accuracy": "on",
                    },
                )
            self.assertGreaterEqual(len(ctx_err.exception.errors), 2)

            # Dry-matter impossible gain rejected even when output_quantity <= input_quantity
            now = datetime.now(timezone.utc).replace(microsecond=0)
            f = self.actors["farmer_collector"]
            t = self.actors["transporter"]
            p = self.actors["processor"]
            b2 = register_herb_collection(
                collector_id=f["user_id"],
                form_data={
                    "herb_id": str(self.herbs[1]["herb_id"]),
                    "collection_date": (now - timedelta(days=2)).strftime("%Y-%m-%dT%H:%M"),
                    "collection_type": "cultivated",
                    "collection_region": "Erode",
                    "latitude": "11.3000", "longitude": "77.7000",
                    "location_capture_method": "manual", "original_quantity": "40.000", "unit": "kg",
                    "confirm_accuracy": "on",
                },
            )
            tr_a, _, _ = initiate_custody_transfer(
                f["user_id"], "farmer_collector",
                {"batch_id": str(b2["batch_id"]), "to_user_id": str(t["user_id"]), "transport_vehicle": "D22-N1", "handover_region": "Hub", "location_capture_method": "manual", "transferred_quantity": "40.000", "unit": "kg"},
            )
            accept_custody_transfer(tr_a["transfer_id"], t["user_id"], "transporter")
            tr_b, _, _ = initiate_custody_transfer(
                t["user_id"], "transporter",
                {"batch_id": str(b2["batch_id"]), "to_user_id": str(p["user_id"]), "transport_vehicle": "D22-N2", "handover_region": "Lab", "location_capture_method": "manual", "transferred_quantity": "40.000", "unit": "kg"},
            )
            accept_custody_transfer(tr_b["transfer_id"], p["user_id"], "processor")

            _, errs_dm, _ = record_botanical_processing(
                p["user_id"],
                {
                    "batch_id": str(b2["batch_id"]), "process_type": "drying",
                    "facility_location": "Unit A",
                    "started_at": now.strftime("%Y-%m-%dT%H:%M"),
                    "processed_at": (now + timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M"),
                    "input_quantity": "40.000", "output_quantity": "32.000", "unit": "kg",
                    "moisture_before_pct": "60.00", "moisture_after_pct": "10.00",
                    "processing_confirmed": "on",
                },
            )
            self.assertTrue(any("dry-matter" in e.lower() for e in errs_dm), errs_dm)

    def test_06_file_upload_malware_placeholder_traversal_and_exif_stripping(self) -> None:
        """Reject spoofed SVG/HTML/PHP files, PDF JS actions, oversized payloads, and strip EXIF GPS tags."""
        for bad_name, bad_bytes, allow_pdf in (
            ("fake.jpg", b"<svg onload=alert(1)></svg>", False),
            ("shell.php.jpg", b"<?php system($_GET['x']); ?>", False),
            ("empty.png", b"", False),
            ("js_evil.pdf", _pdf_storage("e.pdf", b"/OpenAction << /S /JavaScript /JS (app.alert(1)) >>").stream.read(), True),
        ):
            fs = FileStorage(stream=io.BytesIO(bad_bytes), filename=bad_name)
            with self.assertRaises(Exception, msg=bad_name):
                sanitize_and_prepare_photo(fs, subdir="certificates" if allow_pdf else "collections", allow_pdf=allow_pdf)

        with self.app.app_context():
            # Path traversal cannot escape uploads root
            self.assertIsNone(resolve_safe_photo_path("collections/../../app/config.py"))
            self.assertIsNone(resolve_safe_photo_path("collections/not-hex.jpg"))

        # EXIF GPS tag stripped on persisted collection image
        farmer = self._login(self.actors["farmer_collector"]["email"])
        resp_photo = farmer.get(f"/farmer/batches/{self.pipeline['batch']['batch_code']}/photo")
        self.assertEqual(resp_photo.status_code, 200)
        self.assertEqual(resp_photo.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertIn("no-store", resp_photo.headers.get("Cache-Control", ""))
        loaded = Image.open(io.BytesIO(resp_photo.data))
        self.assertNotIn(0x8825, loaded.getexif())

        # QA PDF download enforces attachment, nosniff, no-store, and strict sandbox CSP
        qi = self._login(self.actors["quality_inspector"]["email"])
        resp_pdf = qi.get(f"/quality/reports/{self.pipeline['qa']['report_id']}/certificate")
        self.assertEqual(resp_pdf.status_code, 200)
        self.assertIn("attachment", resp_pdf.headers.get("Content-Disposition", ""))
        self.assertEqual(resp_pdf.headers.get("Content-Security-Policy"), "default-src 'none'; sandbox")
        self.assertEqual(resp_pdf.headers.get("X-Content-Type-Options"), "nosniff")

        # HTTP > 8 MiB rejected with 413 cleanly
        big_buf = io.BytesIO(b"A" * (8 * 1024 * 1024 + 512))
        html = farmer.get("/farmer/batches/new").get_data(as_text=True)
        resp_413 = farmer.post("/farmer/batches/new", data={"csrf_token": _extract_csrf(html), "collection_photo": (big_buf, "big.jpg")}, content_type="multipart/form-data")
        self.assertEqual(resp_413.status_code, 413)

    def test_07_blockchain_wallet_governance_rate_limit_and_tamper_protection(self) -> None:
        """Verify EIP-191 replay protection, expiry, deployment binding, wallet throttle, and retained protection."""
        with self.app.app_context():
            actor = self._make_actor("manufacturer", f"{self.prefix}_wtest@synthetic.local")
            wallet_acct = Account.create()
            uid = actor["user_id"]

            ch = create_wallet_challenge(user_id=uid, wallet_address=wallet_acct.address, ip_address="127.0.0.1")
            sig = Account.sign_message(encode_defunct(text=ch["message_text"]), private_key=wallet_acct.key.hex()).signature.hex()
            outcome = verify_wallet_challenge(user_id=uid, challenge_uuid=ch["challenge_uuid"], signature_hex=sig, ip_address="127.0.0.1")
            self.assertEqual(outcome["wallet_governance_state"], "ownership_verified")

            # One-time challenge replay must fail
            with self.assertRaises(WalletGovernanceError):
                verify_wallet_challenge(user_id=uid, challenge_uuid=ch["challenge_uuid"], signature_hex=sig, ip_address="127.0.0.1")

            # Expired challenge rejected
            ch2 = create_wallet_challenge(user_id=uid, wallet_address=wallet_acct.address, ip_address="127.0.0.1")
            with db_transaction() as (_c, cur):
                cur.execute("UPDATE wallet_challenges SET expires_at = %s WHERE challenge_uuid = %s", (datetime(2020, 1, 1, 0, 0, 0), ch2["challenge_uuid"]))
            sig2 = Account.sign_message(encode_defunct(text=ch2["message_text"]), private_key=wallet_acct.key.hex()).signature.hex()
            with self.assertRaises(WalletGovernanceError):
                verify_wallet_challenge(user_id=uid, challenge_uuid=ch2["challenge_uuid"], signature_hex=sig2, ip_address="127.0.0.1")

        # Wallet endpoint rate limit returns 429 after 20 rapid challenge posts
        wallet_rate_limiter.clear_all()
        wclient = self._login(actor["email"])
        whtml = wclient.get("/wallet/").get_data(as_text=True)
        csrf_tok = _extract_csrf(whtml)
        statuses = []
        for _ in range(22):
            r = wclient.post("/wallet/challenge", json={"wallet_address": wallet_acct.address}, headers={"X-CSRFToken": csrf_tok})
            statuses.append(r.status_code)
        self.assertEqual(statuses[-1], 429)
        wallet_rate_limiter.clear_all()

        # Tamper simulation guard MUST block Day 16, Day 21 superseded, and Day 21 corrected datasets
        with self.app.app_context():
            for protected_batch in ("AT-HB-20261207-761E48", "AT-HB-20261220-4587F0", "AT-HB-20261220-81214F", "AT-HB-20261220-0D4F6B"):
                with self.assertRaises(TamperDemoGuardError):
                    assert_isolated_tamper_target(batch_code=protected_batch)
            for protected_prod in ("AT-PD-20261207-B134E3", "AT-PD-20261220-3C2BC3", "AT-PD-20261220-4C7170"):
                with self.assertRaises(TamperDemoGuardError):
                    assert_isolated_tamper_target(product_code=protected_prod)
            for protected_email in ("day21_manufacturer@auratrace.demo", "day21_corr_manufacturer@auratrace.demo"):
                with self.assertRaises(TamperDemoGuardError):
                    assert_isolated_tamper_target(email=protected_email)

    def test_08_public_consumer_portal_qr_throttling_and_error_safety(self) -> None:
        """Consumer portal masks private GPS/notes/secrets, handles 410 revocation, 404 unknown, and 429 throttle."""
        anon = self.app.test_client()
        token = self.pipeline["qr_active"]["qr_token"]

        public_verify_rate_limiter.clear_all()
        res_ok = anon.get(f"/verify/qr/{token}")
        self.assertEqual(res_ok.status_code, 200)
        body = res_ok.get_data(as_text=True)
        self.assertNotIn("11.4123456", body)
        self.assertNotIn("76.6987654", body)
        self.assertNotIn("PRIVATE-COLLECTOR-SECRET-NOTE", body)
        self.assertNotIn("PRIVATE-QA-REMARK", body)
        self.assertNotIn("<script>alert(1)</script>", body)

        # Unknown & malformed tokens return 404
        self.assertEqual(anon.get("/verify/qr/ATQR-000000000000000000000000").status_code, 404)
        self.assertEqual(anon.get("/verify/qr/invalid-format").status_code, 404)

        # Revoke test product QR and confirm HTTP 410
        with self.app.app_context():
            revoke_product_qr(
                product_code=self.pipeline["product"]["product_code"],
                manufacturer_user_id=int(self.actors["manufacturer"]["user_id"]),
                reason="Day 22 security test revocation",
                replace=False,
            )
        self.assertEqual(anon.get(f"/verify/qr/{token}").status_code, 410)

        # Throttle verification endpoint on isolated test app
        orig_cap = self.app.config.get("PUBLIC_VERIFY_MAX_ATTEMPTS", 120)
        try:
            self.app.config["PUBLIC_VERIFY_MAX_ATTEMPTS"] = 4
            public_verify_rate_limiter.clear_all()
            for _ in range(4):
                self.assertIn(anon.get("/verify").status_code, (200,))
            self.assertEqual(anon.get("/verify").status_code, 429)
        finally:
            self.app.config["PUBLIC_VERIFY_MAX_ATTEMPTS"] = orig_cap
            public_verify_rate_limiter.clear_all()

    def test_09_isolated_backup_and_recovery_fail_closed_checks(self) -> None:
        """Verify copied startup script refuses missing/corrupted/unbootstrapped state files without touching primary."""
        src_script = Path("blockchain/scripts/start_anvil_primary.ps1").resolve()
        self.assertTrue(src_script.exists())

        with tempfile.TemporaryDirectory(prefix="auratrace_anvil_guard_") as tmp:
            tmp_bc = Path(tmp) / "blockchain"
            scripts_dir = tmp_bc / "scripts"
            state_dir = tmp_bc / "anvil_state"
            scripts_dir.mkdir(parents=True)
            state_dir.mkdir(parents=True)

            # Copy startup script substituting an unused test port only inside temp copy
            test_script = scripts_dir / "start_anvil_primary.ps1"
            test_script.write_text(
                src_script.read_text(encoding="utf-8").replace("8545", "18549"),
                encoding="utf-8",
            )

            # Case 1: No .initialized marker & no -Bootstrap -> fail closed
            r_no_boot = subprocess.run(
                ["powershell", "-ExecutionPolicy", "Bypass", "-File", str(test_script), "-Foreground"],
                capture_output=True, text=True, timeout=15,
            )
            self.assertNotEqual(r_no_boot.returncode, 0)
            self.assertIn("FAIL-CLOSED:", r_no_boot.stderr + r_no_boot.stdout)

            # Case 2: .initialized present, primary_state.json missing -> fail closed
            (state_dir / ".initialized").write_text('{"chain_id":31337}', encoding="utf-8")
            r_missing = subprocess.run(
                ["powershell", "-ExecutionPolicy", "Bypass", "-File", str(test_script), "-Foreground"],
                capture_output=True, text=True, timeout=15,
            )
            self.assertNotEqual(r_missing.returncode, 0)
            self.assertIn("FAIL-CLOSED:", r_missing.stderr + r_missing.stdout)

            # Case 3: Truncated <64 byte state file -> fail closed
            (state_dir / "primary_state.json").write_text("{}", encoding="utf-8")
            r_trunc = subprocess.run(
                ["powershell", "-ExecutionPolicy", "Bypass", "-File", str(test_script), "-Foreground"],
                capture_output=True, text=True, timeout=15,
            )
            self.assertNotEqual(r_trunc.returncode, 0)
            self.assertIn("FAIL-CLOSED:", r_trunc.stderr + r_trunc.stdout)

            # Case 4: Corrupted non-JSON >64 byte state file -> fail closed
            (state_dir / "primary_state.json").write_text("{corrupt_json:" * 12, encoding="utf-8")
            r_corrupt = subprocess.run(
                ["powershell", "-ExecutionPolicy", "Bypass", "-File", str(test_script), "-Foreground"],
                capture_output=True, text=True, timeout=15,
            )
            self.assertNotEqual(r_corrupt.returncode, 0)
            self.assertIn("FAIL-CLOSED:", r_corrupt.stderr + r_corrupt.stdout)

        # Verify Day 22 backup manifest SHA-256 integrity on disk
        manifest_path = Path("backups/day22_pre_audit_checkpoint/manifest.json")
        self.assertTrue(manifest_path.exists())
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        for fname, expected_sha in manifest["sha256"].items():
            fpath = manifest_path.parent / fname
            self.assertTrue(fpath.exists())
            self.assertEqual(hashlib.sha256(fpath.read_bytes()).hexdigest(), expected_sha)


if __name__ == "__main__":
    unittest.main()
