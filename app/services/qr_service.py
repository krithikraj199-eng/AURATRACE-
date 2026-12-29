"""Product QR Code Generation, Decoding Verification, Revocation, Labels & Public Resolution (Day 19)."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import io
from pathlib import Path
import re
import secrets
from typing import Any
from urllib.parse import urlparse
import xml.etree.ElementTree as ET

from flask import current_app
from mysql.connector import IntegrityError as MySQLIntegrityError
from PIL import Image
import qrcode
import qrcode.image.svg
import qrcode.util

from app.db import DatabaseError, db_transaction, fetch_all, fetch_one
from app.services.integrity_service import INTEGRITY_STATUS_META, verify_product_integrity
from app.services.manufacturing_service import get_product_detail_for_viewer
from app.services.upload_security import UPLOADS_ROOT, get_uploads_root, resolve_safe_photo_path

QR_SUBDIR = "qrcodes"
QR_ROOT = (UPLOADS_ROOT / QR_SUBDIR).resolve()
QR_TOKEN_RE = re.compile(r"^ATQR-[A-F0-9]{24}$")
SAFE_QR_PATH_RE = re.compile(r"^qrcodes/[a-f0-9]{32}\.(?:png|svg)$")
PUBLIC_DEMO_PRODUCT_CODE = "AT-PD-20261220-4C7170"
_ALPHANUM = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ $%*+-./:"


def get_qr_root() -> Path:
    """Return active private QR storage directory inside the active uploads root."""
    return (get_uploads_root() / QR_SUBDIR).resolve()


class QrServiceError(Exception):
    """Domain exception for QR validation, concurrency, or authorization failures."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)


def _format_utc_z(dt_val: Any) -> str | None:
    if dt_val is None:
        return None
    if isinstance(dt_val, datetime):
        return dt_val.replace(tzinfo=None).strftime("%Y-%m-%dT%H:%M:%SZ")
    return str(dt_val)


def _audit_cursor(
    cursor,
    *,
    actor_user_id: int | None,
    action: str,
    entity_type: str,
    entity_id: int | None,
    details: dict[str, Any],
    ip_address: str | None = None,
) -> None:
    import json

    cursor.execute(
        """
        INSERT INTO audit_logs (actor_user_id, action, entity_type, entity_id, details_json, ip_address)
        VALUES (%s, %s, %s, %s, %s, %s)
        """,
        (
            actor_user_id,
            action,
            entity_type,
            entity_id,
            json.dumps(details, ensure_ascii=False, sort_keys=True),
            ip_address,
        ),
    )


def get_validated_public_base_url() -> str:
    """Validate trusted server-configured PUBLIC_BASE_URL (never uses HTTP Host headers)."""
    raw = (current_app.config.get("PUBLIC_BASE_URL") or "").strip().rstrip("/")
    if not raw:
        raise QrServiceError("PUBLIC_BASE_URL configuration is missing.", 500)

    parsed = urlparse(raw)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise QrServiceError("PUBLIC_BASE_URL must include an explicit http/https origin and host.", 500)
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise QrServiceError("PUBLIC_BASE_URL must not contain credentials, query strings, or fragments.", 500)

    host = (parsed.hostname or "").lower()
    if parsed.scheme == "http" and host not in ("127.0.0.1", "localhost", "::1"):
        raise QrServiceError(
            "Non-local PUBLIC_BASE_URL destinations must use HTTPS.",
            500,
        )
    return raw


def resolve_safe_qr_path(rel_path: str | None) -> Path | None:
    """Safely resolve a QR PNG/SVG file inside uploads/qrcodes/ blocking traversal & symlinks."""
    clean = (rel_path or "").strip()
    if not SAFE_QR_PATH_RE.match(clean):
        return None
    qr_root = get_qr_root()
    qr_root.mkdir(parents=True, exist_ok=True)
    target = (get_uploads_root() / clean)
    if target.is_symlink():
        return None
    resolved = target.resolve()
    if not resolved.is_relative_to(qr_root):
        return None
    return resolved


