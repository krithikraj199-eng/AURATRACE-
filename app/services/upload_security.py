"""Secure collection photograph validation, EXIF stripping, and private file storage."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
from io import BytesIO
from pathlib import Path
import re
import uuid

from flask import current_app, has_app_context
from PIL import Image, ImageOps, UnidentifiedImageError

BASE_DIR = Path(__file__).resolve().parent.parent.parent
UPLOADS_ROOT = BASE_DIR / "uploads"
COLLECTIONS_DIR = UPLOADS_ROOT / "collections"
PROCESSING_DIR = UPLOADS_ROOT / "processing"
CERTIFICATES_DIR = UPLOADS_ROOT / "certificates"
PRODUCTS_DIR = UPLOADS_ROOT / "products"
ALLOWED_UPLOAD_SUBDIRS = ("collections", "processing", "certificates", "products")


def get_uploads_root() -> Path:
    """Return private uploads root, honoring isolated per-app test upload directories."""
    if has_app_context() and current_app.config.get("UPLOADS_ROOT"):
        return Path(current_app.config["UPLOADS_ROOT"]).resolve()
    return UPLOADS_ROOT.resolve()

MAX_PHOTO_BYTES = 5 * 1024 * 1024  # 5 MiB
MAX_IMAGE_WIDTH = 6000
MAX_IMAGE_HEIGHT = 6000
MIN_IMAGE_WIDTH = 16
MIN_IMAGE_HEIGHT = 16

ALLOWED_PIL_FORMATS = {
    "JPEG": ("jpg", "image/jpeg"),
    "PNG": ("png", "image/png"),
}

SAFE_PHOTO_REF_RE = re.compile(r"^(collections|processing|certificates|products)/[a-f0-9]{32}\.(jpg|png|pdf)$")

PDF_HEADER_RE = re.compile(rb"^%PDF-[12]\.\d")
PDF_OBJ_RE = re.compile(rb"\d+\s+\d+\s+obj\b")
PDF_DISALLOWED_DIRECTIVES_RE = re.compile(
    rb"/(JavaScript|JS|OpenAction|AA|Launch|RichMedia|EmbeddedFile|GoToE|GoToR|SubmitForm|ImportData)\b",
    re.IGNORECASE,
)


class UploadValidationError(Exception):
    """Raised when an uploaded photograph fails format, size, or safety checks."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


@dataclass(frozen=True)
class PreparedPhoto:
    """In-memory sanitized photograph bytes and SHA-256 digest ready for persistence."""

    relative_path: str
    clean_bytes: bytes
    sha256_hex: str
    mime_type: str


