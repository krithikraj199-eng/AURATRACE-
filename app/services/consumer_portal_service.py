"""Public Consumer Verification Portal, Timeline & Privacy-Preserving Regional Origin Service (Day 20)."""

from __future__ import annotations

from collections import deque
from datetime import datetime
from decimal import Decimal
import re
import threading
import time
from typing import Any

from flask import current_app

from app.db import fetch_all, fetch_one
from app.services.integrity_service import (
    INTEGRITY_STATUS_META,
    verify_evidence_integrity,
    verify_product_integrity,
)

# Strictly documented public regional centroids (approximate ~11 km+ district/state centers).
# NEVER queried from collection_records.latitude / longitude and NEVER used for street-level zoom.
PUBLIC_REGION_CENTROIDS: tuple[tuple[str, float, float, str], ...] = (
    ("nilgiri", 11.4, 76.7, "Nilgiris District, Tamil Nadu"),
    ("wayanad", 11.7, 76.1, "Wayanad District, Kerala"),
    ("erode", 11.3, 77.7, "Erode District, Tamil Nadu"),
    ("coimbatore", 11.0, 77.0, "Coimbatore District, Tamil Nadu"),
    ("madurai", 9.9, 78.1, "Madurai District, Tamil Nadu"),
    ("idukki", 9.8, 77.1, "Idukki District, Kerala"),
    ("munnar", 10.1, 77.1, "Idukki / Munnar Belt, Kerala"),
    ("salem", 11.7, 78.1, "Salem District, Tamil Nadu"),
    ("palakkad", 10.8, 76.7, "Palakkad District, Kerala"),
    ("kanyakumari", 8.1, 77.5, "Kanyakumari District, Tamil Nadu"),
    ("theni", 10.0, 77.5, "Theni District, Tamil Nadu"),
    ("dindigul", 10.4, 77.9, "Dindigul District, Tamil Nadu"),
    ("mysuru", 12.3, 76.6, "Mysuru District, Karnataka"),
    ("mysore", 12.3, 76.6, "Mysuru District, Karnataka"),
    ("kodagu", 12.4, 75.7, "Kodagu District, Karnataka"),
    ("coorg", 12.4, 75.7, "Kodagu District, Karnataka"),
    ("mandsaur", 24.1, 75.1, "Mandsaur Region, Madhya Pradesh"),
    ("neemuch", 24.5, 74.9, "Neemuch Region, Madhya Pradesh"),
    ("varanasi", 25.3, 83.0, "Varanasi Region, Uttar Pradesh"),
    ("haridwar", 29.9, 78.2, "Haridwar Region, Uttarakhand"),
    ("rishikesh", 30.1, 78.3, "Garhwal Region, Uttarakhand"),
    ("tamil nadu", 11.1, 78.7, "Tamil Nadu Region"),
    ("kerala", 10.9, 76.3, "Kerala Region"),
    ("karnataka", 15.3, 75.7, "Karnataka Region"),
    ("madhya pradesh", 23.0, 78.7, "Madhya Pradesh Region"),
    ("uttarakhand", 30.1, 79.0, "Uttarakhand Region"),
    ("rajasthan", 27.0, 74.2, "Rajasthan Region"),
    ("himachal", 31.1, 77.2, "Himachal Pradesh Region"),
    ("assam", 26.2, 92.9, "Assam Region"),
)

# Curated editorial botanical species references (static design art, never claimed as batch uploads)
SPECIES_EDITORIAL_IMAGES: dict[str, str] = {
    "withania somnifera": "images/herb-ashwagandha.jpg",
    "ocimum tenuiflorum": "images/herb-tulsi.jpg",
    "ocimum sanctum": "images/herb-tulsi.jpg",
    "azadirachta indica": "images/herb-neem.jpg",
    "curcuma longa": "images/herb-turmeric.jpg",
    "phyllanthus emblica": "images/herb-amla.jpg",
    "emblica officinalis": "images/herb-amla.jpg",
}