def decode_qr_png_bytes(png_bytes: bytes) -> str:
    """Independently decode UTF-8 payload directly from rendered QR PNG pixels (ISO 18004)."""
    img = Image.open(io.BytesIO(png_bytes)).convert("L")
    w, h = img.size
    if w != h or w < 21:
        raise ValueError("Invalid square QR PNG dimensions.")
    px = img.load()

    def is_dark(x: int, y: int) -> bool:
        return int(px[x, y]) < 128

    top_y = next((y for y in range(h) if any(is_dark(x, y) for x in range(w))), None)
    if top_y is None:
        raise ValueError("QR image contains no dark modules.")
    left_x = next(x for x in range(w) if is_dark(x, top_y))
    run = 0
    cx = left_x
    while cx < w and is_dark(cx, top_y):
        run += 1
        cx += 1
    if run < 7:
        raise ValueError("Top-left QR finder pattern invalid.")
    mod_px = run / 7.0
    n = round((w - 2 * left_x) / mod_px)
    if n < 21 or (n - 17) % 4 != 0:
        raise ValueError(f"Unsupported QR module dimension: {n}")
    version = (n - 17) // 4

    grid = [[False] * n for _ in range(n)]
    for r in range(n):
        sy = min(h - 1, int(round(top_y + (r + 0.5) * mod_px)))
        for c in range(n):
            sx = min(w - 1, int(round(left_x + (c + 0.5) * mod_px)))
            grid[r][c] = is_dark(sx, sy)

    for dr in range(7):
        for dc in range(7):
            expected = dr in (0, 6) or dc in (0, 6) or (2 <= dr <= 4 and 2 <= dc <= 4)
            if grid[dr][dc] != expected:
                raise ValueError("Top-left finder verification failed.")

    fmt_coords = [
        (8, 0), (8, 1), (8, 2), (8, 3), (8, 4), (8, 5), (8, 7), (8, 8),
        (7, 8), (5, 8), (4, 8), (3, 8), (2, 8), (1, 8), (0, 8),
    ]
    fmt_raw = 0
    for r, c in fmt_coords:
        fmt_raw = (fmt_raw << 1) | (1 if grid[r][c] else 0)
    fmt_unmasked = fmt_raw ^ 0b101010000010010
    ecc_bits = (fmt_unmasked >> 13) & 0b11
    mask_id = (fmt_unmasked >> 10) & 0b111
    ecc_map = {
        0b01: qrcode.constants.ERROR_CORRECT_L,
        0b00: qrcode.constants.ERROR_CORRECT_M,
        0b11: qrcode.constants.ERROR_CORRECT_Q,
        0b10: qrcode.constants.ERROR_CORRECT_H,
    }
    ecc_level = ecc_map[ecc_bits]
    mask_fn = qrcode.util.mask_func(mask_id)

    func = [[False] * n for _ in range(n)]
    for r in range(9):
        for c in range(9):
            func[r][c] = True
    for r in range(9):
        for c in range(n - 8, n):
            func[r][c] = True
    for r in range(n - 8, n):
        for c in range(9):
            func[r][c] = True
    for i in range(n):
        func[6][i] = True
        func[i][6] = True
    for ar in qrcode.util.pattern_position(version):
        for ac in qrcode.util.pattern_position(version):
            if (ar < 9 and ac < 9) or (ar < 9 and ac >= n - 9) or (ar >= n - 9 and ac < 9):
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    func[ar + dr][ac + dc] = True
    if version >= 7:
        for r in range(6):
            for c in range(n - 11, n - 8):
                func[r][c] = True
                func[c][r] = True

    raw_bytes = bytearray()
    cur_byte = 0
    bit_cnt = 0
    col = n - 1
    up = True
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(n - 1, -1, -1) if up else range(n)
        for r in rows:
            for c in (col, col - 1):
                if not func[r][c]:
                    val = grid[r][c] ^ mask_fn(r, c)
                    cur_byte = (cur_byte << 1) | (1 if val else 0)
                    bit_cnt += 1
                    if bit_cnt == 8:
                        raw_bytes.append(cur_byte)
                        cur_byte = 0
                        bit_cnt = 0
        col -= 2
        up = not up

    rs_blocks = qrcode.util.base.rs_blocks(version, ecc_level)
    data_blocks: list[list[int]] = [[] for _ in rs_blocks]
    max_dc = max(b.data_count for b in rs_blocks)
    idx = 0
    for i in range(max_dc):
        for b_idx, blk in enumerate(rs_blocks):
            if i < blk.data_count:
                data_blocks[b_idx].append(raw_bytes[idx])
                idx += 1
    stream = bytearray()
    for blk_data in data_blocks:
        stream.extend(blk_data)

    total_bits = len(stream) * 8
    bit_pos = 0

    def take(k: int) -> int:
        nonlocal bit_pos
        v = 0
        for _ in range(k):
            b = stream[bit_pos // 8]
            bit = (b >> (7 - (bit_pos % 8))) & 1
            v = (v << 1) | bit
            bit_pos += 1
        return v

    parts: list[str] = []
    tier = 0 if version <= 9 else (1 if version <= 26 else 2)
    while bit_pos + 4 <= total_bits:
        mode = take(4)
        if mode == 0:
            break
        if mode == 0b0100:
            cnt = take((8, 16, 16)[tier])
            parts.append(bytes(take(8) for _ in range(cnt)).decode("utf-8"))
        elif mode == 0b0010:
            rem = take((9, 11, 13)[tier])
            while rem >= 2:
                v = take(11)
                parts.append(_ALPHANUM[v // 45] + _ALPHANUM[v % 45])
                rem -= 2
            if rem == 1:
                parts.append(_ALPHANUM[take(6)])
        elif mode == 0b0001:
            rem = take((10, 12, 14)[tier])
            while rem >= 3:
                parts.append(f"{take(10):03d}")
                rem -= 3
            if rem == 2:
                parts.append(f"{take(7):02d}")
            elif rem == 1:
                parts.append(f"{take(4):01d}")
        else:
            raise ValueError(f"Unsupported QR segment mode {bin(mode)}")
    return "".join(parts)


def verify_qr_svg_bytes(svg_bytes: bytes) -> bool:
    """Validate rendered QR SVG parses cleanly as XML with vector path/rect modules."""
    root = ET.fromstring(svg_bytes.decode("utf-8"))
    tag = root.tag.lower()
    if not tag.endswith("svg"):
        raise ValueError("Root element is not SVG.")
    children = list(root.iter())
    if len(children) < 2:
        raise ValueError("SVG contains no QR vector elements.")
    return True


def _render_qr_assets(verification_url: str) -> tuple[bytes, bytes]:
    """Generate high-DPI PNG + vector SVG for `verification_url` and decode-validate."""
    qr_obj = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=10,
        border=4,
    )
    qr_obj.add_data(verification_url)
    qr_obj.make(fit=True)

    pil_img = qr_obj.make_image(fill_color="#0B2D1C", back_color="#FFFFFF").convert("RGB")
    png_buf = io.BytesIO()
    pil_img.save(png_buf, format="PNG", optimize=True)
    png_bytes = png_buf.getvalue()

    svg_factory = qrcode.image.svg.SvgPathImage
    svg_qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=10,
        border=4,
        image_factory=svg_factory,
    )
    svg_qr.add_data(verification_url)
    svg_qr.make(fit=True)
    svg_img = svg_qr.make_image()
    svg_buf = io.BytesIO()
    svg_img.save(svg_buf)
    svg_bytes = svg_buf.getvalue()

    # Self-verify both rendered artifacts before storing
    decoded = decode_qr_png_bytes(png_bytes)
    if decoded != verification_url:
        raise QrServiceError("Generated QR PNG decoding verification failed.", 500)
    verify_qr_svg_bytes(svg_bytes)
    return png_bytes, svg_bytes


def _write_qr_files(png_bytes: bytes, svg_bytes: bytes) -> tuple[str, str, str, str]:
    """Write PNG and SVG cleanly under uploads/qrcodes/ and return (png_rel, svg_rel, png_sha, svg_sha)."""
    get_qr_root().mkdir(parents=True, exist_ok=True)
    stem = secrets.token_hex(16)
    png_rel = f"{QR_SUBDIR}/{stem}.png"
    svg_rel = f"{QR_SUBDIR}/{stem}.svg"
    png_abs = resolve_safe_qr_path(png_rel)
    svg_abs = resolve_safe_qr_path(svg_rel)
    if not png_abs or not svg_abs:
        raise QrServiceError("Unable to construct safe QR artifact path.", 500)

    png_abs.write_bytes(png_bytes)
    svg_abs.write_bytes(svg_bytes)
    return (
        png_rel,
        svg_rel,
        hashlib.sha256(png_bytes).hexdigest(),
        hashlib.sha256(svg_bytes).hexdigest(),
    )


def _unlink_qr_files(*rel_paths: str | None) -> None:
    for rel in rel_paths:
        target = resolve_safe_qr_path(rel)
        if target and target.is_file():
            try:
                target.unlink()
            except OSError:
                pass


def _validate_product_eligible_for_qr(cursor, *, product_code: str, manufacturer_id: int) -> dict[str, Any]:
    cursor.execute(
        """
        SELECT p.*, u.role AS mfg_role, u.is_active AS mfg_active, u.approval_status AS mfg_approval
        FROM products p
        JOIN users u ON u.user_id = p.manufacturer_id
        WHERE p.product_code = %s
        FOR UPDATE
        """,
        (product_code.strip(),),
    )
    prod = cursor.fetchone()
    if not prod:
        raise QrServiceError("Finished product not found.", 404)
    if int(prod["manufacturer_id"]) != int(manufacturer_id):
        raise QrServiceError("Only the owning manufacturer may manage QR codes for this product.", 403)
    if prod["mfg_role"] != "manufacturer" or not prod["mfg_active"] or prod["mfg_approval"] != "approved":
        raise QrServiceError("Manufacturer account is suspended or unapproved.", 403)
    if (prod.get("product_status") or "").lower() in ("rejected", "recalled"):
        raise QrServiceError("Cannot issue QR labels for rejected or recalled products.", 409)

    cursor.execute(
        """
        SELECT COUNT(*) AS total_ing,
               SUM(CASE WHEN hb.batch_status IN ('qa_passed', 'manufactured') THEN 1 ELSE 0 END) AS ok_ing
        FROM product_ingredients pi
        JOIN herb_batches hb ON hb.batch_id = pi.batch_id
        WHERE pi.product_id = %s
        """,
        (int(prod["product_id"]),),
    )
    ing_row = cursor.fetchone() or {}
    total_ing = int(ing_row.get("total_ing") or 0)
    ok_ing = int(ing_row.get("ok_ing") or 0)
    if total_ing == 0 or ok_ing < total_ing:
        raise QrServiceError(
            "Product must link at least one valid QA-passed ingredient batch before generating QR labels.",
            409,
        )
    return prod


def generate_product_qr(
    *,
    product_code: str,
    manufacturer_user_id: int,
    ip_address: str | None = None,
) -> dict[str, Any]:
    """Atomically generate one active scannable PNG+SVG QR code for a finished product."""
    base_url = get_validated_public_base_url()
    token = f"ATQR-{secrets.token_hex(12).upper()}"
    verification_url = f"{base_url}/verify/qr/{token}"
    if len(verification_url) > 255:
        raise QrServiceError("Generated verification URL exceeds 255-character database limit.", 500)

    png_bytes, svg_bytes = _render_qr_assets(verification_url)
    png_rel, svg_rel, png_sha, svg_sha = _write_qr_files(png_bytes, svg_bytes)

    try:
        with db_transaction(dictionary=True) as (_, cursor):
            prod = _validate_product_eligible_for_qr(
                cursor,
                product_code=product_code,
                manufacturer_id=manufacturer_user_id,
            )
            product_id = int(prod["product_id"])

            cursor.execute(
                "SELECT qr_id, qr_token FROM qr_codes WHERE product_id = %s AND is_active = 1 FOR UPDATE",
                (product_id,),
            )
            existing = cursor.fetchone()
            if existing:
                raise QrServiceError(
                    f"Active QR token {existing['qr_token']} already exists for {prod['product_code']}. Use Revoke & Replace to rotate.",
                    409,
                )

            cursor.execute(
                """
                INSERT INTO qr_codes (
                    product_id, qr_token, verification_url, qr_image_path, qr_svg_path,
                    image_sha256, svg_sha256, created_by_user_id, is_active
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 1)
                """,
                (product_id, token, verification_url, png_rel, svg_rel, png_sha, svg_sha, manufacturer_user_id),
            )
            qr_id = int(cursor.lastrowid)

            _audit_cursor(
                cursor,
                actor_user_id=manufacturer_user_id,
                action="QR_CODE_GENERATED",
                entity_type="qr_code",
                entity_id=qr_id,
                details={
                    "product_id": product_id,
                    "product_code": prod["product_code"],
                    "qr_token": token,
                    "verification_url": verification_url,
                    "image_sha256": png_sha,
                    "svg_sha256": svg_sha,
                },
                ip_address=ip_address,
            )
            return {
                "qr_id": qr_id,
                "product_id": product_id,
                "product_code": prod["product_code"],
                "qr_token": token,
                "verification_url": verification_url,
                "image_sha256": png_sha,
                "svg_sha256": svg_sha,
            }
    except DatabaseError as exc:
        _unlink_qr_files(png_rel, svg_rel)
        if isinstance(exc.__cause__, MySQLIntegrityError) or "1062" in str(exc):
            raise QrServiceError(
                f"Active QR code already exists for {product_code} (concurrent creation blocked).",
                409,
            ) from exc
        raise
    except Exception:
        _unlink_qr_files(png_rel, svg_rel)
        raise


def revoke_product_qr(
    *,
    product_code: str,
    manufacturer_user_id: int,
    reason: str,
    replace: bool = False,
    ip_address: str | None = None,
) -> dict[str, Any]:
    """Revoke active product QR code atomically, optionally generating a verified replacement."""
    clean_reason = (reason or "").strip()
    if len(clean_reason) < 5 or len(clean_reason) > 255:
        raise QrServiceError("Revocation reason must be between 5 and 255 characters.", 400)

    new_token: str | None = None
    new_url: str | None = None
    png_rel: str | None = None
    svg_rel: str | None = None
    png_sha: str | None = None
    svg_sha: str | None = None

    if replace:
        base_url = get_validated_public_base_url()
        new_token = f"ATQR-{secrets.token_hex(12).upper()}"
        new_url = f"{base_url}/verify/qr/{new_token}"
        png_bytes, svg_bytes = _render_qr_assets(new_url)
        png_rel, svg_rel, png_sha, svg_sha = _write_qr_files(png_bytes, svg_bytes)

    now_utc = _utc_now_naive()
    try:
        with db_transaction(dictionary=True) as (_, cursor):
            prod = _validate_product_eligible_for_qr(
                cursor,
                product_code=product_code,
                manufacturer_id=manufacturer_user_id,
            )
            product_id = int(prod["product_id"])

            cursor.execute(
                "SELECT * FROM qr_codes WHERE product_id = %s AND is_active = 1 FOR UPDATE",
                (product_id,),
            )
            active_qr = cursor.fetchone()
            if not active_qr:
                raise QrServiceError(f"No active QR code found to revoke for {prod['product_code']}.", 409)

            old_qr_id = int(active_qr["qr_id"])
            cursor.execute(
                """
                UPDATE qr_codes
                SET is_active = 0,
                    revoked_by_user_id = %s,
                    revoked_at = %s,
                    revocation_reason = %s
                WHERE qr_id = %s
                """,
                (manufacturer_user_id, now_utc, clean_reason, old_qr_id),
            )

            _audit_cursor(
                cursor,
                actor_user_id=manufacturer_user_id,
                action="QR_CODE_REVOKED",
                entity_type="qr_code",
                entity_id=old_qr_id,
                details={
                    "product_code": prod["product_code"],
                    "revoked_token": active_qr["qr_token"],
                    "reason": clean_reason,
                    "replaced": replace,
                },
                ip_address=ip_address,
            )

            new_qr_id: int | None = None
            if replace:
                assert new_token and new_url and png_rel and svg_rel
                cursor.execute(
                    """
                    INSERT INTO qr_codes (
                        product_id, qr_token, verification_url, qr_image_path, qr_svg_path,
                        image_sha256, svg_sha256, created_by_user_id, is_active
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 1)
                    """,
                    (product_id, new_token, new_url, png_rel, svg_rel, png_sha, svg_sha, manufacturer_user_id),
                )
                new_qr_id = int(cursor.lastrowid)
                cursor.execute(
                    "UPDATE qr_codes SET replaced_by_qr_id = %s WHERE qr_id = %s",
                    (new_qr_id, old_qr_id),
                )
                _audit_cursor(
                    cursor,
                    actor_user_id=manufacturer_user_id,
                    action="QR_CODE_REPLACED",
                    entity_type="qr_code",
                    entity_id=new_qr_id,
                    details={
                        "product_code": prod["product_code"],
                        "previous_qr_id": old_qr_id,
                        "previous_token": active_qr["qr_token"],
                        "new_token": new_token,
                        "reason": clean_reason,
                    },
                    ip_address=ip_address,
                )

            return {
                "revoked_qr_id": old_qr_id,
                "revoked_token": active_qr["qr_token"],
                "replaced": replace,
                "new_qr_id": new_qr_id,
                "new_token": new_token,
                "new_url": new_url,
            }
    except Exception:
        if replace:
            _unlink_qr_files(png_rel, svg_rel)
        raise


def get_product_qr_management_data(product_code: str) -> dict[str, Any]:
    """Return active QR + complete historical revocation chain for a product."""
    clean_code = (product_code or "").strip()
    history = fetch_all(
        """
        SELECT qr.*,
               uc.full_name AS created_by_name,
               ur.full_name AS revoked_by_name
        FROM qr_codes qr
        JOIN products p ON p.product_id = qr.product_id
        LEFT JOIN users uc ON uc.user_id = qr.created_by_user_id
        LEFT JOIN users ur ON ur.user_id = qr.revoked_by_user_id
        WHERE p.product_code = %s
        ORDER BY qr.is_active DESC, qr.qr_id DESC
        """,
        (clean_code,),
    )
    active_qr = next((q for q in history if int(q.get("is_active") or 0) == 1), None)
    return {
        "active_qr": active_qr,
        "history": history,
        "revoked_history": [q for q in history if int(q.get("is_active") or 0) == 0],
    }


def get_qr_file_for_viewer(
    *,
    product_code: str,
    viewer_user_id: int,
    viewer_role: str,
    fmt: str,
    qr_id: int | None = None,
) -> tuple[Path, dict[str, Any], str]:
    """Authorize viewer and verify QR image SHA-256 on disk before returning PNG or SVG file."""
    clean_fmt = (fmt or "").strip().lower()
    if clean_fmt not in ("png", "svg"):
        raise QrServiceError("Unsupported QR export format; choose PNG or SVG.", 400)

    detail, status = get_product_detail_for_viewer(product_code, viewer_user_id, viewer_role)
    if status in (403, 404) or detail is None:
        raise QrServiceError("Product not accessible.", status)

    prod_id = int(detail["product"]["product_id"])
    if qr_id is not None:
        qr_row = fetch_one(
            "SELECT * FROM qr_codes WHERE qr_id = %s AND product_id = %s",
            (int(qr_id), prod_id),
        )
    else:
        qr_row = fetch_one(
            "SELECT * FROM qr_codes WHERE product_id = %s AND is_active = 1 ORDER BY qr_id DESC LIMIT 1",
            (prod_id,),
        )
    if not qr_row:
        raise QrServiceError("No matching active QR code available for download.", 404)

    rel_path = qr_row["qr_image_path"] if clean_fmt == "png" else qr_row.get("qr_svg_path")
    expected_sha = qr_row.get("image_sha256") if clean_fmt == "png" else qr_row.get("svg_sha256")
    path_obj = resolve_safe_qr_path(rel_path)
    if path_obj is None or not path_obj.is_file():
        raise QrServiceError("Stored QR image file missing or unsafe on disk.", 404)

    data = path_obj.read_bytes()
    if expected_sha and hashlib.sha256(data).hexdigest() != expected_sha.lower():
        raise QrServiceError("Stored QR file SHA-256 digest mismatch.", 500)

    mimetype = "image/png" if clean_fmt == "png" else "image/svg+xml"
    return path_obj, qr_row, mimetype


def list_qrs_for_manufacturer(
    manufacturer_id: int,
    *,
    status_filter: str = "all",
    search: str = "",
    page: int = 1,
    per_page: int = 12,
) -> dict[str, Any]:
    """List manufactured products paired with active/revoked QR code governance data."""
    clauses = ["p.manufacturer_id = %s"]
    params: list[Any] = [int(manufacturer_id)]
    if status_filter == "active":
        clauses.append("qr.is_active = 1")
    elif status_filter == "revoked":
        clauses.append("qr.is_active = 0")
    elif status_filter == "missing":
        clauses.append("qr.qr_id IS NULL")

    clean_s = (search or "").strip()
    if clean_s:
        like = f"%{clean_s}%"
        clauses.append("(p.product_code LIKE %s OR p.product_name LIKE %s OR COALESCE(qr.qr_token, '') LIKE %s)")
        params.extend([like, like, like])

    where_sql = "WHERE " + " AND ".join(clauses)
    count_row = fetch_one(
        f"SELECT COUNT(*) AS cnt FROM products p LEFT JOIN qr_codes qr ON qr.product_id = p.product_id {where_sql}",
        tuple(params),
    ) or {}
    total_items = int(count_row.get("cnt") or 0)
    total_pages = max(1, (total_items + per_page - 1) // per_page)
    page = max(1, min(page, total_pages))
    offset = (page - 1) * per_page

    rows = fetch_all(
        f"""
        SELECT p.product_id, p.product_code, p.product_name, p.formulation_type,
               p.output_quantity, p.output_unit, p.expiry_date,
               qr.qr_id, qr.qr_token, qr.verification_url, qr.is_active,
               qr.scan_count, qr.last_scanned_at, qr.created_at AS qr_created_at,
               qr.revoked_at, qr.revocation_reason,
               bt.tx_status AS blockchain_status
        FROM products p
        LEFT JOIN qr_codes qr ON qr.product_id = p.product_id
        LEFT JOIN blockchain_transactions bt ON bt.entity_type = 'product' AND bt.entity_id = p.product_id
        {where_sql}
        ORDER BY p.product_id DESC, COALESCE(qr.qr_id, 0) DESC
        LIMIT %s OFFSET %s
        """,
        tuple(params + [per_page, offset]),
    )
    return {
        "rows": rows,
        "total_items": total_items,
        "page": page,
        "per_page": per_page,
        "total_pages": total_pages,
    }


def list_qrs_for_admin(
    *,
    status_filter: str = "all",
    search: str = "",
    page: int = 1,
    per_page: int = 15,
) -> dict[str, Any]:
    """Read-only Administrator monitoring view of all active & revoked product QR tokens."""
    stats = fetch_one(
        """
        SELECT
            COUNT(*) AS total_qrs,
            COALESCE(SUM(CASE WHEN is_active = 1 THEN 1 ELSE 0 END), 0) AS active_qrs,
            COALESCE(SUM(CASE WHEN is_active = 0 THEN 1 ELSE 0 END), 0) AS revoked_qrs,
            COALESCE(SUM(scan_count), 0) AS total_scans
        FROM qr_codes
        """
    ) or {}
    awaiting_row = fetch_one(
        """
        SELECT COUNT(*) AS cnt FROM products p
        WHERE NOT EXISTS (SELECT 1 FROM qr_codes qr WHERE qr.product_id = p.product_id AND qr.is_active = 1)
        """
    ) or {}

    clauses: list[str] = ["1=1"]
    params: list[Any] = []
    if status_filter == "active":
        clauses.append("qr.is_active = 1")
    elif status_filter == "revoked":
        clauses.append("qr.is_active = 0")
    clean_s = (search or "").strip()
    if clean_s:
        like = f"%{clean_s}%"
        clauses.append("(qr.qr_token LIKE %s OR p.product_code LIKE %s OR p.product_name LIKE %s OR u.full_name LIKE %s)")
        params.extend([like, like, like, like])

    where_sql = "WHERE " + " AND ".join(clauses)
    count_row = fetch_one(
        f"""
        SELECT COUNT(*) AS cnt
        FROM qr_codes qr
        JOIN products p ON p.product_id = qr.product_id
        JOIN users u ON u.user_id = p.manufacturer_id
        {where_sql}
        """,
        tuple(params),
    ) or {}
    total_items = int(count_row.get("cnt") or 0)
    total_pages = max(1, (total_items + per_page - 1) // per_page)
    page = max(1, min(page, total_pages))
    offset = (page - 1) * per_page

    rows = fetch_all(
        f"""
        SELECT qr.*, p.product_code, p.product_name, p.formulation_type,
               u.full_name AS manufacturer_name, u.organization_name AS manufacturer_org,
               bt.tx_status AS blockchain_status, bt.tx_hash
        FROM qr_codes qr
        JOIN products p ON p.product_id = qr.product_id
        JOIN users u ON u.user_id = p.manufacturer_id
        LEFT JOIN blockchain_transactions bt ON bt.entity_type = 'product' AND bt.entity_id = p.product_id
        {where_sql}
        ORDER BY qr.is_active DESC, qr.qr_id DESC
        LIMIT %s OFFSET %s
        """,
        tuple(params + [per_page, offset]),
    )
    return {
        "kpis": {
            "total_qrs": int(stats.get("total_qrs") or 0),
            "active_qrs": int(stats.get("active_qrs") or 0),
            "revoked_qrs": int(stats.get("revoked_qrs") or 0),
            "total_scans": int(stats.get("total_scans") or 0),
            "products_without_qr": int(awaiting_row.get("cnt") or 0),
        },
        "rows": rows,
        "total_items": total_items,
        "page": page,
        "per_page": per_page,
        "total_pages": total_pages,
    }


def _truthful_blockchain_badge(integrity_report: dict[str, Any]) -> dict[str, str]:
    """Map actual read-only verification status without falsely claiming historical verification."""
    st = integrity_report.get("status") or "verification_error"
    meta = INTEGRITY_STATUS_META.get(st, INTEGRITY_STATUS_META["verification_error"])
    labels = {
        "verified_match": "Blockchain Anchor & Provenance Verified",
        "reconciliation_required": "Historical Anchor Recorded — Chain Reconciliation Required",
        "pending_anchor": "Pending Blockchain Anchoring",
        "blockchain_unavailable": "Blockchain Node Temporarily Unavailable",
        "deployment_mismatch": "Blockchain Deployment Mismatch",
        "integrity_mismatch": "Data Integrity Mismatch Detected",
        "evidence_mismatch": "Supporting Evidence Mismatch",
        "evidence_missing": "Supporting Evidence Missing",
        "incomplete_lineage": "Incomplete Supply-Chain Lineage",
    }
    return {
        "status": st,
        "badge": meta["badge"],
        "headline": labels.get(st, meta["label"]),
        "explanation": integrity_report.get("explanation") or meta["summary"],
    }


def resolve_public_qr_token(
    token: str,
    *,
    increment_scan: bool = True,
    include_integrity_report: bool = False,
) -> dict[str, Any]:
    """Safely resolve a scanned consumer QR token without leaking sensitive PII or GPS coords."""
    clean_tok = (token or "").strip().upper()
    if not QR_TOKEN_RE.match(clean_tok):
        return {
            "state": "invalid",
            "token": clean_tok,
            "message": "Invalid verification token format. Expected format: ATQR- followed by 24 hexadecimal characters.",
        }

    qr_row = fetch_one(
        """
        SELECT qr.*, p.product_code, p.product_name, p.formulation_type,
               p.product_description, p.output_quantity, p.output_unit, p.batch_size, p.batch_unit,
               p.package_count, p.net_quantity_per_package, p.net_package_unit,
               p.facility_reference, p.manufactured_at, p.manufacture_date, p.expiry_date, p.product_status,
               u.organization_name AS manufacturer_org, u.full_name AS manufacturer_name
        FROM qr_codes qr
        JOIN products p ON p.product_id = qr.product_id
        JOIN users u ON u.user_id = p.manufacturer_id
        WHERE qr.qr_token = %s
        """,
        (clean_tok,),
    )
    if not qr_row:
        return {
            "state": "not_found",
            "token": clean_tok,
            "message": "No verification record was found for this QR code token.",
        }

    if int(qr_row.get("is_active") or 0) != 1:
        return {
            "state": "revoked",
            "token": clean_tok,
            "product_code": qr_row["product_code"],
            "product_name": qr_row["product_name"],
            "revoked_at": _format_utc_z(qr_row.get("revoked_at")),
            "revocation_reason": qr_row.get("revocation_reason") or "Superseded or deactivated by manufacturer.",
            "replaced": bool(qr_row.get("replaced_by_qr_id")),
            "message": "This QR code label has been revoked by the manufacturer and is no longer active.",
        }

    if increment_scan:
        now_utc = _utc_now_naive()
        with db_transaction() as (_c, cur):
            cur.execute(
                "UPDATE qr_codes SET scan_count = scan_count + 1, last_scanned_at = %s WHERE qr_id = %s AND is_active = 1",
                (now_utc, int(qr_row["qr_id"])),
            )
            cur.execute("SELECT scan_count, last_scanned_at FROM qr_codes WHERE qr_id = %s", (int(qr_row["qr_id"]),))
            updated = cur.fetchone()
            if updated:
                qr_row["scan_count"] = updated["scan_count"]
                qr_row["last_scanned_at"] = updated["last_scanned_at"]

    # Run genuine read-only Day 17 product lineage & blockchain verification
    integrity = verify_product_integrity(qr_row["product_code"])
    chain_summary = _truthful_blockchain_badge(integrity)
    sanitized = integrity.get("sanitized_consumer_summary") or {}

    out = {
        "state": "active",
        "token": clean_tok,
        "product": {
            "product_code": qr_row["product_code"],
            "product_name": qr_row["product_name"],
            "formulation_type": qr_row["formulation_type"],
            "product_description": qr_row.get("product_description"),
            "manufacturer_org": qr_row.get("manufacturer_org") or qr_row.get("manufacturer_name"),
            "facility_reference": qr_row.get("facility_reference"),
            "manufactured_at_utc": _format_utc_z(qr_row.get("manufactured_at") or qr_row.get("manufacture_date")),
            "expiry_date": str(qr_row["expiry_date"]),
            "output_quantity": str(qr_row.get("output_quantity") if qr_row.get("output_quantity") is not None else qr_row["batch_size"]),
            "output_unit": qr_row.get("output_unit") or qr_row["batch_unit"],
            "package_count": qr_row.get("package_count"),
            "net_quantity_per_package": str(qr_row["net_quantity_per_package"]) if qr_row.get("net_quantity_per_package") is not None else None,
            "net_package_unit": qr_row.get("net_package_unit"),
            "product_status": qr_row.get("product_status"),
        },
        "qr": {
            "verification_url": qr_row["verification_url"],
            "scan_count": int(qr_row.get("scan_count") or 0),
            "last_scanned_at_utc": _format_utc_z(qr_row.get("last_scanned_at")),
            "created_at_utc": _format_utc_z(qr_row.get("created_at")),
            "image_sha256": qr_row.get("image_sha256"),
        },
        "blockchain": {
            **chain_summary,
            "tx_hash": (integrity.get("product_event") or {}).get("tx_hash"),
            "block_number": (integrity.get("product_event") or {}).get("block_number"),
            "tx_status": (integrity.get("product_event") or {}).get("tx_status"),
        },
        "ingredients": sanitized.get("ingredients") or [],
    }
    if include_integrity_report:
        out["_integrity_report"] = integrity
    return out


def _resolve_verified_demo_product() -> dict[str, Any] | None:
    """Return strictly allowlisted public-safe metadata for the retained demonstration product."""
    prod = fetch_one(
        """
        SELECT product_id, product_code, product_name, formulation_type,
               output_quantity, output_unit, batch_size, batch_unit,
               product_status, photo_path, photo_sha256
        FROM products
        WHERE product_code = %s
        LIMIT 1
        """,
        (PUBLIC_DEMO_PRODUCT_CODE,),
    )
    if not prod:
        return None
    if (prod.get("product_status") or "").lower() in ("rejected", "recalled"):
        return None
    return prod


def _resolve_verified_demo_qr_path(active_qr: dict[str, Any] | None) -> Path | None:
    """Validate active demo QR PNG file existence and SHA-256 without regenerating files."""
    if not active_qr or int(active_qr.get("is_active") or 0) != 1:
        return None
    path_obj = resolve_safe_qr_path(active_qr.get("qr_image_path"))
    if path_obj is None or not path_obj.is_file():
        return None
    expected_sha = (active_qr.get("image_sha256") or "").strip().lower()
    if expected_sha and hashlib.sha256(path_obj.read_bytes()).hexdigest() != expected_sha:
        return None
    return path_obj


def _resolve_verified_demo_photo_path(prod: dict[str, Any] | None) -> tuple[Path, str] | None:
    """Validate optional demo product photograph path and SHA-256 without exposing private paths."""
    if not prod:
        return None
    photo_rel = prod.get("photo_path")
    path_obj = resolve_safe_photo_path(photo_rel)
    if path_obj is None or not path_obj.is_file():
        return None
    data = path_obj.read_bytes()
    expected_sha = (prod.get("photo_sha256") or "").strip().lower()
    if expected_sha and hashlib.sha256(data).hexdigest() != expected_sha:
        return None
    ext = path_obj.suffix.lower()
    mimetype = "image/png" if ext == ".png" else "image/jpeg"
    return path_obj, mimetype


def get_public_demo_qr_showcase() -> dict[str, Any] | None:
    """Fetch public-safe showcase metadata, active QR token, and live integrity status for the retained demo product."""
    prod = _resolve_verified_demo_product()
    if not prod:
        return None

    qr_data = get_product_qr_management_data(PUBLIC_DEMO_PRODUCT_CODE)
    active_qr = qr_data.get("active_qr")
    if not active_qr or int(active_qr.get("is_active") or 0) != 1:
        return None

    qr_path = _resolve_verified_demo_qr_path(active_qr)
    if qr_path is None:
        return None

    photo_info = _resolve_verified_demo_photo_path(prod)
    integrity = verify_product_integrity(PUBLIC_DEMO_PRODUCT_CODE)
    chain_summary = _truthful_blockchain_badge(integrity)

    out_qty = prod.get("output_quantity") if prod.get("output_quantity") is not None else prod.get("batch_size")
    out_unit = prod.get("output_unit") or prod.get("batch_unit")

    return {
        "product_code": prod["product_code"],
        "product_name": prod["product_name"],
        "formulation_type": prod["formulation_type"],
        "output_quantity": str(out_qty) if out_qty is not None else None,
        "output_unit": out_unit,
        "has_product_image": photo_info is not None,
        "qr_token": active_qr["qr_token"],
        "blockchain": chain_summary,
    }


def get_public_demo_qr_image_file() -> tuple[Path, str]:
    """Return verified existing active PNG QR file for the retained demonstration product."""
    prod = _resolve_verified_demo_product()
    if not prod:
        raise QrServiceError("Demonstration product not available.", 404)
    qr_data = get_product_qr_management_data(PUBLIC_DEMO_PRODUCT_CODE)
    path_obj = _resolve_verified_demo_qr_path(qr_data.get("active_qr"))
    if path_obj is None:
        raise QrServiceError("Active demonstration QR image not available.", 404)
    return path_obj, "image/png"


def get_public_demo_product_image_file() -> tuple[Path, str]:
    """Return verified product photograph for the retained demonstration product if available."""
    prod = _resolve_verified_demo_product()
    if not prod:
        raise QrServiceError("Demonstration product not available.", 404)
    qr_data = get_product_qr_management_data(PUBLIC_DEMO_PRODUCT_CODE)
    if not qr_data.get("active_qr"):
        raise QrServiceError("Demonstration product showcase not active.", 404)
    photo_info = _resolve_verified_demo_photo_path(prod)
    if photo_info is None:
        raise QrServiceError("Demonstration product image not available.", 404)
    return photo_info
