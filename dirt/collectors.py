"""One collector per data source.

Each collector takes a `fetch(dataset, params)` function (the real one hits
data.texas.gov; tests pass a fake that returns saved real records) and returns
a dict of cleaned pandas DataFrames plus the raw rows to keep for auditing.
"""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone

import pandas as pd

from . import names, settings
from .socrata import quote_list

COUNTY_NAMES = list(settings.COUNTIES)
COUNTY_LIST = quote_list(COUNTY_NAMES)


def _date(value):
    if value in (None, ""):
        return None
    try:
        return pd.to_datetime(value).strftime("%Y-%m-%d")
    except (ValueError, TypeError):
        return None


def _num(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _record_url(dataset: str, **filters) -> str:
    query = "&".join(f"{k}={v}" for k, v in filters.items())
    return f"{settings.SOCRATA_DOMAIN}/resource/{dataset}.json?{query}"


# ---------------------------------------------------------------------------
# TxDOT bid tabulations  (bids per company per project + bid items)
# ---------------------------------------------------------------------------
BID_COLS = [
    "controlling_project_id_ccsj", "project_name", "short_description", "county",
    "project_actual_let_date", "project_classification", "project_type",
    "vendor_name", "bid_rank_sequence_number", "bid_total_amount",
    "maximum_number_of_working",
]


def collect_txdot_bids(fetch) -> dict:
    ds = settings.SOURCES["txdot_bids"]["dataset"]
    cols = ",".join(BID_COLS)
    raw_bids = fetch(ds, {
        "$select": cols,
        "$group": cols,
        "$where": f"county in {COUNTY_LIST}",
        "$order": "controlling_project_id_ccsj,vendor_name,bid_rank_sequence_number",
    })
    # Bid items: taken from the Engineer's Estimate rows, which list every item once.
    raw_items = fetch(ds, {
        "$select": "controlling_project_id_ccsj,specification_description",
        "$group": "controlling_project_id_ccsj,specification_description",
        "$where": f"bid_rank_sequence_number='EE' AND county in {COUNTY_LIST}",
        "$order": "controlling_project_id_ccsj,specification_description",
    })

    bids, projects = [], {}
    for r in raw_bids:
        ccsj = r.get("controlling_project_id_ccsj")
        county = r.get("county")
        if not ccsj or county not in settings.COUNTIES:
            continue
        projects.setdefault(ccsj, {
            "ccsj": ccsj,
            "project_name": r.get("project_name"),
            "description": r.get("short_description"),
            "classification": r.get("project_classification"),
            "project_type": r.get("project_type"),
            "county": county,
            "let_date": _date(r.get("project_actual_let_date")),
            "working_days": _num(r.get("maximum_number_of_working")),
            "engineer_estimate": None,
        })
        vendor = r.get("vendor_name")
        rank = str(r.get("bid_rank_sequence_number") or "")
        if rank == "EE" or names.is_engineer_estimate(vendor):
            projects[ccsj]["engineer_estimate"] = _num(r.get("bid_total_amount"))
            continue
        if not vendor:
            continue
        rank_num = int(rank) if rank.isdigit() else None
        bids.append({
            "ccsj": ccsj,
            "county": county,
            "vendor_name": names.display(vendor),
            "company_key": names.normalize(vendor),
            "rank": rank_num,
            # rank 1 = low bidder; 0 or 901 = bid rejected/tossed per TxDOT
            "won": rank_num == 1,
            "bid_amount": _num(r.get("bid_total_amount")),
            "let_date": _date(r.get("project_actual_let_date")),
            "source_url": _record_url(ds, controlling_project_id_ccsj=ccsj),
        })

    items = [
        {"ccsj": r["controlling_project_id_ccsj"], "item": r["specification_description"].strip()}
        for r in raw_items
        if r.get("controlling_project_id_ccsj") and r.get("specification_description")
    ]
    return {
        "tables": {
            "txdot_bids": pd.DataFrame(bids),
            "txdot_let_projects": pd.DataFrame(list(projects.values())),
            "txdot_bid_items": pd.DataFrame(items).drop_duplicates() if items else pd.DataFrame(columns=["ccsj", "item"]),
        },
        "raw": {"bids": raw_bids, "items": raw_items},
    }


# ---------------------------------------------------------------------------
# TxDOT project information  (upcoming projects)
# ---------------------------------------------------------------------------
PROJECT_COLS = [
    "project_id", "controlling_project_id_ccsj", "project_name", "project_description",
    "type_of_work", "county", "city", "highway", "project_status", "project_stage",
    "letting_status_description", "project_estimated_let_date", "project_actual_let_date",
    "project_estimate_low_bid", "maximum_number_of_working", "latitude_line_begin",
    "longitude_line_begin", "let_type_description", "local_agency_name",
]


def collect_txdot_projects(fetch) -> dict:
    ds = settings.SOURCES["txdot_projects"]["dataset"]
    raw = fetch(ds, {
        "$select": ",".join(PROJECT_COLS),
        "$where": f"county in {COUNTY_LIST}",
        "$order": "project_id",
    })
    rows = []
    for r in raw:
        if r.get("county") not in settings.COUNTIES or not r.get("project_id"):
            continue
        lat, lon = _num(r.get("latitude_line_begin")), _num(r.get("longitude_line_begin"))
        if lat is not None and lon is not None and (lat == 0 or lon == 0):
            lat = lon = None  # 0 means "unknown", never plot it
        rows.append({
            "project_id": r["project_id"],
            "ccsj": r.get("controlling_project_id_ccsj"),
            "project_name": r.get("project_name"),
            "description": r.get("project_description"),
            "type_of_work": r.get("type_of_work"),
            "county": r["county"],
            "city": r.get("city"),
            "highway": r.get("highway"),
            "status": r.get("project_status"),
            "stage": r.get("project_stage"),
            "letting_status": r.get("letting_status_description"),
            "estimated_let_date": _date(r.get("project_estimated_let_date")),
            "actual_let_date": _date(r.get("project_actual_let_date")),
            "estimated_cost": _num(r.get("project_estimate_low_bid")),
            "working_days": _num(r.get("maximum_number_of_working")),
            "latitude": lat,
            "longitude": lon,
            "let_type": r.get("let_type_description"),
            "local_agency": r.get("local_agency_name"),
            "source_url": _record_url(ds, project_id=r["project_id"]),
        })
    return {"tables": {"txdot_projects": pd.DataFrame(rows)}, "raw": {"projects": raw}}


# ---------------------------------------------------------------------------
# TxDOT plan holders  (companies preparing bids right now)
# ---------------------------------------------------------------------------
def collect_txdot_planholders(fetch) -> dict:
    ds = settings.SOURCES["txdot_planholders"]["dataset"]
    raw = fetch(ds, {
        "$where": f"county in {COUNTY_LIST}",
        "$order": "controlling_project_id_ccsj,vendor_name",
    })
    rows = []
    for r in raw:
        vendor = r.get("vendor_name")
        if not vendor or r.get("county") not in settings.COUNTIES:
            continue
        rows.append({
            "ccsj": r.get("controlling_project_id_ccsj"),
            "county": r["county"],
            "vendor_name": names.display(vendor),
            "company_key": names.normalize(vendor),
            "bids_due": _date(r.get("bid_received_until_date_and_time")),
            "project_type": r.get("project_type"),
            "let_type": r.get("let_type"),
            "source_url": _record_url(ds, controlling_project_id_ccsj=r.get("controlling_project_id_ccsj")),
        })
    df = pd.DataFrame(rows)
    if not df.empty:
        df = df.drop_duplicates(subset=["ccsj", "company_key"])
    return {"tables": {"txdot_planholders": df}, "raw": {"planholders": raw}}


# ---------------------------------------------------------------------------
# Comptroller sales tax permit holders  (businesses by trade and county)
# ---------------------------------------------------------------------------
COMPTROLLER_COLS = [
    "taxpayer_number", "outlet_number", "taxpayer_name", "outlet_name", "outlet_address",
    "outlet_city", "outlet_zip_code", "outlet_county_code", "outlet_naics_code",
    "outlet_permit_issue_date", "outlet_first_sales_date", "taxpayer_organization_type",
]


def collect_comptroller(fetch) -> dict:
    ds = settings.SOURCES["comptroller"]["dataset"]
    naics = ",".join(str(c) for c in settings.NAICS)
    codes = quote_list(settings.COUNTIES.values())
    raw = fetch(ds, {
        "$select": ",".join(COMPTROLLER_COLS),
        "$where": f"outlet_naics_code in({naics}) AND outlet_county_code in {codes}",
        "$order": "taxpayer_number,outlet_number",
    })
    rows, safe_raw = [], []
    for r in raw:
        clean = privacy_filter_comptroller(r)
        if clean is None:
            continue
        safe_raw.append(clean["_raw"])
        rows.append({k: v for k, v in clean.items() if k != "_raw"})
    return {"tables": {"businesses": pd.DataFrame(rows)}, "raw": {"comptroller": safe_raw}}


def privacy_filter_comptroller(r: dict) -> dict | None:
    """Turn one Comptroller row into a business record, protecting individuals.

    Registered entities (LLCs, corporations, LPs) keep their public details.
    For anything else (e.g. an individual sole owner):
      * the owner's personal name, taxpayer number and street address are dropped
        (a Texas taxpayer number for an individual can be derived from an SSN);
      * the record is kept ONLY if it has a business name different from the owner's name.
    Returns None if the record should not be stored at all.
    """
    county = settings.COMPTROLLER_CODE_TO_COUNTY.get(str(r.get("outlet_county_code") or "").zfill(3))
    if not county:
        return None
    org = (r.get("taxpayer_organization_type") or "").upper()
    outlet_name = names.display(r.get("outlet_name"))
    taxpayer_name = names.display(r.get("taxpayer_name"))
    is_entity = org in settings.BUSINESS_ORG_TYPES

    if is_entity:
        display_name = outlet_name or taxpayer_name
        legal_name = taxpayer_name
        address = names.display(r.get("outlet_address"))
        business_id = f"CPA-{r.get('taxpayer_number')}-{r.get('outlet_number')}"
        source_url = _record_url(settings.SOURCES["comptroller"]["dataset"],
                                 taxpayer_number=r.get("taxpayer_number"),
                                 outlet_number=r.get("outlet_number"))
    else:
        if not outlet_name or names.normalize(outlet_name) == names.normalize(taxpayer_name):
            return None  # no separate business name -> it is just a person's name
        display_name = outlet_name
        legal_name = None
        address = None
        fingerprint = f"{outlet_name}|{r.get('outlet_zip_code')}|{r.get('outlet_permit_issue_date')}|{r.get('outlet_naics_code')}"
        business_id = "CPA-P-" + hashlib.sha1(fingerprint.encode()).hexdigest()[:12]
        source_url = settings.SOURCES["comptroller"]["page"]

    if not display_name:
        return None
    try:
        naics = int(float(r.get("outlet_naics_code")))
    except (TypeError, ValueError):
        naics = None

    record = {
        "business_id": business_id,
        "name": display_name,
        "legal_name": legal_name,
        "company_key": names.normalize(display_name),
        "legal_key": names.normalize(legal_name) if legal_name else None,
        "address": address,
        "city": names.display(r.get("outlet_city")).title(),
        "zip": r.get("outlet_zip_code"),
        "county": county,
        "naics": naics,
        "trade": settings.NAICS.get(naics, ("Other", 0))[0],
        "permit_date": _date(r.get("outlet_permit_issue_date")),
        "first_sales_date": _date(r.get("outlet_first_sales_date")),
        "is_entity": is_entity,
        "source_url": source_url,
    }
    raw_copy = dict(r)
    if not is_entity:
        for key in ("taxpayer_name", "taxpayer_number", "outlet_address"):
            raw_copy.pop(key, None)
    record["_raw"] = raw_copy
    return record


# ---------------------------------------------------------------------------
# TCEQ concrete plants
# ---------------------------------------------------------------------------
def collect_tceq_concrete(fetch) -> dict:
    ds = settings.SOURCES["tceq_concrete"]["dataset"]
    upper = quote_list(c.upper() for c in settings.COUNTIES)
    raw = fetch(ds, {
        "$select": "permit_no,principal_name,site_name,county_name,physaddr_city_name,"
                   "physaddr_lat_coord,physaddr_long_coord,permit_start_dt,permit_status,cn,rn",
        "$where": f"starts_with(permit_no,'TXG11') AND county_name in {upper}",
        "$order": "permit_no",
    })
    by_upper = {c.upper(): c for c in settings.COUNTIES}
    rows = []
    for r in raw:
        county = by_upper.get((r.get("county_name") or "").upper())
        if not county or not r.get("principal_name"):
            continue
        lat, lon = _num(r.get("physaddr_lat_coord")), _num(r.get("physaddr_long_coord"))
        if not lat or not lon:
            lat = lon = None
        rows.append({
            "permit_no": r.get("permit_no"),
            "operator": names.display(r.get("principal_name")),
            "company_key": names.normalize(r.get("principal_name")),
            "site_name": names.display(r.get("site_name")),
            "county": county,
            "city": names.display(r.get("physaddr_city_name")).title(),
            "latitude": lat,
            "longitude": lon,
            "permit_start": _date(r.get("permit_start_dt")),
            "status": r.get("permit_status"),
            "source_url": _record_url(ds, permit_no=r.get("permit_no")),
        })
    return {"tables": {"concrete_plants": pd.DataFrame(rows)}, "raw": {"tceq": raw}}


COLLECTORS = {
    "txdot_bids": collect_txdot_bids,
    "txdot_projects": collect_txdot_projects,
    "txdot_planholders": collect_txdot_planholders,
    "comptroller": collect_comptroller,
    "tceq_concrete": collect_tceq_concrete,
}
