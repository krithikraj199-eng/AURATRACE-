"""Manufacturer ingredient inventory, multi-herb formulation, product directory, and traceability routes."""

from __future__ import annotations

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
from app.services.custody_service import STAGE_LABELS
from app.services.integrity_service import INTEGRITY_STATUS_META, verify_product_integrity
from app.services.manufacturing_service import (
    ALLOWED_FORMULATION_TYPES,
    ALLOWED_OUTPUT_UNITS,
    extract_ingredient_items,
    get_product_detail_for_viewer,
    list_eligible_ingredients_for_manufacturer,
    list_manufacturer_inventory,
    list_products_for_viewer,
    record_manufactured_product,
)
from app.services.qr_service import (
    QrServiceError,
    generate_product_qr,
    get_product_qr_management_data,
    get_qr_file_for_viewer,
    list_qrs_for_manufacturer,
    revoke_product_qr,
)
from app.services.upload_security import resolve_safe_photo_path

manufacturer_bp = Blueprint("manufacturer", __name__, url_prefix="/manufacturer")


def _safe_int(value: str | None, default: int, *, minimum: int = 1) -> int:
    try:
        return max(minimum, int(value or default))
    except (TypeError, ValueError):
        return default


def _issue_mfg_token() -> str:
    tokens = list(session.get("manufacturer_tokens") or [])
    new_token = uuid.uuid4().hex
    tokens.append(new_token)
    if len(tokens) > 8:
        tokens = tokens[-8:]
    session["manufacturer_tokens"] = tokens
    return new_token


def _consume_mfg_token(candidate: str | None) -> bool:
    clean = (candidate or "").strip()
    if not clean:
        return False
    tokens = list(session.get("manufacturer_tokens") or [])
    if clean not in tokens:
        return False
    tokens.remove(clean)
    session["manufacturer_tokens"] = tokens
    return True


def _dashboard_home_url() -> str:
    if g.current_user["role"] == "administrator":
        return url_for("dashboard.admin_home")
    return url_for("dashboard.manufacturer_home")


@manufacturer_bp.route("/ingredients", methods=["GET"])
@role_required("manufacturer")
def ingredient_inventory():
    """Directory showing held manufacturing-ready stock separately from QA-passed stock awaiting transfer."""
    scope = (request.args.get("scope") or "all").strip().lower()
    if scope not in ("all", "held", "incoming", "exhausted"):
        scope = "all"
    search = (request.args.get("search") or "").strip()
    sort_by = (request.args.get("sort_by") or "updated_at").strip()
    sort_dir = (request.args.get("sort_dir") or "desc").strip().lower()
    page = _safe_int(request.args.get("page"), 1)

    listing = list_manufacturer_inventory(
        g.current_user["user_id"],
        scope=scope,
        search=search,
        sort_by=sort_by,
        sort_dir=sort_dir,
        page=page,
        per_page=12,
    )
    return render_template(
        "manufacturer/ingredients.html",
        listing=listing,
        scope=scope,
        search=search,
        sort_by=sort_by,
        sort_dir=sort_dir,
        mfg_section="ingredients",
        dashboard_home_url=_dashboard_home_url(),
    )


@manufacturer_bp.route("/products", methods=["GET"])
@role_required("manufacturer", "administrator")
def products_list():
    """Searchable, filterable directory of finished Ayurvedic formulations."""
    search = (request.args.get("search") or "").strip()
    formulation_type = (request.args.get("formulation_type") or "").strip()
    sort_by = (request.args.get("sort_by") or "manufactured_at").strip()
    sort_dir = (request.args.get("sort_dir") or "desc").strip().lower()
    page = _safe_int(request.args.get("page"), 1)

    listing = list_products_for_viewer(
        g.current_user["user_id"],
        g.current_user["role"],
        search=search,
        formulation_type=formulation_type,
        sort_by=sort_by,
        sort_dir=sort_dir,
        page=page,
        per_page=12,
    )
    return render_template(
        "manufacturer/products.html",
        listing=listing,
        search=search,
        formulation_type=formulation_type,
        formulation_types=ALLOWED_FORMULATION_TYPES,
        sort_by=sort_by,
        sort_dir=sort_dir,
        is_admin_readonly=g.current_user["role"] == "administrator",
        mfg_section="products",
        dashboard_home_url=_dashboard_home_url(),
    )