_PUBLIC_CHAIN_HEADLINES: dict[str, dict[str, str]] = {
    "verified_match": {
        "headline": "Blockchain Integrity Verified",
        "badge": "success",
        "icon": "shield-check",
    },
    "pending_anchor": {
        "headline": "Pending Blockchain Recording",
        "badge": "warning",
        "icon": "clock",
    },
    "reconciliation_required": {
        "headline": "Historical Anchor Recorded — Chain Reconciliation Required",
        "badge": "warning",
        "icon": "refresh-cw",
    },
    "blockchain_unavailable": {
        "headline": "Blockchain Temporarily Unavailable",
        "badge": "secondary",
        "icon": "wifi-off",
    },
    "deployment_mismatch": {
        "headline": "Blockchain Deployment Mismatch",
        "badge": "danger",
        "icon": "alert-octagon",
    },
    "integrity_mismatch": {
        "headline": "Data Integrity Mismatch",
        "badge": "danger",
        "icon": "shield-alert",
    },
    "evidence_mismatch": {
        "headline": "Missing or Modified Supporting Evidence",
        "badge": "danger",
        "icon": "file-warning",
    },
    "evidence_missing": {
        "headline": "Missing or Modified Supporting Evidence",
        "badge": "danger",
        "icon": "file-x",
    },
    "incomplete_lineage": {
        "headline": "Incomplete Traceability",
        "badge": "warning",
        "icon": "git-branch",
    },
    "verification_error": {
        "headline": "Incomplete Traceability",
        "badge": "danger",
        "icon": "alert-triangle",
    },
}

_METHOD_LABELS = {
    "cleaning": "Cleaning",
    "drying": "Drying",
    "sorting": "Sorting",
    "grading": "Grading",
    "cutting": "Cutting",
    "grinding": "Grinding",
    "powdering": "Powdering",
    "extraction": "Extraction",
    "packaging": "Packaging",
    "other": "Botanical Processing",
}

_QA_STATUS_LABELS = {
    "passed": ("Passed", "success"),
    "failed": ("Failed", "danger"),
    "conditional": ("Conditional", "warning"),
    "pending": ("Pending", "secondary"),
}

_COORD_PATTERN = re.compile(r"-?\d{1,3}\.\d{3,}")


