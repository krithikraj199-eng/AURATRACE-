"""Day 19: Product QR Code Generation, Pixel Decoding, Revocation, Concurrency, Labels & Public Verification Tests.

All tests execute exclusively on isolated `test_day19_*` fixtures and isolated
AuraTraceRegistry contract deployments without mutating retained demo data or
primary application registry counters.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import hashlib
import io
from pathlib import Path
import re
import unittest
import uuid

from eth_account import Account
from PIL import Image
from werkzeug.datastructures import FileStorage

from app.blockchain import ROLE_ENUM_MAP, load_registry_abi, sha256_hex_to_bytes32
from app.config import Config
from tests.blockchain_test_utils import EphemeralAnvilNode, make_w3_for_rpc
from tests.test_isolation import cleanup_isolated_test_app, create_isolated_test_app
from app.db import db_transaction, fetch_all, fetch_one
from app.models.users import create_user
from app.services.collection_service import register_herb_collection
from app.services.custody_service import accept_custody_transfer, initiate_custody_transfer
from app.services.manufacturing_service import record_manufactured_product
from app.services.processing_service import record_botanical_processing
from app.services.quality_service import record_quality_inspection
from app.services.qr_service import (
    QR_TOKEN_RE,
    QrServiceError,
    decode_qr_png_bytes,
    generate_product_qr,
    get_qr_root,
    get_validated_public_base_url,
    resolve_safe_qr_path,
    revoke_product_qr,
    verify_qr_svg_bytes,
)
from app.services.tamper_demo_service import _anchor_isolated_event, deploy_isolated_demo_contract
from app.services.upload_security import get_uploads_root


def _jpeg_upload(name: str, color: tuple[int, int, int]) -> FileStorage:
    buf = io.BytesIO()
    Image.new("RGB", (24, 24), color=color).save(buf, format="JPEG")
    buf.seek(0)
    return FileStorage(stream=buf, filename=name, content_type="image/jpeg")


def _pdf_upload(name: str, tag: bytes) -> FileStorage:
    data = (
        b"%PDF-1.4\n1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
        b"2 0 obj << /Type /Pages /Kids [] /Count 0 >> endobj\n"
        b"% " + tag + b"\ntrailer << /Root 1 0 R >>\n%%EOF\n"
    )
    return FileStorage(stream=io.BytesIO(data), filename=name, content_type="application/pdf")


def _event_hash(event_uuid: str) -> str:
    row = fetch_one("SELECT data_hash FROM blockchain_transactions WHERE event_uuid = %s", (event_uuid,))
    assert row and row.get("data_hash")
    return str(row["data_hash"])


def _extract_csrf(html: str) -> str:
    m = re.search(r'name="csrf-token"\s+content="([^"]+)"|name="csrf_token"[^>]*value="([^"]+)"', html)
    assert m is not None, "CSRF token missing from HTML"
    return m.group(1) or m.group(2)


class Day19QrTests(unittest.TestCase):
    """Comprehensive verification of Day 19 QR generation, decoding, revocation, labels, and public landing."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.ephemeral_rpc = EphemeralAnvilNode().start()
        cls.app = create_isolated_test_app(rpc_url=cls.ephemeral_rpc.rpc_url)
        cls.ctx = cls.app.app_context()
        cls.ctx.push()

        cls.http_app = create_isolated_test_app(
            rpc_url=cls.ephemeral_rpc.rpc_url,
            uploads_root=cls.app.config["UPLOADS_ROOT"],
            deployment_meta_path=cls.app.config["DEPLOYMENT_META_PATH"],
        )

        cls.run_tag = uuid.uuid4().hex[:8].upper()
        cls.prefix = f"test_day19_{cls.run_tag.lower()}"
        cls.password = f"D19Test!{cls.run_tag}#Pass12"
        cls.created_user_ids: list[int] = []
        cls.created_batch_ids: list[int] = []
        cls.created_product_ids: list[int] = []
        cls.created_files: list[Path] = []

        cls.orig_rpc_url = cls.app.config["ETH_RPC_URL"]
        cls.primary_w3 = make_w3_for_rpc(Config.ETH_RPC_URL)
        cls.primary_contract = (
            cls.primary_w3.eth.contract(address=Config.CONTRACT_ADDRESS, abi=load_registry_abi())
            if cls.primary_w3.is_connected() and Config.CONTRACT_ADDRESS
            else None
        )
        cls.primary_counts_before = list(cls.primary_contract.functions.getTotalCounts().call()) if cls.primary_contract else None
        cls.primary_block_before = int(cls.primary_w3.eth.block_number) if cls.primary_contract else None
        cls.w3 = cls.ephemeral_rpc.w3

        cls.contract, cls.iso_deploy = deploy_isolated_demo_contract(cls.w3, cls.w3.eth.accounts[0])
        cls.app.config["CONTRACT_ADDRESS"] = cls.iso_deploy["contract_address"]
        cls.http_app.config["CONTRACT_ADDRESS"] = cls.iso_deploy["contract_address"]
        cls.admin_addr = cls.w3.eth.accounts[0]

        herbs = fetch_all("SELECT herb_id, herb_name FROM herbs ORDER BY herb_id ASC LIMIT 1")
        assert herbs
        cls.herb = herbs[0]

        # Create isolated 5-role pipeline + second manufacturer + admin
        cls.actors: dict[str, dict] = {}
        for role_key in (
            "administrator",
            "farmer_collector",
            "transporter",
            "processor",
            "quality_inspector",
            "manufacturer",
            "other_manufacturer",
        ):
            real_role = "manufacturer" if role_key == "other_manufacturer" else role_key
            acct = Account.create()
            cls.w3.eth.wait_for_transaction_receipt(
                cls.w3.eth.send_transaction({"from": cls.admin_addr, "to": acct.address, "value": cls.w3.to_wei(2, "ether")})
            )
            cls.w3.eth.wait_for_transaction_receipt(
                cls.contract.functions.registerAccount(acct.address, ROLE_ENUM_MAP[real_role]).transact({"from": cls.admin_addr})
            )
            uid = create_user(
                full_name=f"Test D19 {role_key} {cls.run_tag}",
                email=f"{cls.prefix}_{role_key}@synthetic.local",
                role=real_role,
                plain_password=cls.password,
                organization_name=f"Test D19 Botanical Works ({role_key})",
                wallet_address=acct.address,
                approval_status="approved",
                is_active=True,
            )
            cls.created_user_ids.append(uid)
            cls.actors[role_key] = {
                "user_id": uid,
                "email": f"{cls.prefix}_{role_key}@synthetic.local",
                "address": acct.address,
                "key": acct.key.hex(),
            }

        # Build & anchor complete herb batch + 3 isolated products
        cls.batch = cls._build_full_batch()
        cls.prod_1 = cls._create_anchored_product(suffix="1", qty="5.000", form="Powder")
        cls.prod_2 = cls._create_anchored_product(suffix="2", qty="5.000", form="Capsule")
        cls.prod_3 = cls._create_anchored_product(suffix="3", qty="5.000", form="Extract")

    @classmethod
    def _build_full_batch(cls) -> dict:
        now = datetime.now(timezone.utc).replace(microsecond=0)
        col = register_herb_collection(
            collector_id=cls.actors["farmer_collector"]["user_id"],
            form_data={
                "herb_id": str(cls.herb["herb_id"]),
                "collection_type": "wild_harvested",
                "collection_date": (now - timedelta(days=2)).strftime("%Y-%m-%dT%H:%M"),
                "original_quantity": "50.000",
                "unit": "kg",
                "location_capture_method": "manual",
                "latitude": "11.0168123",
                "longitude": "76.9558456",
                "collection_region": "Nilgiri Secret District D19",
                "notes": "Isolated D19 wild harvest batch.",
                "confirm_accuracy": "on",
            },
            photo_file=_jpeg_upload(f"d19_col_{cls.run_tag}.jpg", (24, 80, 50)),
        )
        bid = int(col["batch_id"])
        bcode = col["batch_code"]
        cls.created_batch_ids.append(bid)
        if col.get("photo_path"):
            cls.created_files.append(get_uploads_root() / col["photo_path"])

        _anchor_isolated_event(
            contract=cls.contract,
            w3=cls.w3,
            deploy_ctx=cls.iso_deploy,
            event_uuid=col["event_uuid"],
            fn_name="registerHerbBatch",
            args=(bcode, col["event_uuid"], cls.herb["herb_name"], sha256_hex_to_bytes32(col["data_hash"])),
            signer_addr=cls.actors["farmer_collector"]["address"],
            private_key=cls.actors["farmer_collector"]["key"],
            signer_user_id=cls.actors["farmer_collector"]["user_id"],
        )

        tr1, _, _ = initiate_custody_transfer(
            cls.actors["farmer_collector"]["user_id"],
            "farmer_collector",
            {
                "batch_id": str(bid),
                "to_user_id": str(cls.actors["transporter"]["user_id"]),
                "transport_vehicle": "D19-TRK-01",
                "handover_region": "D19 Hub",
                "location_capture_method": "manual",
                "transferred_quantity": "50.000",
                "unit": "kg",
            },
        )
        tr1_acc, _, _ = accept_custody_transfer(tr1["transfer_id"], cls.actors["transporter"]["user_id"], "transporter")
        _anchor_isolated_event(
            contract=cls.contract, w3=cls.w3, deploy_ctx=cls.iso_deploy, event_uuid=tr1_acc["event_uuid"],
            fn_name="recordCustodyTransfer",
            args=(bcode, tr1_acc["event_uuid"], cls.actors["transporter"]["address"], sha256_hex_to_bytes32(_event_hash(tr1_acc["event_uuid"])), "f2t"),
            signer_addr=cls.actors["farmer_collector"]["address"], private_key=cls.actors["farmer_collector"]["key"],
            signer_user_id=cls.actors["farmer_collector"]["user_id"],
        )

        tr2, _, _ = initiate_custody_transfer(
            cls.actors["transporter"]["user_id"],
            "transporter",
            {
                "batch_id": str(bid),
                "to_user_id": str(cls.actors["processor"]["user_id"]),
                "transport_vehicle": "D19-TRK-02",
                "handover_region": "D19 Processing Unit",
                "location_capture_method": "manual",
                "transferred_quantity": "50.000",
                "unit": "kg",
            },
        )
        tr2_acc, _, _ = accept_custody_transfer(tr2["transfer_id"], cls.actors["processor"]["user_id"], "processor")
        _anchor_isolated_event(
            contract=cls.contract, w3=cls.w3, deploy_ctx=cls.iso_deploy, event_uuid=tr2_acc["event_uuid"],
            fn_name="recordCustodyTransfer",
            args=(bcode, tr2_acc["event_uuid"], cls.actors["processor"]["address"], sha256_hex_to_bytes32(_event_hash(tr2_acc["event_uuid"])), "t2p"),
            signer_addr=cls.actors["transporter"]["address"], private_key=cls.actors["transporter"]["key"],
            signer_user_id=cls.actors["transporter"]["user_id"],
        )

        t_stage = datetime.now(timezone.utc).replace(microsecond=0)
        proc, errs_p, _ = record_botanical_processing(
            cls.actors["processor"]["user_id"],
            {
                "batch_id": str(bid),
                "process_type": "drying",
                "facility_location": "D19 Drying Unit",
                "started_at": (t_stage + timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M"),
                "processed_at": (t_stage + timedelta(minutes=2)).strftime("%Y-%m-%dT%H:%M"),
                "input_quantity": "50.000",
                "output_quantity": "35.000",
                "unit": "kg",
                "processing_confirmed": "on",
            },
            photo_file=_jpeg_upload(f"d19_proc_{cls.run_tag}.jpg", (90, 70, 40)),
        )
        assert proc and not errs_p, errs_p
        pr_row = fetch_one("SELECT photo_path FROM processing_records WHERE batch_id = %s", (bid,))
        if pr_row and pr_row.get("photo_path"):
            cls.created_files.append(get_uploads_root() / pr_row["photo_path"])
        _anchor_isolated_event(
            contract=cls.contract, w3=cls.w3, deploy_ctx=cls.iso_deploy, event_uuid=proc["event_uuid"],
            fn_name="recordProcessing",
            args=(bcode, proc["event_uuid"], "drying", sha256_hex_to_bytes32(_event_hash(proc["event_uuid"])), "drying"),
            signer_addr=cls.actors["processor"]["address"], private_key=cls.actors["processor"]["key"],
            signer_user_id=cls.actors["processor"]["user_id"],
        )

        qa, errs_q, _ = record_quality_inspection(
            cls.actors["quality_inspector"]["user_id"],
            {
                "batch_id": str(bid),
                "laboratory_name": "D19 Synthetic QA Lab",
                "specification_reference": "API-D19-SYNTHETIC",
                "acceptance_criteria": "Moisture <= 12%, Metals <= 10 ppm",
                "overall_status": "passed",
                "tested_at": (t_stage + timedelta(minutes=3)).strftime("%Y-%m-%dT%H:%M"),
                "moisture_pct": "8.00",
                "ash_content_pct": "4.50",
                "heavy_metals_ppm": "0.300",
                "foreign_matter_pct": "0.10",
                "pesticide_residue_pass": "1",
                "microbial_pass": "1",
                "visual_adulteration_pass": "1",
                "qa_confirmed": "on",
            },
            cert_file=_pdf_upload(f"d19_coa_{cls.run_tag}.pdf", cls.run_tag.encode()),
        )
        assert qa and not errs_q, errs_q
        qr_row = fetch_one("SELECT certificate_path FROM quality_reports WHERE batch_id = %s", (bid,))
        if qr_row and qr_row.get("certificate_path"):
            cls.created_files.append(get_uploads_root() / qr_row["certificate_path"])
        _anchor_isolated_event(
            contract=cls.contract, w3=cls.w3, deploy_ctx=cls.iso_deploy, event_uuid=qa["event_uuid"],
            fn_name="recordQualityInspection",
            args=(bcode, qa["event_uuid"], True, sha256_hex_to_bytes32(_event_hash(qa["event_uuid"])), "passed"),
            signer_addr=cls.actors["quality_inspector"]["address"], private_key=cls.actors["quality_inspector"]["key"],
            signer_user_id=cls.actors["quality_inspector"]["user_id"],
        )

        tr3, _, _ = initiate_custody_transfer(
            cls.actors["processor"]["user_id"],
            "processor",
            {
                "batch_id": str(bid),
                "to_user_id": str(cls.actors["manufacturer"]["user_id"]),
                "transport_vehicle": "D19-TRK-03",
                "handover_region": "D19 Mfg Dock",
                "location_capture_method": "manual",
                "transferred_quantity": "35.000",
                "unit": "kg",
            },
        )
        tr3_acc, _, _ = accept_custody_transfer(tr3["transfer_id"], cls.actors["manufacturer"]["user_id"], "manufacturer")
        _anchor_isolated_event(
            contract=cls.contract, w3=cls.w3, deploy_ctx=cls.iso_deploy, event_uuid=tr3_acc["event_uuid"],
            fn_name="recordCustodyTransfer",
            args=(bcode, tr3_acc["event_uuid"], cls.actors["manufacturer"]["address"], sha256_hex_to_bytes32(_event_hash(tr3_acc["event_uuid"])), "p2m"),
            signer_addr=cls.actors["processor"]["address"], private_key=cls.actors["processor"]["key"],
            signer_user_id=cls.actors["processor"]["user_id"],
        )
        return {"batch_id": bid, "batch_code": bcode}

    @classmethod
    def _create_anchored_product(cls, *, suffix: str, qty: str, form: str) -> dict:
        now = datetime.now(timezone.utc).replace(microsecond=0)
        p, errs, _ = record_manufactured_product(
            cls.actors["manufacturer"]["user_id"],
            {
                "product_name": f"Test D19 Ayurvedic Formula {suffix} {cls.run_tag}",
                "formulation_type": form,
                "facility_reference": "D19-GMP-UNIT",
                "product_description": "Synthetic Day 19 test product used solely for automated QR verification.",
                "manufactured_at": (now + timedelta(minutes=4)).strftime("%Y-%m-%dT%H:%M"),
                "expiry_date": (now + timedelta(days=365)).date().isoformat(),
                "output_quantity": "4.800",
                "output_unit": "kg",
                "package_count": "48",
                "net_quantity_per_package": "0.100",
                "net_package_unit": "kg",
                "mfg_confirmed": "on",
            },
            ingredient_items=[{"batch_id": str(cls.batch["batch_id"]), "quantity": qty, "unit": "kg"}],
            photo_file=_jpeg_upload(f"d19_prod_{suffix}_{cls.run_tag}.jpg", (160, 140, 70)),
        )
        assert p and not errs, errs
        pid = int(p["product_id"])
        cls.created_product_ids.append(pid)
        prow = fetch_one("SELECT photo_path FROM products WHERE product_id = %s", (pid,))
        if prow and prow.get("photo_path"):
            cls.created_files.append(get_uploads_root() / prow["photo_path"])

        _anchor_isolated_event(
            contract=cls.contract, w3=cls.w3, deploy_ctx=cls.iso_deploy, event_uuid=p["event_uuid"],
            fn_name="registerProduct",
            args=(p["product_code"], p["event_uuid"], [cls.batch["batch_code"]], sha256_hex_to_bytes32(_event_hash(p["event_uuid"]))),
            signer_addr=cls.actors["manufacturer"]["address"], private_key=cls.actors["manufacturer"]["key"],
            signer_user_id=cls.actors["manufacturer"]["user_id"],
        )
        return p

    @classmethod
    def tearDownClass(cls) -> None:
        try:
            with db_transaction() as (_c, cur):
                if cls.created_product_ids:
                    ph = ",".join(["%s"] * len(cls.created_product_ids))
                    # Collect QR disk artifacts cleanly before deleting rows
                    for r in fetch_all(f"SELECT qr_image_path, qr_svg_path FROM qr_codes WHERE product_id IN ({ph})", tuple(cls.created_product_ids)):
                        for key in ("qr_image_path", "qr_svg_path"):
                            p = resolve_safe_qr_path(r.get(key))
                            if p:
                                cls.created_files.append(p)
                    cur.execute(f"DELETE FROM qr_codes WHERE product_id IN ({ph})", tuple(cls.created_product_ids))
                    cur.execute(f"DELETE FROM blockchain_transactions WHERE entity_type = 'product' AND entity_id IN ({ph})", tuple(cls.created_product_ids))
                    cur.execute(f"DELETE FROM product_ingredients WHERE product_id IN ({ph})", tuple(cls.created_product_ids))
                    cur.execute(f"DELETE FROM products WHERE product_id IN ({ph})", tuple(cls.created_product_ids))
                if cls.created_batch_ids:
                    ph = ",".join(["%s"] * len(cls.created_batch_ids))
                    cur.execute(
                        f"DELETE bt FROM blockchain_transactions bt JOIN custody_transfers ct "
                        f"ON bt.entity_type = 'custody_transfer' AND bt.entity_id = ct.transfer_id WHERE ct.batch_id IN ({ph})",
                        tuple(cls.created_batch_ids),
                    )
                    cur.execute(
                        f"DELETE bt FROM blockchain_transactions bt JOIN processing_records pr "
                        f"ON bt.entity_type = 'processing_record' AND bt.entity_id = pr.processing_id WHERE pr.batch_id IN ({ph})",
                        tuple(cls.created_batch_ids),
                    )
                    cur.execute(
                        f"DELETE bt FROM blockchain_transactions bt JOIN quality_reports qr "
                        f"ON bt.entity_type = 'quality_report' AND bt.entity_id = qr.report_id WHERE qr.batch_id IN ({ph})",
                        tuple(cls.created_batch_ids),
                    )
                    cur.execute(f"DELETE FROM blockchain_transactions WHERE entity_type = 'herb_batch' AND entity_id IN ({ph})", tuple(cls.created_batch_ids))
                    cur.execute(f"DELETE FROM quality_reports WHERE batch_id IN ({ph})", tuple(cls.created_batch_ids))
                    cur.execute(f"DELETE FROM processing_records WHERE batch_id IN ({ph})", tuple(cls.created_batch_ids))
                    cur.execute(f"DELETE FROM custody_transfers WHERE batch_id IN ({ph})", tuple(cls.created_batch_ids))
                    cur.execute(f"DELETE FROM collection_records WHERE batch_id IN ({ph})", tuple(cls.created_batch_ids))
                    cur.execute(f"DELETE FROM herb_batches WHERE batch_id IN ({ph})", tuple(cls.created_batch_ids))
                if cls.created_user_ids:
                    ph = ",".join(["%s"] * len(cls.created_user_ids))
                    cur.execute(f"DELETE FROM audit_logs WHERE actor_user_id IN ({ph})", tuple(cls.created_user_ids))
                    cur.execute(f"DELETE FROM users WHERE user_id IN ({ph})", tuple(cls.created_user_ids))
            for fpath in cls.created_files:
                try:
                    fpath.unlink(missing_ok=True)
                except OSError:
                    pass
        finally:
            cls.app.config["ETH_RPC_URL"] = cls.orig_rpc_url
            if hasattr(cls, "ephemeral_rpc"):
                cls.ephemeral_rpc.stop()
            cls.ctx.pop()
            cleanup_isolated_test_app(cls.http_app)
            cleanup_isolated_test_app(cls.app)

    def _login(self, email: str):
        client = self.http_app.test_client()
        page = client.get("/login").get_data(as_text=True)
        tok = _extract_csrf(page)
        res = client.post(
            "/login",
            data={"email": email, "password": self.password, "csrf_token": tok},
            follow_redirects=False,
        )
        self.assertEqual(res.status_code, 302)
        return client

    def test_01_public_base_url_validation_and_host_header_immunity(self) -> None:
        orig_url = self.app.config["PUBLIC_BASE_URL"]
        try:
            for bad_url in (
                "",
                "http://public.example.com",
                "ftp://127.0.0.1:5000",
                "https://user:pass@verify.example.com",
                "https://verify.example.com/path?foo=bar",
            ):
                self.app.config["PUBLIC_BASE_URL"] = bad_url
                with self.assertRaises(QrServiceError):
                    get_validated_public_base_url()

            self.app.config["PUBLIC_BASE_URL"] = "https://verify.auratrace.example/"
            self.assertEqual(get_validated_public_base_url(), "https://verify.auratrace.example")
        finally:
            self.app.config["PUBLIC_BASE_URL"] = orig_url

        # Poisoned HTTP Host header MUST NEVER affect generated verification_url
        with self.app.test_request_context(
            "/",
            base_url="http://evil.attacker.invalid:9999",
            headers={"Host": "evil.attacker.invalid:9999", "X-Forwarded-Host": "evil.attacker.invalid"},
        ):
            res_qr = generate_product_qr(
                product_code=self.prod_1["product_code"],
                manufacturer_user_id=int(self.actors["manufacturer"]["user_id"]),
            )
        row = fetch_one("SELECT * FROM qr_codes WHERE qr_id = %s", (res_qr["qr_id"],))
        self.assertIsNotNone(row)
        self.assertNotIn("evil.attacker.invalid", row["verification_url"])
        self.assertTrue(row["verification_url"].startswith(get_validated_public_base_url() + "/verify/qr/"))

    def test_02_qr_png_svg_decoding_downloads_and_printable_label(self) -> None:
        mfg = self._login(self.actors["manufacturer"]["email"])
        pcode = self.prod_1["product_code"]
        qr_row = fetch_one("SELECT * FROM qr_codes WHERE product_id = %s AND is_active = 1", (int(self.prod_1["product_id"]),))
        if not qr_row:
            detail_html = mfg.get(f"/manufacturer/products/{pcode}").get_data(as_text=True)
            mfg.post(f"/manufacturer/products/{pcode}/qr/generate", data={"csrf_token": _extract_csrf(detail_html)})
            qr_row = fetch_one("SELECT * FROM qr_codes WHERE product_id = %s AND is_active = 1", (int(self.prod_1["product_id"]),))

        self.assertRegex(qr_row["qr_token"], QR_TOKEN_RE)
        self.assertTrue(str(qr_row["qr_image_path"]).startswith("qrcodes/"))
        self.assertTrue(str(qr_row["qr_svg_path"]).startswith("qrcodes/"))

        # Verify PNG & SVG downloads and real pixel decoding round-trip
        with mfg.get(f"/manufacturer/products/{pcode}/qr/download/png") as dl_png:
            self.assertEqual(dl_png.status_code, 200)
            self.assertEqual(dl_png.headers.get("X-Content-Type-Options"), "nosniff")
            self.assertIn("attachment;", dl_png.headers.get("Content-Disposition", ""))
            self.assertEqual(hashlib.sha256(dl_png.data).hexdigest(), qr_row["image_sha256"])
            decoded_url = decode_qr_png_bytes(dl_png.data)
            self.assertEqual(decoded_url, qr_row["verification_url"])

        with mfg.get(f"/manufacturer/products/{pcode}/qr/download/svg") as dl_svg:
            self.assertEqual(dl_svg.status_code, 200)
            self.assertIn("svg", dl_svg.mimetype)
            self.assertEqual(hashlib.sha256(dl_svg.data).hexdigest(), qr_row["svg_sha256"])
            self.assertTrue(verify_qr_svg_bytes(dl_svg.data))

        # Printable label renders cleanly without GPS coordinates
        lbl = mfg.get(f"/manufacturer/products/{pcode}/qr/label")
        self.assertEqual(lbl.status_code, 200)
        lbl_html = lbl.get_data(as_text=True)
        self.assertIn(qr_row["qr_token"], lbl_html)
        self.assertIn(pcode, lbl_html)
        self.assertNotIn("11.0168123", lbl_html)
        self.assertNotIn("76.9558456", lbl_html)

    def test_03_duplicate_prevention_and_atomic_concurrency(self) -> None:
        pcode = self.prod_2["product_code"]
        pid = int(self.prod_2["product_id"])
        mfg_uid = int(self.actors["manufacturer"]["user_id"])

        def _worker(_idx: int):
            sub_app = create_isolated_test_app(
                rpc_url=self.ephemeral_rpc.rpc_url,
                uploads_root=self.app.config["UPLOADS_ROOT"],
                deployment_meta_path=self.app.config["DEPLOYMENT_META_PATH"],
            )
            with sub_app.app_context():
                try:
                    res = generate_product_qr(product_code=pcode, manufacturer_user_id=mfg_uid)
                    return ("ok", res["qr_token"])
                except QrServiceError as err:
                    return ("blocked", err.message)

        qr_dir = get_qr_root()
        before_files = {p.name for p in qr_dir.glob("*")} if qr_dir.exists() else set()
        with ThreadPoolExecutor(max_workers=4) as pool:
            outcomes = list(pool.map(_worker, range(4)))
        after_files = {p.name for p in qr_dir.glob("*")} if qr_dir.exists() else set()

        ok_items = [o for o in outcomes if o[0] == "ok"]
        blk_items = [o for o in outcomes if o[0] == "blocked"]
        self.assertEqual(len(ok_items), 1)
        self.assertEqual(len(blk_items), 3)

        active_rows = fetch_all("SELECT * FROM qr_codes WHERE product_id = %s AND is_active = 1", (pid,))
        self.assertEqual(len(active_rows), 1)
        # Only 1 PNG + 1 SVG added to disk; zero leaked files from 3 blocked threads
        self.assertEqual(len(after_files - before_files), 2)

        # Sequential duplicate attempt also rejected cleanly (409)
        with self.assertRaises(QrServiceError) as cm:
            generate_product_qr(product_code=pcode, manufacturer_user_id=mfg_uid)
        self.assertEqual(cm.exception.status_code, 409)

    def test_04_revocation_replacement_public_landing_and_honest_chain_status(self) -> None:
        mfg = self._login(self.actors["manufacturer"]["email"])
        pub = self.http_app.test_client()
        pcode = self.prod_3["product_code"]
        pid = int(self.prod_3["product_id"])

        first = generate_product_qr(product_code=pcode, manufacturer_user_id=int(self.actors["manufacturer"]["user_id"]))
        old_token = first["qr_token"]

        # Short revocation reason rejected
        with self.assertRaises(QrServiceError) as cm_short:
            revoke_product_qr(product_code=pcode, manufacturer_user_id=int(self.actors["manufacturer"]["user_id"]), reason="no")
        self.assertEqual(cm_short.exception.status_code, 400)

        # Revoke & Replace via HTTP POST
        detail_html = mfg.get(f"/manufacturer/products/{pcode}").get_data(as_text=True)
        resp_rep = mfg.post(
            f"/manufacturer/products/{pcode}/qr/revoke",
            data={
                "csrf_token": _extract_csrf(detail_html),
                "revocation_reason": "Label batch reprint verification rotate",
                "action_mode": "replace",
            },
            follow_redirects=False,
        )
        self.assertEqual(resp_rep.status_code, 302)

        old_row = fetch_one("SELECT * FROM qr_codes WHERE qr_token = %s", (old_token,))
        new_row = fetch_one("SELECT * FROM qr_codes WHERE product_id = %s AND is_active = 1", (pid,))
        self.assertIsNotNone(old_row)
        self.assertIsNotNone(new_row)
        self.assertEqual(old_row["is_active"], 0)
        self.assertEqual(old_row["replaced_by_qr_id"], new_row["qr_id"])
        self.assertNotEqual(old_token, new_row["qr_token"])

        # Revoked QR public scan returns 410 and keeps scan_count = 0
        r_rev = pub.get(f"/verify/qr/{old_token}")
        self.assertEqual(r_rev.status_code, 410)
        self.assertIn("Revoked QR Verification Label", r_rev.get_data(as_text=True))
        self.assertEqual(fetch_one("SELECT scan_count FROM qr_codes WHERE qr_token = %s", (old_token,))["scan_count"], 0)

        # Active replacement QR scan returns 200, increments scan count, hides GPS coords/PII
        r_ok = pub.get(f"/verify/qr/{new_row['qr_token']}")
        self.assertEqual(r_ok.status_code, 200)
        ok_html = r_ok.get_data(as_text=True)
        self.assertIn(pcode, ok_html)
        self.assertIn("Nilgiris District, Tamil Nadu (Protected Wild-Harvest Zone)", ok_html)
        self.assertNotIn("Secret District D19", ok_html)
        self.assertNotIn("11.0168123", ok_html)
        self.assertNotIn("76.9558456", ok_html)
        self.assertNotIn(self.actors["farmer_collector"]["email"], ok_html)
        self.assertEqual(fetch_one("SELECT scan_count FROM qr_codes WHERE qr_id = %s", (new_row["qr_id"],))["scan_count"], 1)

        # /verify?token=... redirects cleanly to /verify/qr/...
        r_lookup = pub.get(f"/verify?token={new_row['qr_token']}", follow_redirects=False)
        self.assertEqual(r_lookup.status_code, 302)
        self.assertIn(f"/verify/qr/{new_row['qr_token']}", r_lookup.headers["Location"])

        # Historical reconciliation_required status is NEVER falsely reported as verified
        bid = int(self.batch["batch_id"])
        batch_btx_orig = fetch_all("SELECT tx_record_id, contract_address, deployment_block_hash, tx_status FROM blockchain_transactions WHERE batch_code = %s", (self.batch["batch_code"],))
        prod_btx_orig = fetch_one("SELECT tx_record_id, contract_address, deployment_block_hash, tx_status FROM blockchain_transactions WHERE entity_type = 'product' AND entity_id = %s", (pid,))
        primary_addr = self.app.config["CONTRACT_ADDRESS"]
        prior_dep_hash = "0x" + ("11" * 32)
        with db_transaction() as (_c, cur):
            cur.execute(
                "UPDATE blockchain_transactions SET tx_status = 'reconciliation_required', contract_address = %s, deployment_block_hash = %s WHERE batch_code = %s OR (entity_type = 'product' AND entity_id = %s)",
                (primary_addr, prior_dep_hash, self.batch["batch_code"], pid),
            )
        try:
            r_rec = pub.get(f"/verify/qr/{new_row['qr_token']}")
            rec_html = r_rec.get_data(as_text=True)
            self.assertIn("Chain Reconciliation Required", rec_html)
            self.assertNotIn("Blockchain Anchor & Provenance Verified", rec_html)
        finally:
            with db_transaction() as (_c, cur):
                for row in batch_btx_orig:
                    cur.execute(
                        "UPDATE blockchain_transactions SET tx_status = %s, contract_address = %s, deployment_block_hash = %s WHERE tx_record_id = %s",
                        (row["tx_status"], row["contract_address"], row["deployment_block_hash"], row["tx_record_id"]),
                    )
                cur.execute(
                    "UPDATE blockchain_transactions SET tx_status = %s, contract_address = %s, deployment_block_hash = %s WHERE tx_record_id = %s",
                    (prod_btx_orig["tx_status"], prod_btx_orig["contract_address"], prod_btx_orig["deployment_block_hash"], prod_btx_orig["tx_record_id"]),
                )

        # Unknown / invalid tokens return 404 without leaking records
        self.assertEqual(pub.get("/verify/qr/ATQR-" + ("F" * 24)).status_code, 404)
        self.assertEqual(pub.get("/verify/qr/bad-token!").status_code, 404)

    def test_05_access_control_csrf_cross_mfg_admin_and_retained_preservation(self) -> None:
        pcode = self.prod_1["product_code"]
        anon = self.http_app.test_client()
        self.assertEqual(anon.post(f"/manufacturer/products/{pcode}/qr/generate").status_code, 400)  # CSRF missing or blocked
        self.assertEqual(anon.get(f"/manufacturer/products/{pcode}/qr/label").status_code, 302)

        # Unowned manufacturer blocked 403
        other_mfg = self._login(self.actors["other_manufacturer"]["email"])
        self.assertEqual(other_mfg.get(f"/manufacturer/products/{pcode}/qr/label").status_code, 403)
        self.assertEqual(other_mfg.get(f"/manufacturer/products/{pcode}/qr/download/png").status_code, 403)
        detail_other = other_mfg.get("/manufacturer/products").get_data(as_text=True)
        self.assertEqual(
            other_mfg.post(
                f"/manufacturer/products/{pcode}/qr/generate",
                data={"csrf_token": _extract_csrf(detail_other)},
            ).status_code,
            403,
        )

        # Farmer blocked 403 on manufacturer & admin QR consoles
        farmer = self._login(self.actors["farmer_collector"]["email"])
        self.assertEqual(farmer.get("/manufacturer/qr").status_code, 403)
        self.assertEqual(farmer.get("/admin/qr-codes").status_code, 403)

        # Admin has read-only monitoring (/admin/qr-codes) and cannot mutate manufacturer QR
        adm = self._login(self.actors["administrator"]["email"])
        r_adm = adm.get("/admin/qr-codes")
        self.assertEqual(r_adm.status_code, 200)
        self.assertIn(pcode, r_adm.get_data(as_text=True))
        self.assertEqual(
            adm.post(
                f"/manufacturer/products/{pcode}/qr/generate",
                data={"csrf_token": _extract_csrf(r_adm.get_data(as_text=True))},
            ).status_code,
            403,
        )

        # Primary active contract counts AND block height untouched
        if self.primary_contract is not None:
            self.assertEqual(list(self.primary_contract.functions.getTotalCounts().call()), self.primary_counts_before)
            self.assertEqual(int(self.primary_w3.eth.block_number), self.primary_block_before)


if __name__ == "__main__":
    unittest.main(verbosity=2)