@manufacturer_bp.route("/products/new", methods=["GET", "POST"])
@role_required("manufacturer")
def new_product():
    """Four-section multi-herb Ayurvedic formulation & product manufacturing workflow."""
    user = g.current_user
    eligible_ingredients = list_eligible_ingredients_for_manufacturer(user["user_id"])

    if request.method == "GET":
        pre_batch_code = (request.args.get("batch_code") or "").strip()
        initial_rows: list[dict[str, str]] = []
        if pre_batch_code:
            for b in eligible_ingredients:
                if b["batch_code"].lower() == pre_batch_code.lower():
                    initial_rows.append({"batch_id": str(b["batch_id"]), "quantity": ""})
                    break
        if not initial_rows and eligible_ingredients:
            initial_rows.append({"batch_id": "", "quantity": ""})

        default_facility = (user.get("organization_name") or "").strip()
        return render_template(
            "manufacturer/new_product.html",
            eligible_ingredients=eligible_ingredients,
            formulation_types=ALLOWED_FORMULATION_TYPES,
            output_units=ALLOWED_OUTPUT_UNITS,
            submission_token=_issue_mfg_token(),
            form_data={"facility_reference": default_facility},
            ingredient_rows=initial_rows,
            mfg_section="new",
            dashboard_home_url=_dashboard_home_url(),
        )

    submitted_items = extract_ingredient_items(request.form)

    if not _consume_mfg_token(request.form.get("submission_token")):
        flash(
            "Duplicate or expired manufacturing submission blocked. Please verify ingredient allocations before submitting once.",
            "warning",
        )
        return (
            render_template(
                "manufacturer/new_product.html",
                eligible_ingredients=eligible_ingredients,
                formulation_types=ALLOWED_FORMULATION_TYPES,
                output_units=ALLOWED_OUTPUT_UNITS,
                submission_token=_issue_mfg_token(),
                form_data=request.form,
                ingredient_rows=submitted_items or [{"batch_id": "", "quantity": ""}],
                mfg_section="new",
                dashboard_home_url=_dashboard_home_url(),
            ),
            409,
        )

    outcome, errors, status_code = record_manufactured_product(
        user["user_id"],
        request.form,
        submitted_items,
        photo_file=request.files.get("product_photo"),
    )
    if outcome is None:
        for err in errors:
            flash(err, "error")
        eligible_ingredients = list_eligible_ingredients_for_manufacturer(user["user_id"])
        return (
            render_template(
                "manufacturer/new_product.html",
                eligible_ingredients=eligible_ingredients,
                formulation_types=ALLOWED_FORMULATION_TYPES,
                output_units=ALLOWED_OUTPUT_UNITS,
                submission_token=_issue_mfg_token(),
                form_data=request.form,
                ingredient_rows=submitted_items or [{"batch_id": "", "quantity": ""}],
                mfg_section="new",
                dashboard_home_url=_dashboard_home_url(),
            ),
            status_code,
        )

    exhausted_note = (
        f" Exhausted batches transitioned to 'manufactured': {', '.join(outcome['exhausted_batches'])}."
        if outcome.get("exhausted_batches")
        else ""
    )
    flash(
        f"Finished product {outcome['product_code']} registered with {outcome['ingredient_count']} verified herb batch(es) "
        f"({outcome['output_quantity']} {outcome['output_unit']}).{exhausted_note}",
        "success",
    )
    return redirect(url_for("manufacturer.product_detail", product_code=outcome["product_code"]))


@manufacturer_bp.route("/products/<product_code>", methods=["GET"])
@role_required("manufacturer", "administrator")
def product_detail(product_code: str):
    """Display finished product profile, ingredient allocations, SHA-256 verification, and lineage tree."""
    detail, status_code = get_product_detail_for_viewer(
        product_code,
        g.current_user["user_id"],
        g.current_user["role"],
    )
    if status_code in (403, 404) or detail is None:
        abort(status_code)

    integrity_report = verify_product_integrity(product_code)
    qr_data = get_product_qr_management_data(product_code)
    return render_template(
        "manufacturer/detail.html",
        detail=detail,
        integrity_report=integrity_report,
        qr_data=qr_data,
        status_meta=INTEGRITY_STATUS_META,
        stage_labels=STAGE_LABELS,
        mfg_section="products",
        dashboard_home_url=_dashboard_home_url(),
    )


@manufacturer_bp.route("/qr", methods=["GET"])
@role_required("manufacturer", "administrator")
def qr_directory():
    """Directory of finished products and their active/revoked QR codes."""
    status_filter = (request.args.get("status") or "all").strip().lower()
    if status_filter not in ("all", "active", "revoked", "missing"):
        status_filter = "all"
    search = (request.args.get("search") or "").strip()
    page = _safe_int(request.args.get("page"), 1)
    if g.current_user["role"] == "administrator":
        return redirect(url_for("admin.admin_qr_codes", status=status_filter, search=search, page=page))

    listing = list_qrs_for_manufacturer(
        g.current_user["user_id"],
        status_filter=status_filter,
        search=search,
        page=page,
        per_page=12,
    )
    return render_template(
        "manufacturer/qr_directory.html",
        listing=listing,
        status_filter=status_filter,
        search=search,
        mfg_section="qr",
        dashboard_home_url=_dashboard_home_url(),
    )


@manufacturer_bp.route("/products/<product_code>/qr/generate", methods=["POST"])
@role_required("manufacturer")
def generate_qr(product_code: str):
    """Generate active scannable PNG and SVG verification QR code for owned product."""
    try:
        res = generate_product_qr(
            product_code=product_code,
            manufacturer_user_id=int(g.current_user["user_id"]),
            ip_address=request.remote_addr,
        )
        flash(
            f"Generated QR code {res['qr_token']} (PNG & SVG verified) for {res['product_code']}.",
            "success",
        )
    except QrServiceError as err:
        flash(err.message, "warning" if err.status_code == 409 else "error")
        if err.status_code in (403, 404):
            abort(err.status_code)
    return redirect(url_for("manufacturer.product_detail", product_code=product_code))