def sanitize_and_prepare_photo(
    file_storage,
    *,
    subdir: str = "collections",
    allow_pdf: bool = False,
) -> PreparedPhoto | None:
    """Validate real JPEG/PNG (or safe PDF when allowed), strip EXIF/GPS metadata, and compute SHA-256."""
    if subdir not in ALLOWED_UPLOAD_SUBDIRS:
        raise UploadValidationError("Unsupported private upload bucket.", 400)
    if file_storage is None or not getattr(file_storage, "filename", ""):
        return None

    filename = str(file_storage.filename).strip()
    if not filename:
        return None
    if "\x00" in filename:
        raise UploadValidationError("Invalid upload filename.")

    stream = file_storage.stream
    stream.seek(0)
    raw_bytes = stream.read(MAX_PHOTO_BYTES + 1)
    if not raw_bytes:
        raise UploadValidationError("Uploaded evidence file is empty.")
    if len(raw_bytes) > MAX_PHOTO_BYTES:
        raise UploadValidationError("Uploaded file exceeds the 5 MB maximum upload limit.")

    if allow_pdf and raw_bytes.startswith(b"%PDF-"):
        if not PDF_HEADER_RE.match(raw_bytes):
            raise UploadValidationError("Uploaded PDF header is malformed (expected PDF 1.x or 2.x).")
        if b"%%EOF" not in raw_bytes[-4096:]:
            raise UploadValidationError("Uploaded PDF certificate appears corrupted or truncated.")
        if not PDF_OBJ_RE.search(raw_bytes) or b"endobj" not in raw_bytes:
            raise UploadValidationError("Uploaded PDF certificate lacks valid internal PDF object structure.")
        if PDF_DISALLOWED_DIRECTIVES_RE.search(raw_bytes):
            raise UploadValidationError(
                "Uploaded PDF certificate contains disallowed active scripts, actions, or embedded objects."
            )
        safe_rel = f"{subdir}/{uuid.uuid4().hex}.pdf"
        digest_hex = hashlib.sha256(raw_bytes).hexdigest()
        return PreparedPhoto(
            relative_path=safe_rel,
            clean_bytes=raw_bytes,
            sha256_hex=digest_hex,
            mime_type="application/pdf",
        )

    previous_max = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = MAX_IMAGE_WIDTH * MAX_IMAGE_HEIGHT
    try:
        try:
            with Image.open(BytesIO(raw_bytes)) as probe:
                detected_format = (probe.format or "").upper()
                if detected_format not in ALLOWED_PIL_FORMATS:
                    allowed_msg = "JPEG, PNG, or PDF" if allow_pdf else "JPEG and PNG"
                    raise UploadValidationError(
                        f"Unsupported file format. Only genuine {allowed_msg} files are accepted."
                    )
                probe.verify()

            with Image.open(BytesIO(raw_bytes)) as img:
                width, height = img.size
                if width < MIN_IMAGE_WIDTH or height < MIN_IMAGE_HEIGHT:
                    raise UploadValidationError("Photograph dimensions are too small (minimum 16x16 px).")
                if width > MAX_IMAGE_WIDTH or height > MAX_IMAGE_HEIGHT:
                    raise UploadValidationError(
                        f"Photograph dimensions exceed {MAX_IMAGE_WIDTH}x{MAX_IMAGE_HEIGHT} px limit."
                    )

                transposed = ImageOps.exif_transpose(img)
                ext, mime_type = ALLOWED_PIL_FORMATS[detected_format]
                out_buf = BytesIO()

                if detected_format == "JPEG":
                    clean = transposed.convert("RGB")
                    clean.save(out_buf, format="JPEG", quality=88, optimize=True)
                else:
                    mode = "RGBA" if "A" in transposed.getbands() else "RGB"
                    clean = transposed.convert(mode)
                    clean.save(out_buf, format="PNG", optimize=True)

                clean_bytes = out_buf.getvalue()
        except Image.DecompressionBombError as exc:
            raise UploadValidationError("Photograph image resolution is dangerously large.") from exc
        except (UnidentifiedImageError, OSError) as exc:
            allowed_msg = "JPEG, PNG, or PDF" if allow_pdf else "JPEG or PNG"
            raise UploadValidationError(
                f"Uploaded file is not a valid readable {allowed_msg} file."
            ) from exc
    finally:
        Image.MAX_IMAGE_PIXELS = previous_max

    safe_rel = f"{subdir}/{uuid.uuid4().hex}.{ext}"
    digest_hex = hashlib.sha256(clean_bytes).hexdigest()
    return PreparedPhoto(
        relative_path=safe_rel,
        clean_bytes=clean_bytes,
        sha256_hex=digest_hex,
        mime_type=mime_type,
    )


def resolve_safe_photo_path(relative_path: str | None) -> Path | None:
    """Resolve a stored relative upload path inside `uploads/{collections,processing,...}/`, blocking traversal."""
    if not relative_path or not SAFE_PHOTO_REF_RE.match(relative_path):
        return None
    bucket = relative_path.split("/", 1)[0]
    if bucket not in ALLOWED_UPLOAD_SUBDIRS:
        return None
    uploads_root = get_uploads_root()
    uploads_root.mkdir(parents=True, exist_ok=True)
    bucket_root = uploads_root / bucket
    bucket_root.mkdir(parents=True, exist_ok=True)
    candidate = (uploads_root / relative_path).resolve()
    resolved_bucket_root = bucket_root.resolve()
    if not candidate.is_relative_to(resolved_bucket_root):
        return None
    return candidate


def write_prepared_photo(prepared: PreparedPhoto) -> Path:
    """Persist sanitized bytes to private collection storage outside `app/static/`."""
    target = resolve_safe_photo_path(prepared.relative_path)
    if target is None:
        raise UploadValidationError("Resolved upload path failed safety containment check.", 500)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(prepared.clean_bytes)
    return target


def delete_photo_file(relative_path: str | None) -> None:
    """Safely delete an uploaded photograph file during rollback cleanup."""
    target = resolve_safe_photo_path(relative_path)
    if target is not None and target.exists():
        target.unlink(missing_ok=True)
