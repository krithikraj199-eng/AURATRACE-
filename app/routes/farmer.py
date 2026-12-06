"""Farmer / collector herb batch registration, directory, photo serving, and origin log routes."""

from __future__ import annotations

from datetime import datetime
import uuid

from flask import (
    Blueprint,
    abort,
    flash,
    g,
    make_response,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)

from app.auth.decorators import role_required
from app.services.catalog_service import list_active_catalog_herbs, seed_botanical_catalog
from app.services.collection_service import (
    ALLOWED_BATCH_STATUSES,
    ALLOWED_CAPTURE_METHODS,
    ALLOWED_COLLECTION_TYPES,
    ALLOWED_UNITS,
    CollectionValidationError,
    get_collector_batch_detail,
    list_collector_batches,
    list_collector_collections,
    list_collector_locations,
    register_herb_collection,
)
from app.services.upload_security import UploadValidationError, resolve_safe_photo_path

farmer_bp = Blueprint("farmer", __name__, url_prefix="/farmer")

COLLECTION_TYPE_LABELS = {
    "cultivated": "Cultivated Farm Harvest",
    "wild_harvested": "Wild Botanical Collection",
}


def _safe_int(value: str | None, default: int, *, minimum: int = 1) -> int:
    try:
        return max(minimum, int(value or default))
    except (TypeError, ValueError):
        return default


def _issue_submission_token() -> str:
    tokens = list(session.get("collection_tokens") or [])
    new_token = uuid.uuid4().hex
    tokens.append(new_token)
    if len(tokens) > 8:
        tokens = tokens[-8:]
    session["collection_tokens"] = tokens
    return new_token


def _consume_submission_token(candidate: str | None) -> bool:
    clean = (candidate or "").strip()
    if not clean:
        return False
    tokens = list(session.get("collection_tokens") or [])
    if clean not in tokens:
        return False
    tokens.remove(clean)
    session["collection_tokens"] = tokens
    return True


def _ensure_herbs_catalog():
    herbs = list_active_catalog_herbs()
    if not herbs:
        seed_botanical_catalog()
        herbs = list_active_catalog_herbs()
    return herbs


@farmer_bp.route("/batches", methods=["GET"])
@role_required("farmer_collector")
def batches_directory():
    """Searchable, filterable, paginated directory of the authenticated collector's herb batches."""
    search = (request.args.get("search") or "").strip()
    herb_raw = (request.args.get("herb_id") or "").strip()
    herb_id = _safe_int(herb_raw, 0, minimum=0) if herb_raw else None
    batch_status = (request.args.get("batch_status") or "").strip()
    date_from = (request.args.get("date_from") or "").strip()
    date_to = (request.args.get("date_to") or "").strip()
    sort_by = (request.args.get("sort_by") or "created_at").strip()
    sort_dir = (request.args.get("sort_dir") or "desc").strip().lower()
    page = _safe_int(request.args.get("page"), 1)

    result = list_collector_batches(
        g.current_user["user_id"],
        search=search,
        herb_id=herb_id,
        batch_status=batch_status,
        date_from=date_from,
        date_to=date_to,
        sort_by=sort_by,
        sort_dir=sort_dir,
        page=page,
        per_page=10,
    )

    return render_template(
        "farmer/batches.html",
        result=result,
        herbs=_ensure_herbs_catalog(),
        allowed_statuses=ALLOWED_BATCH_STATUSES,
        filters={
            "search": search,
            "herb_id": str(herb_id) if herb_id else "",
            "batch_status": batch_status,
            "date_from": date_from,
            "date_to": date_to,
            "sort_by": sort_by,
            "sort_dir": sort_dir if sort_dir in ("asc", "desc") else "desc",
        },
        farmer_section="batches",
    )