class PublicVerifyRateLimiter:
    """Thread-safe sliding window limiter preventing consumer token enumeration abuse."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._hits: dict[str, deque[float]] = {}

    def is_allowed(self, key: str, max_attempts: int = 120, window_seconds: int = 60) -> bool:
        now = time.monotonic()
        with self._lock:
            bucket = self._hits.setdefault(key, deque())
            cutoff = now - window_seconds
            while bucket and bucket[0] < cutoff:
                bucket.popleft()
            if len(bucket) >= max_attempts:
                return False
            bucket.append(now)
            return True

    def clear_all(self) -> None:
        with self._lock:
            self._hits.clear()


public_verify_rate_limiter = PublicVerifyRateLimiter()


def _fmt_utc_z(val: Any) -> str | None:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")
    return str(val)


def _fmt_decimal(val: Any, places: int = 3) -> str | None:
    if val is None:
        return None
    return f"{Decimal(str(val)):.{places}f}"


def sanitize_public_region(raw_region: str | None, collection_type: str | None) -> dict[str, Any]:
    """Return privacy-safe regional display label and optional approximate district centroid.

    Critically: NEVER reads latitude/longitude columns and strips any accidental coordinate-like substrings.
    For wild_harvested herbs, coarsens output to district/macro-region level without exact sub-sites.
    """
    cleaned = _COORD_PATTERN.sub("[redacted]", (raw_region or "").strip())
    is_wild = (collection_type or "").lower() == "wild_harvested"

    lower_txt = cleaned.lower()
    matched = None
    for kw, lat, lng, canonical_label in PUBLIC_REGION_CENTROIDS:
        if kw in lower_txt:
            matched = (lat, lng, canonical_label)
            break

    if is_wild:
        if matched:
            display_label = f"{matched[2]} (Protected Wild-Harvest Zone)"
        else:
            display_label = "Protected Wild-Harvest Ecological Region (Pin Withheld)"
    else:
        display_label = cleaned or "Recorded Botanical Collection Region"

    if matched is None:
        return {
            "display_region": display_label,
            "is_wild_harvested": is_wild,
            "mappable": False,
            "approx_lat": None,
            "approx_lng": None,
            "precision_note": (
                "Regional centroid unavailable for automatic map plotting; "
                "location is presented textually without fabricating coordinates."
            ),
        }

    return {
        "display_region": display_label,
        "is_wild_harvested": is_wild,
        "mappable": True,
        "approx_lat": matched[0],
        "approx_lng": matched[1],
        "approx_radius_m": 22000 if is_wild else 14000,
        "precision_note": (
            "Approximate district/macro-region centroid (~22 km ecological protection buffer; exact wild site withheld)."
            if is_wild
            else "Approximate district-level regional centroid (~14 km radius; exact farm coordinates withheld)."
        ),
    }


def map_public_blockchain_status(integrity_report: dict[str, Any]) -> dict[str, Any]:
    """Map integrity_service status truthfully to public verification terminology."""
    status = str(integrity_report.get("status") or "verification_error")
    meta = INTEGRITY_STATUS_META.get(status, INTEGRITY_STATUS_META["verification_error"])
    cfg = _PUBLIC_CHAIN_HEADLINES.get(
        status,
        {"headline": meta["label"], "badge": meta["badge"], "icon": "alert-triangle"},
    )
    prod_ev = integrity_report.get("product_event") or {}
    return {
        "status": status,
        "headline": cfg["headline"],
        "badge": cfg["badge"],
        "icon": cfg["icon"],
        "explanation": integrity_report.get("explanation") or meta["summary"],
        "tx_hash": prod_ev.get("tx_hash"),
        "block_number": prod_ev.get("block_number"),
        "tx_status": prod_ev.get("tx_status"),
        "verified_at_utc": integrity_report.get("verified_at"),
        "is_strictly_verified": status == "verified_match",
        "scope_disclaimer": (
            "Blockchain verification confirms integrity of recorded digital history and supporting digests "
            "against available on-chain hashes. It does not independently verify botanical authenticity, "
            "physical possession, GPS accuracy, or consumer health safety."
        ),
    }


def _stage_status_tuple(stage_dict: dict[str, Any] | None) -> tuple[str, str, str, str]:
    """Convert an integrity_service stage dict into (presence_state, status_code, label, badge)."""
    if not stage_dict:
        return ("absent", "absent", "Not Recorded", "secondary")
    st = str(stage_dict.get("status") or "verification_error")
    if st == "verified_match":
        return ("verified", st, "Blockchain Verified", "success")
    if st == "pending_anchor":
        return ("pending", st, "Pending Anchoring", "warning")
    if st == "reconciliation_required":
        return ("issue", st, "Reconciliation Required", "warning")
    if st == "blockchain_unavailable":
        return ("issue", st, "Chain Unavailable", "secondary")
    meta = INTEGRITY_STATUS_META.get(st, INTEGRITY_STATUS_META["verification_error"])
    return ("issue", st, meta["label"], meta["badge"])


def _build_ingredient_portal_entry(
    *,
    ing_row: dict[str, Any],
    ing_verification: dict[str, Any],
    product_public: dict[str, Any],
    product_ev_ver: dict[str, Any],
    qr_public: dict[str, Any],
    overall_chain: dict[str, Any],
    idx: int,
) -> dict[str, Any]:
    """Build strictly allowlisted public lineage, QA summary, regional centroid, and 10-stage timeline for 1 batch."""
    batch_id = int(ing_row["batch_id"])
    batch_code = str(ing_row["batch_code"])
    b_ver = ing_verification.get("batch_verification") or {}
    b_stages = list(b_ver.get("stages") or [])

    # Fetch strictly allowlisted public columns ONLY (NEVER latitude, longitude, email, phone, remarks, paths)
    col_row = fetch_one(
        """
        SELECT cr.collection_type, cr.collection_date, cr.location_capture_method, cr.collection_region,
               u.organization_name AS collector_org
        FROM collection_records cr
        JOIN users u ON u.user_id = cr.collector_id
        WHERE cr.batch_id = %s
        ORDER BY cr.collection_id ASC LIMIT 1
        """,
        (batch_id,),
    )
    transfer_rows = fetch_all(
        """
        SELECT ct.transfer_id, ct.transfer_stage, ct.handover_region, ct.dispatch_time, ct.received_time,
               ct.transfer_status, u_to.organization_name AS to_org, u_to.role AS to_role
        FROM custody_transfers ct
        JOIN users u_to ON u_to.user_id = ct.to_user_id
        WHERE ct.batch_id = %s AND ct.transfer_status = 'received'
        ORDER BY ct.transfer_id ASC
        """,
        (batch_id,),
    )
    proc_row = fetch_one(
        """
        SELECT pr.processing_id, pr.process_type, pr.input_quantity, pr.output_quantity, pr.yield_pct,
               pr.unit, pr.facility_location, pr.processed_at,
               u.organization_name AS processor_org
        FROM processing_records pr
        JOIN users u ON u.user_id = pr.processor_id
        WHERE pr.batch_id = %s
        ORDER BY pr.processing_id ASC LIMIT 1
        """,
        (batch_id,),
    )
    qa_row = fetch_one(
        """
        SELECT qr.report_id, qr.report_code, qr.laboratory_name, qr.specification_reference,
               qr.acceptance_criteria, qr.moisture_pct, qr.ash_content_pct, qr.heavy_metals_ppm,
               qr.foreign_matter_pct, qr.pesticide_residue_pass, qr.microbial_pass,
               qr.visual_adulteration_pass, qr.overall_status, qr.tested_at,
               qr.certificate_path, qr.certificate_sha256, qr.hash_schema_version
        FROM quality_reports qr
        WHERE qr.batch_id = %s
        ORDER BY qr.report_id DESC LIMIT 1
        """,
        (batch_id,),
    )

    col_type = col_row["collection_type"] if col_row else "cultivated"
    region_info = sanitize_public_region(
        col_row["collection_region"] if col_row else None,
        col_type,
    )

    # Reuse verified QA evidence from batch verification when present to avoid re-reading PDF bytes from disk
    qa_evidence_summary = "Not Provided"
    qa_evidence_badge = "secondary"
    if qa_row:
        qa_stage_ev = next(
            (st.get("evidence") for st in b_stages if st.get("entity_type") == "quality_report" and st.get("evidence")),
            None,
        )
        ev_chk = qa_stage_ev or verify_evidence_integrity(
            rel_path=qa_row.get("certificate_path"),
            expected_sha256=qa_row.get("certificate_sha256"),
            required=(str(qa_row.get("hash_schema_version") or "1.0") != "1.0"),
        )
        if ev_chk["status"] == "verified":
            qa_evidence_summary = "Supporting Certificate Digest Passed"
            qa_evidence_badge = "success"
        elif ev_chk["status"] == "optional_absent":
            qa_evidence_summary = "No Certificate Attached (Legacy v1.0 Record)"
            qa_evidence_badge = "secondary"
        elif ev_chk["status"] == "evidence_mismatch":
            qa_evidence_summary = "Certificate Integrity Mismatch Detected"
            qa_evidence_badge = "danger"
        else:
            qa_evidence_summary = "Expected Supporting Evidence Missing"
            qa_evidence_badge = "danger"

    qa_status_raw = str(qa_row["overall_status"]).lower() if qa_row else "pending"
    qa_label, qa_badge = _QA_STATUS_LABELS.get(qa_status_raw, ("Unverified", "secondary"))

    quality_summary = {
        "present": qa_row is not None,
        "report_code": qa_row["report_code"] if qa_row else None,
        "tested_at_utc": _fmt_utc_z(qa_row["tested_at"]) if qa_row else None,
        "laboratory_org": (qa_row.get("laboratory_name") or "Recorded Testing Laboratory") if qa_row else None,
        "specification_reference": qa_row.get("specification_reference") if qa_row else None,
        "acceptance_criteria": qa_row.get("acceptance_criteria") if qa_row else None,
        "verdict_raw": qa_status_raw,
        "verdict_label": qa_label,
        "verdict_badge": qa_badge,
        "evidence_status_label": qa_evidence_summary,
        "evidence_badge": qa_evidence_badge,
        "metrics": (
            [
                {"name": "Moisture Content", "value": f"{_fmt_decimal(qa_row['moisture_pct'], 2)} %"}
                if qa_row.get("moisture_pct") is not None
                else None,
                {"name": "Total Ash", "value": f"{_fmt_decimal(qa_row['ash_content_pct'], 2)} %"}
                if qa_row.get("ash_content_pct") is not None
                else None,
                {"name": "Heavy Metals", "value": f"{_fmt_decimal(qa_row['heavy_metals_ppm'], 3)} ppm"}
                if qa_row.get("heavy_metals_ppm") is not None
                else None,
                {"name": "Foreign Matter", "value": f"{_fmt_decimal(qa_row['foreign_matter_pct'], 2)} %"}
                if qa_row.get("foreign_matter_pct") is not None
                else None,
                {"name": "Pesticide Screen", "value": "Pass" if qa_row.get("pesticide_residue_pass") else "Fail"},
                {"name": "Microbial Screen", "value": "Pass" if qa_row.get("microbial_pass") else "Fail"},
                {"name": "Botanical Identity", "value": "Pass" if qa_row.get("visual_adulteration_pass") else "Fail"},
            ]
            if qa_row
            else []
        ),
        "disclaimer": (
            "A recorded laboratory verdict reflects submitted inspection metrics under documented specifications. "
            "It does not guarantee medical effectiveness, regulatory approval, or consumer safety."
        ),
    }
    quality_summary["metrics"] = [m for m in quality_summary["metrics"] if m is not None]

    # Map custody transfers by stage cleanly
    by_transfer_stage: dict[str, dict[str, Any]] = {}
    for tr in transfer_rows:
        st_name = str(tr["transfer_stage"])
        if st_name not in by_transfer_stage:
            by_transfer_stage[st_name] = tr

    col_stage_ver = next(
        (s for s in b_stages if s.get("entity_type") == "herb_batch" or "Origin Collection" in str(s.get("stage", ""))),
        None,
    )
    proc_stage_ver = next(
        (s for s in b_stages if s.get("entity_type") == "processing_record" or "Botanical Processing" in str(s.get("stage", ""))),
        None,
    )
    qa_stage_ver = next(
        (s for s in b_stages if s.get("entity_type") == "quality_report" or "Quality Inspection" in str(s.get("stage", ""))),
        None,
    )

    def _custody_stage_ver(stage_key: str) -> dict[str, Any] | None:
        tr_row = by_transfer_stage.get(stage_key)
        if not tr_row:
            return None
        tr_id = int(tr_row["transfer_id"])
        return next(
            (s for s in b_stages if s.get("entity_type") == "custody_transfer" and int(s.get("entity_id") or 0) == tr_id),
            None,
        )

    # Build explicit 10-stage chronological supply-chain timeline (using ONLY persisted events)
    col_pres, col_st, col_lbl, col_bdg = _stage_status_tuple(col_stage_ver if col_row else None)
    tr1 = by_transfer_stage.get("collection_to_transport")
    tr1_pres, tr1_st, tr1_lbl, tr1_bdg = _stage_status_tuple(_custody_stage_ver("collection_to_transport") if tr1 else None)
    tr2 = by_transfer_stage.get("transport_to_processor")
    tr2_pres, tr2_st, tr2_lbl, tr2_bdg = _stage_status_tuple(_custody_stage_ver("transport_to_processor") if tr2 else None)
    pr_pres, pr_st, pr_lbl, pr_bdg = _stage_status_tuple(proc_stage_ver if proc_row else None)
    qa_pres, qa_st, qa_lbl, qa_bdg = _stage_status_tuple(qa_stage_ver if qa_row else None)
    tr3 = by_transfer_stage.get("processor_to_manufacturer")
    tr3_pres, tr3_st, tr3_lbl, tr3_bdg = _stage_status_tuple(_custody_stage_ver("processor_to_manufacturer") if tr3 else None)
    pd_pres, pd_st, pd_lbl, pd_bdg = _stage_status_tuple(product_ev_ver)

    bc_pres = "verified" if overall_chain["status"] == "verified_match" else ("pending" if overall_chain["status"] == "pending_anchor" else "issue")
    capture_label = (
        "Device-Captured GPS Method (Exact Coordinates Protected)"
        if col_row and col_row["location_capture_method"] == "gps"
        else "Manual Regional Origin Entry"
    )

    timeline = [
        {
            "step": 1,
            "key": "collection",
            "title": "Herb Collection",
            "role": col_row["collector_org"] or "Farmer / Wild Collector" if col_row else "Collector",
            "timestamp_utc": _fmt_utc_z(col_row["collection_date"]) if col_row else None,
            "presence_state": col_pres,
            "status_label": col_lbl,
            "status_badge": col_bdg,
            "summary": (
                f"{ing_row['herb_name']} ({ing_row['botanical_name']}) harvested as "
                f"{'Wild Harvested' if col_type == 'wild_harvested' else 'Cultivated'} batch {batch_code}."
                if col_row
                else "Herb collection record missing."
            ),
            "details": [
                f"Collection Type: {'Wild Harvested' if col_type == 'wild_harvested' else 'Cultivated'}",
                f"Batch Code: {batch_code}",
            ] if col_row else ["No persisted harvest record found."],
        },
        {
            "step": 2,
            "key": "geolocation",
            "title": "Geo-Tagged Origin Recording",
            "role": "Regional Privacy Guard",
            "timestamp_utc": _fmt_utc_z(col_row["collection_date"]) if col_row else None,
            "presence_state": "recorded" if col_row else "absent",
            "status_label": "Region Recorded (Off-Chain Informational)" if col_row else "Not Recorded",
            "status_badge": "secondary",
            "summary": f"Origin recorded within {region_info['display_region']}.",
            "details": [
                f"Capture Method: {capture_label}",
                region_info["precision_note"],
                "Informational regional metadata is not separately anchored as an individual blockchain event.",
            ] if col_row else ["Origin metadata unavailable."],
        },
        {
            "step": 3,
            "key": "custody_f2t",
            "title": "Farmer-to-Transporter Custody",
            "role": (tr1["to_org"] or "Licensed Transporter") if tr1 else "Transporter",
            "timestamp_utc": _fmt_utc_z(tr1["received_time"]) if tr1 else None,
            "presence_state": tr1_pres,
            "status_label": tr1_lbl,
            "status_badge": tr1_bdg,
            "summary": (
                f"Accepted handover to {tr1['to_org'] or 'Transporter'} at {sanitize_public_region(tr1.get('handover_region'), 'cultivated')['display_region']}."
                if tr1
                else "Farmer-to-Transporter transfer not recorded."
            ),
            "details": [
                f"Receiving Custodian Role: Transporter",
                f"Custody Accepted (UTC): {_fmt_utc_z(tr1['received_time'])}",
            ] if tr1 else ["Stage is absent in persisted custody history."],
        },
        {
            "step": 4,
            "key": "custody_t2p",
            "title": "Transporter-to-Processor Custody",
            "role": (tr2["to_org"] or "Botanical Processor") if tr2 else "Processor",
            "timestamp_utc": _fmt_utc_z(tr2["received_time"]) if tr2 else None,
            "presence_state": tr2_pres,
            "status_label": tr2_lbl,
            "status_badge": tr2_bdg,
            "summary": (
                f"Accepted handover to {tr2['to_org'] or 'Processor Unit'} at {sanitize_public_region(tr2.get('handover_region'), 'cultivated')['display_region']}."
                if tr2
                else "Transporter-to-Processor transfer not recorded."
            ),
            "details": [
                f"Receiving Custodian Role: Processor",
                f"Custody Accepted (UTC): {_fmt_utc_z(tr2['received_time'])}",
            ] if tr2 else ["Stage is absent in persisted custody history."],
        },
        {
            "step": 5,
            "key": "processing",
            "title": "Botanical Processing",
            "role": (proc_row["processor_org"] or "Botanical Processor") if proc_row else "Processor",
            "timestamp_utc": _fmt_utc_z(proc_row["processed_at"]) if proc_row else None,
            "presence_state": pr_pres,
            "status_label": pr_lbl,
            "status_badge": pr_bdg,
            "summary": (
                f"{_METHOD_LABELS.get(str(proc_row['process_type']), 'Processing')} completed "
                f"({ _fmt_decimal(proc_row['yield_pct'], 2) or '—' }% recorded yield)."
                if proc_row
                else "Botanical processing step not recorded."
            ),
            "details": [
                f"Method: {_METHOD_LABELS.get(str(proc_row['process_type']), str(proc_row['process_type']).title())}",
                f"Processing Unit: {proc_row.get('facility_location') or 'Recorded Processing Facility'}",
                f"Yield: {_fmt_decimal(proc_row['yield_pct'], 2) or '—'} %",
            ] if proc_row else ["No processing record found for batch."],
        },
        {
            "step": 6,
            "key": "quality",
            "title": "Laboratory Quality Inspection",
            "role": (qa_row.get("laboratory_name") or "Quality Inspection Lab") if qa_row else "Quality Inspector",
            "timestamp_utc": _fmt_utc_z(qa_row["tested_at"]) if qa_row else None,
            "presence_state": qa_pres,
            "status_label": qa_lbl,
            "status_badge": qa_bdg,
            "summary": (
                f"Verdict recorded as {qa_label} ({qa_row['report_code']}) under {qa_row.get('specification_reference') or 'documented specs'}."
                if qa_row
                else "Quality inspection report not recorded."
            ),
            "details": [
                f"Quality Report Ref: {qa_row['report_code']}",
                f"Supporting Evidence: {qa_evidence_summary}",
            ] if qa_row else ["No laboratory QA report found."],
        },
        {
            "step": 7,
            "key": "custody_p2m",
            "title": "Manufacturer Custody",
            "role": (tr3["to_org"] or product_public["manufacturer_org"]) if tr3 else "Manufacturer",
            "timestamp_utc": _fmt_utc_z(tr3["received_time"]) if tr3 else None,
            "presence_state": tr3_pres,
            "status_label": tr3_lbl,
            "status_badge": tr3_bdg,
            "summary": (
                f"QA-cleared batch transferred to {tr3['to_org'] or product_public['manufacturer_org']}."
                if tr3
                else "Processor-to-Manufacturer transfer not recorded."
            ),
            "details": [
                f"Receiving Manufacturer: {tr3['to_org'] or product_public['manufacturer_org']}",
                f"Custody Accepted (UTC): {_fmt_utc_z(tr3['received_time'])}",
            ] if tr3 else ["Manufacturer receipt handover not present."],
        },
        {
            "step": 8,
            "key": "manufacturing",
            "title": "Ayurvedic Formulation",
            "role": product_public["manufacturer_org"],
            "timestamp_utc": product_public["manufactured_at_utc"],
            "presence_state": pd_pres,
            "status_label": pd_lbl,
            "status_badge": pd_bdg,
            "summary": (
                f"Allocated {_fmt_decimal(ing_row['quantity_used'], 3)} {ing_row['unit']} into "
                f"{product_public['product_name']} ({product_public['product_code']})."
            ),
            "details": [
                f"Formulation Type: {product_public['formulation_type']}",
                f"Allocated Input: {_fmt_decimal(ing_row['quantity_used'], 3)} {ing_row['unit']}",
            ],
        },
        {
            "step": 9,
            "key": "blockchain",
            "title": "Blockchain Recording",
            "role": "AuraTraceRegistry Smart Contract",
            "timestamp_utc": overall_chain.get("verified_at_utc"),
            "presence_state": bc_pres,
            "status_label": overall_chain["headline"],
            "status_badge": overall_chain["badge"],
            "summary": overall_chain["explanation"],
            "details": (
                [f"Transaction Hash: {overall_chain['tx_hash']}"] if overall_chain.get("tx_hash") else ["On-chain anchor pending or unavailable."]
            ),
        },
        {
            "step": 10,
            "key": "qr",
            "title": "QR Label Generation",
            "role": product_public["manufacturer_org"],
            "timestamp_utc": qr_public["created_at_utc"],
            "presence_state": "recorded",
            "status_label": "Active QR Token (Off-Chain Label)",
            "status_badge": "secondary",
            "summary": f"Packaging verification token {qr_public['token']} issued for read-only consumer provenance.",
            "details": [
                f"Token Issued (UTC): {qr_public['created_at_utc']}",
                "Off-chain QR token mapping links packaging to persisted records; valid tokens cannot independently prove physical label authenticity.",
            ],
        },
    ]

    botanical_lower = str(ing_row["botanical_name"]).strip().lower()
    editorial_img = SPECIES_EDITORIAL_IMAGES.get(botanical_lower)

    return {
        "index": idx,
        "batch_code": batch_code,
        "herb_name": str(ing_row["herb_name"]),
        "botanical_name": str(ing_row["botanical_name"]),
        "editorial_image_static": editorial_img,
        "quantity_used": _fmt_decimal(ing_row["quantity_used"], 3),
        "unit": str(ing_row["unit"]),
        "percentage_share": _fmt_decimal(ing_row.get("percentage_share"), 2),
        "collection_type": "Wild Harvested" if col_type == "wild_harvested" else "Cultivated",
        "collection_date_utc": _fmt_utc_z(col_row["collection_date"]) if col_row else None,
        "origin": region_info,
        "processing": {
            "present": proc_row is not None,
            "method_label": _METHOD_LABELS.get(str(proc_row["process_type"]), "Processing") if proc_row else None,
            "processed_at_utc": _fmt_utc_z(proc_row["processed_at"]) if proc_row else None,
            "yield_pct": _fmt_decimal(proc_row["yield_pct"], 2) if proc_row else None,
            "output_quantity": _fmt_decimal(proc_row["output_quantity"], 3) if proc_row else None,
            "unit": str(proc_row["unit"]) if proc_row else None,
        },
        "quality": quality_summary,
        "integrity_status": str(b_ver.get("status") or "incomplete_lineage"),
        "integrity_label": str((b_ver.get("status_meta") or {}).get("label") or "Incomplete Lineage"),
        "integrity_badge": str((b_ver.get("status_meta") or {}).get("badge") or "warning"),
        "stage_count_verified": int(b_ver.get("verified_stage_count") or 0),
        "timeline": timeline,
    }


def build_public_consumer_portal_payload(qr_outcome: dict[str, Any]) -> dict[str, Any]:
    """Enrich an active Day 19 QR resolution with strictly allowlisted multi-ingredient timeline & regional map."""
    if qr_outcome.get("state") != "active":
        return qr_outcome

    product_public = dict(qr_outcome["product"])
    product_code = str(product_public["product_code"])
    qr_public = {
        **dict(qr_outcome["qr"]),
        "token": str(qr_outcome["token"]),
        "authenticity_disclaimer": (
            "A valid QR verification token links this page to recorded software entries for the batch, "
            "but cannot independently prove that a printed physical package or label has not been duplicated."
        ),
    }

    prefetched_integrity = qr_outcome.pop("_integrity_report", None)
    integrity_report = prefetched_integrity if prefetched_integrity is not None else verify_product_integrity(product_code)
    overall_chain = map_public_blockchain_status(integrity_report)

    is_recalled = (product_public.get("product_status") or "").lower() == "recalled"
    product_ev_ver = integrity_report.get("product_event") or {}
    prod_meta_row = fetch_one(
        """
        SELECT p.product_description, u.email AS manufacturer_email
        FROM products p
        JOIN users u ON u.user_id = p.manufacturer_id
        WHERE p.product_code = %s
        LIMIT 1
        """,
        (product_code,),
    ) or {}
    synthetic_text = " ".join([
        str(product_public.get("product_name") or ""),
        str(product_public.get("manufacturer_org") or ""),
        str(prod_meta_row.get("product_description") or ""),
        str(prod_meta_row.get("manufacturer_email") or ""),
    ]).lower()
    is_synthetic_demo = any(k in synthetic_text for k in ("synthetic", "@auratrace.demo", "demonstration"))

    ingredient_rows = fetch_all(
        """
        SELECT pi.batch_id, pi.quantity_used, pi.unit, pi.percentage_share,
               hb.batch_code, h.herb_name, h.botanical_name
        FROM product_ingredients pi
        JOIN herb_batches hb ON hb.batch_id = pi.batch_id
        JOIN herbs h ON h.herb_id = hb.herb_id
        WHERE pi.product_id = (SELECT product_id FROM products WHERE product_code = %s)
        ORDER BY pi.batch_id ASC
        """,
        (product_code,),
    )
    ver_by_code = {str(iv["batch_code"]): iv for iv in (integrity_report.get("ingredients") or [])}

    ingredient_journeys: list[dict[str, Any]] = []
    for idx, row in enumerate(ingredient_rows):
        bcode = str(row["batch_code"])
        iv = ver_by_code.get(bcode) or {}
        ingredient_journeys.append(
            _build_ingredient_portal_entry(
                ing_row=row,
                ing_verification=iv,
                product_public=product_public,
                product_ev_ver=product_ev_ver,
                qr_public=qr_public,
                overall_chain=overall_chain,
                idx=idx,
            )
        )

    map_regions = [
        {
            "batch_code": j["batch_code"],
            "herb_name": j["herb_name"],
            "botanical_name": j["botanical_name"],
            "collection_type": j["collection_type"],
            **j["origin"],
        }
        for j in ingredient_journeys
    ]

    primary_img = "images/hero-capsule.jpg"
    if ingredient_journeys and ingredient_journeys[0].get("editorial_image_static"):
        primary_img = ingredient_journeys[0]["editorial_image_static"]

    return {
        **qr_outcome,
        "state": "recalled" if is_recalled else "active",
        "is_recalled": is_recalled,
        "is_synthetic_demo": is_synthetic_demo,
        "product": product_public,
        "qr": qr_public,
        "blockchain": overall_chain,
        "editorial_visual_static": primary_img,
        "ingredient_journeys": ingredient_journeys,
        "map_regions": map_regions,
        "has_mappable_regions": any(r["mappable"] for r in map_regions),
        "lineage_issues": list(integrity_report.get("lineage_issues") or []),
    }
