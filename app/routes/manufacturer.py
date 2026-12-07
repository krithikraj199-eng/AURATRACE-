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
    return render_template(
        "manufacturer/detail.html",
        detail=detail,
        integrity_report=integrity_report,
        status_meta=INTEGRITY_STATUS_META,
        stage_labels=STAGE_LABELS,
        mfg_section="products",
        dashboard_home_url=_dashboard_home_url(),
    )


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