@farmer_bp.route("/batches/new", methods=["GET", "POST"])
@role_required("farmer_collector")
def register_batch():
    """Render and handle farmer herb batch registration with manual coordinates & photo upload."""
    herbs = _ensure_herbs_catalog()
    default_ts = datetime.utcnow().strftime("%Y-%m-%dT%H:%M")

    if request.method == "GET":
        token = _issue_submission_token()
        return render_template(
            "farmer/register_batch.html",
            herbs=herbs,
            collection_types=ALLOWED_COLLECTION_TYPES,
            collection_type_labels=COLLECTION_TYPE_LABELS,
            allowed_units=ALLOWED_UNITS,
            submission_token=token,
            form_data={
                "collection_date": default_ts,
                "unit": "kg",
                "collection_type": "cultivated",
                "location_capture_method": "manual",
            },
            farmer_section="register",
        )

    # Guard against accidental replay / double POST
    submitted_token = request.form.get("submission_token")
    if not _consume_submission_token(submitted_token):
        flash(
            "Duplicate or expired form submission blocked to prevent duplicate batch creation. Review below or submit fresh.",
            "warning",
        )
        fresh_token = _issue_submission_token()
        return (
            render_template(
                "farmer/register_batch.html",
                herbs=herbs,
                collection_types=ALLOWED_COLLECTION_TYPES,
                collection_type_labels=COLLECTION_TYPE_LABELS,
                allowed_units=ALLOWED_UNITS,
                submission_token=fresh_token,
                form_data=request.form,
                farmer_section="register",
            ),
            409,
        )

    try:
        outcome = register_herb_collection(
            collector_id=g.current_user["user_id"],
            form_data=request.form,
            photo_file=request.files.get("collection_photo"),
            ip_address=request.remote_addr or "127.0.0.1",
        )
    except CollectionValidationError as exc:
        for err in exc.errors:
            flash(err, "error")
        fresh_token = _issue_submission_token()
        return (
            render_template(
                "farmer/register_batch.html",
                herbs=herbs,
                collection_types=ALLOWED_COLLECTION_TYPES,
                collection_type_labels=COLLECTION_TYPE_LABELS,
                allowed_units=ALLOWED_UNITS,
                submission_token=fresh_token,
                form_data=request.form,
                farmer_section="register",
            ),
            exc.status_code,
        )
    except UploadValidationError as exc:
        flash(exc.message, "error")
        fresh_token = _issue_submission_token()
        return (
            render_template(
                "farmer/register_batch.html",
                herbs=herbs,
                collection_types=ALLOWED_COLLECTION_TYPES,
                collection_type_labels=COLLECTION_TYPE_LABELS,
                allowed_units=ALLOWED_UNITS,
                submission_token=fresh_token,
                form_data=request.form,
                farmer_section="register",
            ),
            exc.status_code,
        )

    flash(
        f"Herb batch {outcome['batch_code']} saved to MySQL with pending SHA-256 fingerprint ({outcome['data_hash'][:12]}...).",
        "success",
    )
    return redirect(url_for("farmer.batch_detail", batch_code=outcome["batch_code"]))


@farmer_bp.route("/batches/<batch_code>", methods=["GET"])
@role_required("farmer_collector")
def batch_detail(batch_code: str):
    """Display collector-owned batch profile, initial hash, photo, and traceability timeline."""
    detail, status_code = get_collector_batch_detail(
        batch_code,
        g.current_user["user_id"],
        g.current_user["role"],
    )
    if status_code == 404:
        abort(404)
    if status_code == 403 or detail is None:
        abort(403)

    return render_template(
        "farmer/batch_detail.html",
        detail=detail,
        collection_type_labels=COLLECTION_TYPE_LABELS,
        farmer_section="batches",
    )


@farmer_bp.route("/batches/<batch_code>/photo", methods=["GET"])
@role_required("farmer_collector")
def batch_photo(batch_code: str):
    """Serve private sanitized collection photograph strictly to the owning collector."""
    detail, status_code = get_collector_batch_detail(
        batch_code,
        g.current_user["user_id"],
        g.current_user["role"],
    )
    if status_code == 404:
        abort(404)
    if status_code == 403 or detail is None:
        abort(403)

    collection = detail.get("collection") or {}
    photo_rel = collection.get("photo_path")
    safe_path = resolve_safe_photo_path(photo_rel)
    if safe_path is None or not safe_path.exists():
        abort(404)

    response = make_response(send_file(safe_path, conditional=True))
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@farmer_bp.route("/collections", methods=["GET"])
@role_required("farmer_collector")
def collection_logs():
    """Paginated list of geo-tagged harvest origin logs owned by the collector."""
    search = (request.args.get("search") or "").strip()
    page = _safe_int(request.args.get("page"), 1)
    result = list_collector_collections(
        g.current_user["user_id"],
        search=search,
        page=page,
        per_page=12,
    )
    return render_template(
        "farmer/collections.html",
        result=result,
        search=search,
        collection_type_labels=COLLECTION_TYPE_LABELS,
        farmer_section="collections",
    )


@farmer_bp.route("/locations", methods=["GET"])
@role_required("farmer_collector")
def collection_locations():
    """Collector-only interactive Leaflet map and privacy-aware location directory."""
    herb_raw = (request.args.get("herb_id") or "").strip()
    herb_id = _safe_int(herb_raw, 0, minimum=0) if herb_raw else None
    collection_type = (request.args.get("collection_type") or "").strip()
    capture_method = (request.args.get("capture_method") or "").strip().lower()
    date_from = (request.args.get("date_from") or "").strip()
    date_to = (request.args.get("date_to") or "").strip()

    result = list_collector_locations(
        g.current_user["user_id"],
        herb_id=herb_id,
        collection_type=collection_type,
        capture_method=capture_method,
        date_from=date_from,
        date_to=date_to,
        limit=50,
    )

    return render_template(
        "farmer/locations.html",
        result=result,
        herbs=_ensure_herbs_catalog(),
        collection_types=ALLOWED_COLLECTION_TYPES,
        collection_type_labels=COLLECTION_TYPE_LABELS,
        capture_methods=ALLOWED_CAPTURE_METHODS,
        filters={
            "herb_id": str(herb_id) if herb_id else "",
            "collection_type": collection_type,
            "capture_method": capture_method,
            "date_from": date_from,
            "date_to": date_to,
        },
        farmer_section="locations",
    )