@manufacturer_bp.route("/products/<product_code>/qr/revoke", methods=["POST"])
@role_required("manufacturer")
def revoke_qr(product_code: str):
    """Revoke active product QR code atomically, optionally generating an immediate replacement."""
    reason = (request.form.get("revocation_reason") or "").strip()
    replace = (request.form.get("action_mode") or "").strip().lower() == "replace"
    try:
        res = revoke_product_qr(
            product_code=product_code,
            manufacturer_user_id=int(g.current_user["user_id"]),
            reason=reason,
            replace=replace,
            ip_address=request.remote_addr,
        )
        if res["replaced"]:
            flash(
                f"Revoked {res['revoked_token']} and issued replacement QR {res['new_token']}.",
                "success",
            )
        else:
            flash(f"Revoked QR token {res['revoked_token']}. Public scans will now reject this label.", "warning")
    except QrServiceError as err:
        flash(err.message, "warning" if err.status_code == 409 else "error")
        if err.status_code in (403, 404):
            abort(err.status_code)
    return redirect(url_for("manufacturer.product_detail", product_code=product_code))


@manufacturer_bp.route("/products/<product_code>/qr/label", methods=["GET"])
@role_required("manufacturer", "administrator")
def printable_qr_label(product_code: str):
    """Render clean printable packaging label sheet with active QR and honest chain status."""
    detail, status_code = get_product_detail_for_viewer(
        product_code,
        g.current_user["user_id"],
        g.current_user["role"],
    )
    if status_code in (403, 404) or detail is None:
        abort(status_code)

    qr_data = get_product_qr_management_data(product_code)
    active_qr = qr_data.get("active_qr")
    if not active_qr:
        flash("Generate an active QR code before opening the printable packaging label.", "warning")
        return redirect(url_for("manufacturer.product_detail", product_code=product_code))

    integrity_report = verify_product_integrity(product_code)
    return render_template(
        "manufacturer/qr_label.html",
        detail=detail,
        active_qr=active_qr,
        integrity_report=integrity_report,
        status_meta=INTEGRITY_STATUS_META,
        dashboard_home_url=_dashboard_home_url(),
    )


@manufacturer_bp.route("/products/<product_code>/qr/preview/<fmt>", methods=["GET"])
@role_required("manufacturer", "administrator")
def qr_preview(product_code: str, fmt: str):
    """Serve private inline PNG/SVG preview strictly to product owner or administrator."""
    qr_id_raw = (request.args.get("qr_id") or "").strip()
    qr_id = int(qr_id_raw) if qr_id_raw.isdigit() else None
    try:
        path_obj, _qr_row, mimetype = get_qr_file_for_viewer(
            product_code=product_code,
            viewer_user_id=int(g.current_user["user_id"]),
            viewer_role=g.current_user["role"],
            fmt=fmt,
            qr_id=qr_id,
        )
    except QrServiceError as err:
        abort(err.status_code)

    resp = make_response(send_file(path_obj, mimetype=mimetype, max_age=0))
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Cache-Control"] = "private, no-store"
    return resp


@manufacturer_bp.route("/products/<product_code>/qr/download/<fmt>", methods=["GET"])
@role_required("manufacturer", "administrator")
def qr_download(product_code: str, fmt: str):
    """Download validated QR PNG or SVG as an explicit attachment."""
    qr_id_raw = (request.args.get("qr_id") or "").strip()
    qr_id = int(qr_id_raw) if qr_id_raw.isdigit() else None
    try:
        path_obj, qr_row, mimetype = get_qr_file_for_viewer(
            product_code=product_code,
            viewer_user_id=int(g.current_user["user_id"]),
            viewer_role=g.current_user["role"],
            fmt=fmt,
            qr_id=qr_id,
        )
    except QrServiceError as err:
        abort(err.status_code)

    clean_fmt = fmt.strip().lower()
    filename = f"{product_code}-{qr_row['qr_token']}.{clean_fmt}"
    resp = make_response(
        send_file(
            path_obj,
            mimetype=mimetype,
            as_attachment=True,
            download_name=filename,
            max_age=0,
        )
    )
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Cache-Control"] = "private, no-store"
    return resp


@manufacturer_bp.route("/products/<product_code>/photo", methods=["GET"])
@role_required("manufacturer", "administrator")
def product_photo(product_code: str):
    """Serve private EXIF-stripped product photograph strictly to owner manufacturer or read-only admin."""
    detail, status_code = get_product_detail_for_viewer(
        product_code,
        g.current_user["user_id"],
        g.current_user["role"],
    )
    if status_code in (403, 404) or detail is None:
        abort(status_code)

    photo_rel = detail["product"].get("photo_path")
    target = resolve_safe_photo_path(photo_rel)
    if target is None or not target.exists():
        abort(404)

    resp = make_response(send_file(target, conditional=True, max_age=0))
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Cache-Control"] = "private, no-store"
    return resp
