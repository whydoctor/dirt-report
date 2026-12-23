"""One collector per data source.

Each collector takes a `fetch(dataset, params)` function (the real one hits
data.texas.gov; tests pass a fake that returns saved real records) and returns
a dict of cleaned pandas DataFrames plus the raw rows to keep for auditing.
"""
from __future__ import annotations

import hashlib
import io
import re
import time
from html.parser import HTMLParser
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

    # A company can submit more than one bid on a project (e.g. an alternate bid).
    # Keep its best (lowest) rank.
    bids_df = pd.DataFrame(bids)
    if not bids_df.empty:
        bids_df = (bids_df.sort_values("rank", na_position="last")
                   .drop_duplicates(subset=["ccsj", "company_key"], keep="first"))

    items = [
        {"ccsj": r["controlling_project_id_ccsj"], "item": r["specification_description"].strip()}
        for r in raw_items
        if r.get("controlling_project_id_ccsj") and r.get("specification_description")
    ]
    return {
        "tables": {
            "txdot_bids": bids_df,
            "txdot_let_projects": pd.DataFrame(list(projects.values())),
            "txdot_bid_items": pd.DataFrame(items).drop_duplicates() if items else pd.DataFrame(columns=["ccsj", "item"]),
        },
        "raw": {"bids": raw_bids, "items": raw_items},
    }


# ---------------------------------------------------------------------------
# TxDOT contract awards  (monthly Transportation Commission lists, PDF)
# ---------------------------------------------------------------------------
# The commission's own pages list every meeting. Each agenda links to the lists of highway
# and maintenance bids it voted on, so new months are found without guessing file names.
TXDOT_SITE = "https://www.txdot.gov"
MEETING_PAGES = [
    TXDOT_SITE + "/about/leadership/texas-transportation-commission/meeting-dates-agendas.html",
    TXDOT_SITE + "/about/leadership/texas-transportation-commission/archive.html",
]
MEETING_FILE = re.compile(r'href="(?:https://www\.txdot\.gov)?(/content/dam/docs/commission/(\d{4})/(\d{2})(\d{2})/([^"/]+)\.pdf)"')
AWARD_ROW = re.compile(r"(?<![\d-])(\d{4}-\d{2}-\d{3})\b(.*)\b(AWARD|REJECT|DEFER)(?:ED)?\s*$")
DECISIONS = {"AWARD": "Awarded", "REJECT": "Rejected", "DEFER": "Deferred"}
AWARDS_SINCE = "2024-11-01"  # the oldest TxDOT bids in the data


def _pdf_text(content: bytes) -> str:
    """Text with each table row kept on one line (works for sideways pages too)."""
    import pdfplumber  # only needed here, so the app itself never loads it
    with pdfplumber.open(io.BytesIO(content)) as pdf:
        return "\n".join(page.extract_text() or "" for page in pdf.pages)


def _pdf_links(content: bytes) -> list[str]:
    import pdfplumber
    with pdfplumber.open(io.BytesIO(content)) as pdf:
        return [link["uri"] for page in pdf.pages for link in page.hyperlinks if link.get("uri")]


def commission_meetings(pages: list[str]) -> dict[str, dict]:
    """Meeting date -> {agenda: link, minutes: True once the approved minutes are posted}."""
    out: dict[str, dict] = {}
    for page in pages:
        for path, y, m, d, name in MEETING_FILE.findall(page):
            row = out.setdefault(f"{y}-{m}-{d}", {"agenda": None, "minutes": False})
            if name.endswith("agenda"):
                row["agenda"] = TXDOT_SITE + path
            elif name.endswith("minutes"):
                row["minutes"] = True
    return out


def award_list_links(agenda: bytes) -> list[str]:
    """Links to the bid award lists (item 4a, 4b...) in a meeting agenda. Presentations are skipped."""
    item = re.search(r"(?<!\d)(\d{1,2})\.\s+Contracts\s+Consider\s+the\s+award", _pdf_text(agenda))
    if not item:
        return []
    wanted = re.compile(rf"/{item[1]}[a-z]\.pdf$")
    return list(dict.fromkeys(u for u in _pdf_links(agenda) if wanted.search(u)))


def is_adopted(text: str) -> bool:
    """True when the order shows its number and the date it passed (blank before the vote)."""
    return bool(re.search(r"Date\s+Passed[\s_]+\d{5,6}\s+[A-Z][a-z]+\s+\d{1,2},\s+\d{4}", text))


def parse_award_list(text: str, award_date: str, url: str) -> list[dict]:
    rows, current = [], None
    for line in text.splitlines():
        m = AWARD_ROW.search(line)
        if m:
            current = {"ccsj": m[1], "award_date": award_date, "decision": DECISIONS[m[3]],
                       "conditional": "Attachment" in line, "contractor": None, "company_key": None,
                       "low_bid": None, "source_url": url}
            rows.append(current)
            continue
        if current is None:
            continue
        if line.strip().startswith("****") or line.strip().startswith("DISTRICT"):
            current = None
            continue
        if "CONTRACTOR:" in line:
            name = re.sub(r"\s+C ?O ?N ?T ?R ?A ?C ?T ?(?:OR)? ?AMOUNT.*$", "", line.split("CONTRACTOR:", 1)[1]).strip()
            if name:
                current["contractor"], current["company_key"] = names.display(name), names.normalize(name)
        elif current["contractor"] is None:
            # the line under the project number holds the low bid (the estimate is on the line above)
            if "Attachment" in line:
                current["conditional"] = True
            amount = re.search(r"\$([\d,]+\.\d{2})", line)
            if amount and current["low_bid"] is None:
                current["low_bid"] = _num(amount[1].replace(",", ""))
    return rows


def collect_txdot_awards(get_text, get_bytes, known=frozenset(), today: str | None = None) -> dict:
    """Award, rejection or deferral of each TxDOT bid, from the monthly commission lists.

    `known` holds meeting dates already saved. Those are skipped, except the newest, which is read
    again so corrections are picked up. A list counts only once the commission has voted: the order
    carries its number and date, or the meeting's minutes are posted.
    """
    today = today or _now()[:10]
    meetings = {d: m for d, m in commission_meetings([get_text(u) for u in MEETING_PAGES]).items()
                if AWARDS_SINCE <= d <= today and m["agenda"]}
    if not meetings:
        raise ValueError("No commission meetings found (the TxDOT page may have changed)")
    newest_known = max((d for d in meetings if d in known), default=None)
    rows, problems = [], []
    for day in sorted(meetings):
        if day in known and day != newest_known:
            continue
        try:
            found = []
            for url in award_list_links(get_bytes(meetings[day]["agenda"])):
                text = _pdf_text(get_bytes(url))
                if meetings[day]["minutes"] or is_adopted(text):
                    found += parse_award_list(text, day, url)
            rows += found
        except Exception as exc:  # noqa: BLE001 - one bad file must not block the other months
            problems.append(f"{day}: {exc}")
    for p in problems:
        print(f"         award list skipped, will retry next run: {p}")
    if problems and not rows:
        raise ValueError("; ".join(problems))
    return {"tables": {"txdot_awards": pd.DataFrame(rows)}, "raw": {"awards": rows, "problems": problems}}


# ---------------------------------------------------------------------------
# TxDOT signed contracts  (confirm awards the monthly lists don't cover)
# ---------------------------------------------------------------------------
COUNTY_LIST_UPPER = quote_list([c.upper() for c in COUNTY_NAMES])


def _contracts(raw: list[dict], source: str, contractor: str, signed: str | None = None) -> pd.DataFrame:
    """One row per contract: project number, letting date and the contractor TxDOT names."""
    rows = {}
    for r in raw:
        digits = re.sub(r"\D", "", str(r.get("ccsj") or r.get("controlling_project_id_ccsj") or ""))
        name, let = r.get(contractor), _date(r.get("let_date") or r.get("project_actual_let_date"))
        if not digits or len(digits) > 9 or not name or not let:
            continue
        digits = digits.zfill(9)  # one source drops the dashes
        ccsj = f"{digits[:4]}-{digits[4:6]}-{digits[6:]}"
        key = names.normalize(name)
        rows.setdefault((ccsj, let, key), {
            "ccsj": ccsj, "let_date": let, "contractor": names.display(name), "company_key": key,
            "signed_date": _date(r.get(signed)) if signed else None,
            "source_url": settings.SOURCES[source]["page"],
        })
    return pd.DataFrame(list(rows.values()))


def collect_txdot_bonding(fetch) -> dict:
    cols = "ccsj,let_date,prime_contractor"
    raw = fetch(settings.SOURCES["txdot_bonding"]["dataset"], {
        "$select": cols, "$group": cols, "$where": f"upper(county) in {COUNTY_LIST_UPPER}", "$order": cols})
    return {"tables": {"txdot_bonding": _contracts(raw, "txdot_bonding", "prime_contractor")}, "raw": {"contracts": raw}}


def collect_txdot_recap(fetch) -> dict:
    # only company fields are requested: the dataset also names TxDOT staff, which are never downloaded
    cols = "controlling_project_id_ccsj,project_actual_let_date,contractor,execution_date"
    raw = fetch(settings.SOURCES["txdot_recap"]["dataset"], {
        "$select": cols, "$group": cols, "$where": f"upper(county) in {COUNTY_LIST_UPPER}", "$order": cols})
    return {"tables": {"txdot_recap": _contracts(raw, "txdot_recap", "contractor", "execution_date")}, "raw": {"contracts": raw}}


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


# ---------------------------------------------------------------------------
# TCEQ industrial stormwater permits  (new facilities, last 2 years)
# ---------------------------------------------------------------------------
def _two_years_ago() -> str:
    return (datetime.now(timezone.utc) - pd.Timedelta(days=730)).strftime("%Y-%m-%d")


def collect_tceq_industrial(fetch) -> dict:
    ds = settings.SOURCES["tceq_industrial"]["dataset"]
    upper = quote_list(c.upper() for c in settings.COUNTIES)
    raw = fetch(ds, {
        "$select": "permit_no,principal_name,site_name,county_name,physaddr_city_name,"
                   "physaddr_lat_coord,physaddr_long_coord,permit_start_dt,permit_status",
        "$where": f"starts_with(permit_no,'TXR05') AND county_name in {upper} "
                  f"AND permit_start_dt >= '{_two_years_ago()}'",
        "$order": "permit_no",
    })
    by_upper = {c.upper(): c for c in settings.COUNTIES}
    rows = []
    for r in raw:
        county = by_upper.get((r.get("county_name") or "").upper())
        if not county or not r.get("principal_name"):
            continue
        lat, lon = _num(r.get("physaddr_lat_coord")), _num(r.get("physaddr_long_coord"))
        rows.append({
            "permit_no": r.get("permit_no"),
            "operator": names.display(r.get("principal_name")),
            "company_key": names.normalize(r.get("principal_name")),
            "site_name": names.display(r.get("site_name")),
            "county": county,
            "city": names.display(r.get("physaddr_city_name")).title(),
            "latitude": lat or None, "longitude": lon or None,
            "permit_start": _date(r.get("permit_start_dt")),
            "status": r.get("permit_status"),
            "source_url": _record_url(ds, permit_no=r.get("permit_no")),
        })
    return {"tables": {"tceq_industrial": pd.DataFrame(rows)}, "raw": {"tceq_industrial": raw}}


# ---------------------------------------------------------------------------
# TCEQ wastewater permits  (new domestic wastewater plants = new development)
# ---------------------------------------------------------------------------
def collect_tceq_wastewater(fetch) -> dict:
    ds = settings.SOURCES["tceq_wastewater"]["dataset"]
    upper = quote_list(c.upper() for c in settings.COUNTIES)
    raw = fetch(ds, {
        "$select": "permittee_name,ai_site_name,facility_county,site_city,authorization_type,"
                   "date_coverage_began,authorization_status,permit_number,latitude,longitude",
        "$where": f"upper(facility_county) in {upper} AND date_coverage_began >= '{_two_years_ago()}' "
                  "AND authorization_type like '%DOM WW%'",
        "$order": "permit_number",
    })
    by_upper = {c.upper(): c for c in settings.COUNTIES}
    rows = []
    for r in raw:
        county = by_upper.get((r.get("facility_county") or "").upper())
        permittee = r.get("permittee_name")
        if not county or not permittee:
            continue
        # several permittees can be listed together, separated by ';'
        for name in [n.strip() for n in str(permittee).split(";") if n.strip()]:
            lat, lon = _num(r.get("latitude")), _num(r.get("longitude"))
            rows.append({
                "permit_number": r.get("permit_number"),
                "permittee": names.display(name),
                "company_key": names.normalize(name),
                "site_name": names.display(r.get("ai_site_name")),
                "county": county,
                "city": names.display(r.get("site_city")).title(),
                "latitude": lat or None, "longitude": lon or None,
                "permit_start": _date(r.get("date_coverage_began")),
                "permit_type": r.get("authorization_type"),
                "status": r.get("authorization_status"),
                "source_url": _record_url(ds, permit_number=r.get("permit_number")),
            })
    return {"tables": {"tceq_wastewater": pd.DataFrame(rows)}, "raw": {"tceq_wastewater": raw}}


# ---------------------------------------------------------------------------
# USAspending federal contract awards
# ---------------------------------------------------------------------------
USASPENDING_URL = "https://api.usaspending.gov/api/v2/search/spending_by_award/"
USASPENDING_FIELDS = ["Award ID", "Recipient Name", "Award Amount", "Description", "Start Date",
                      "End Date", "NAICS", "Awarding Agency", "Place of Performance Zip5"]


def collect_usaspending(post_json) -> dict:
    """One search per county: construction (NAICS 23) and landscaping (561730) contracts."""
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    rows, raw_all = [], []
    for county, fips in settings.COUNTY_FIPS.items():
        page = 1
        while True:
            body = {
                "filters": {
                    "award_type_codes": ["A", "B", "C", "D"],
                    "time_period": [{"start_date": _two_years_ago(), "end_date": today}],
                    "place_of_performance_locations": [{"country": "USA", "state": "TX", "county": fips}],
                    "naics_codes": {"require": ["23", "561730"]},
                },
                "fields": USASPENDING_FIELDS,
                "sort": "Award Amount", "order": "desc", "limit": 100, "page": page,
            }
            data = post_json(USASPENDING_URL, body)
            results = data.get("results", []) or []
            for r in results:
                raw_all.append({"county": county, **r})
                recipient = r.get("Recipient Name")
                award_id = r.get("Award ID") or r.get("generated_internal_id")
                if not recipient or not award_id:
                    continue
                naics = r.get("NAICS")
                naics_code = naics.get("code") if isinstance(naics, dict) else naics
                naics_desc = naics.get("description") if isinstance(naics, dict) else None
                gid = r.get("generated_internal_id")
                rows.append({
                    "award_id": str(award_id),
                    "recipient": names.display(recipient),
                    "company_key": names.normalize(recipient),
                    "county": county,
                    "amount": _num(r.get("Award Amount")),
                    "description": names.display(r.get("Description")),
                    "start_date": _date(r.get("Start Date")),
                    "end_date": _date(r.get("End Date")),
                    "naics": str(naics_code) if naics_code else None,
                    "naics_description": naics_desc,
                    "agency": r.get("Awarding Agency"),
                    "source_url": f"https://www.usaspending.gov/award/{gid}" if gid
                                  else settings.SOURCES["usaspending"]["page"],
                })
            meta = data.get("page_metadata") or {}
            if not meta.get("hasNext") or page >= 20:
                break
            page += 1
            time.sleep(0.5)
    df = pd.DataFrame(rows)
    if not df.empty:
        df = df.drop_duplicates(subset=["award_id", "company_key"])
    return {"tables": {"federal_awards": df}, "raw": {"usaspending": raw_all}}


# ---------------------------------------------------------------------------
# City of Houston weekly permit report (HTML table; no company names)
# ---------------------------------------------------------------------------
HOUSTON_KEEP = re.compile(
    r"SITE ?WORK|SITEWRK|STWRK|W/SW\b|/SW/|DETENTION|PAVING|PARKING LOT|GRADING|FILL|"
    r"\bNEW\b.*(SHELL|WAREHOUSE|BLDG|BUILDING|SCHOOL|STORE|RETAIL|OFFICE|APART|HOTEL|CHURCH|FACILITY)|"
    r"SHELL|WAREHOUSE|BLD ?DEMO|DEMO BLD|DEMO RES|DEMOLI", re.I)
HOUSTON_SKIP = re.compile(r"REMODEL|REPAIR|INTERIOR|FLR\b|\(\d+/\d+\)|SPEC LIST|OCC REPORT", re.I)


class _RowParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows, self._row, self._cell, self._depth = [], None, None, 0

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self._row = []
        elif tag == "td" and self._row is not None:
            self._cell = []

    def handle_endtag(self, tag):
        if tag == "td" and self._cell is not None and self._row is not None:
            self._row.append(" ".join("".join(self._cell).split()))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            self.rows.append(self._row)
            self._row = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


def parse_houston_permits(html: str) -> list[dict]:
    parser = _RowParser()
    parser.feed(html)
    out = []
    for cells in parser.rows:
        if len(cells) != 6 or not re.fullmatch(r"\d{5}", cells[0]) or not re.fullmatch(r"\d{4}/\d{2}/\d{2}", cells[1]):
            continue
        zip_, date_, ptype, proj, addr, comments = cells
        out.append({"zip": zip_, "permit_date": date_.replace("/", "-"), "permit_type": ptype,
                    "project_no": proj, "address": addr, "comments": comments})
    return out


def collect_houston_permits(get_text) -> dict:
    url = settings.SOURCES["houston_permits"]["page"]
    rows = parse_houston_permits(get_text(url))
    if not rows:
        raise RuntimeError("No permit rows found on the City of Houston report page (format may have changed).")
    keep = []
    for r in rows:
        text = f"{r['permit_type']} {r['comments']}"
        demo = r["permit_type"].lower().startswith("demol")
        if demo or (HOUSTON_KEEP.search(text) and not HOUSTON_SKIP.search(text)):
            keep.append({**r, "issuer": "City of Houston", "source_url": url})
    df = pd.DataFrame(keep, columns=["project_no", "zip", "permit_date", "permit_type", "address",
                                     "comments", "issuer", "source_url"])
    return {"tables": {"houston_permits": df.drop_duplicates("project_no")}, "raw": {"houston_permits": rows}}


# ---------------------------------------------------------------------------
# City of Houston subdivision plat reports (one Excel file per Planning Commission date)
# ---------------------------------------------------------------------------
PLAT_LINK = re.compile(r'href="([^"]*Plat-Current-Agenda-Spreadsheet-(\d{2})-(\d{2})-(\d{4})\.xlsx)"', re.I)
BUSINESS_WORDS = re.compile(
    r"\b(LLC|L\.?L\.?C|LP|L\.?P|LTD|INC|CORP|CORPORATION|CO|COMPANY|PLLC|PARTNERS|PARTNERSHIP|GROUP|HOLDINGS?|"
    r"HOMES?|BUILDERS?|BUILDING|CONSTRUCTION|DEVELOPMENT|DEVELOPERS?|DEV|LAND|PROPERT(Y|IES)|REALTY|INVESTMENTS?|"
    r"CAPITAL|VENTURES?|ENTERPRISES?|COMMUNIT(Y|IES)|RESOURCES|SERVICES|TRUST|FUND|MUD|DISTRICT|AUTHORITY|ISD|"
    r"CITY|COUNTY|CHURCH|MINISTRIES|ASSOCIATION|FOUNDATION|ESTATES|RANCH|FARMS?)\b", re.I)


def plat_developer_ok(name) -> bool:
    """Keep business names; drop what looks like a private person's name.

    Kept: names with a business word (LLC, LP, Homes, Development…) or a single word
    (a brand such as 'BHA'). Dropped: two or more words with no business word
    (e.g. 'Jane Smith'), because it is most likely a person.
    """
    if not isinstance(name, str) or not name.strip():
        return False
    if BUSINESS_WORDS.search(name):
        return True
    return len(name.split()) == 1


def parse_plat_sheet(content: bytes, source_url: str) -> list[dict]:
    import io
    df = pd.read_excel(io.BytesIO(content), engine="calamine")
    needed = {"Subdivision Name", "App No.", "County", "Developer Company Name"}
    if not needed.issubset(df.columns):
        raise RuntimeError(f"Plat spreadsheet columns changed; found {list(df.columns)[:12]}")
    rows = []
    for _, r in df.iterrows():
        county_raw = str(r.get("County") or "")
        county = next((c for c in settings.COUNTIES if county_raw.lower().startswith(c.lower())), None)
        dev = r.get("Developer Company Name")
        if not county or not plat_developer_ok(dev):
            continue
        dev = " ".join(str(dev).split()).split(", a Texas")[0].strip(" ,")
        lots = _num(r.get("Number of Lots Created")) or 0
        acres = _num(r.get("Total Acreage")) or 0
        app_type = str(r.get("Application Type") or "")
        org = r.get("Organization")
        rows.append({
            "app_no": str(r.get("App No.")),
            "subdivision": names.display(r.get("Subdivision Name")),
            "developer": names.display(dev),
            "company_key": names.normalize(dev),
            "prepared_by": names.display(org) if isinstance(org, str) and plat_developer_ok(org) else None,
            "county": county,
            "zip": str(r.get("Zipcode") or "")[:5],
            "app_type": app_type,
            "land_use": names.display(r.get("Land Use")),
            "acres": acres, "lots": int(lots),
            "pc_date": _date(r.get("PC Date (Cycle)")),
            "submitted": _date(r.get("Date Submitted")),
            "plat_pdf": r.get("Download Subdivision Plat PDF File") if isinstance(r.get("Download Subdivision Plat PDF File"), str) else None,
            "source_url": source_url,
            # Applicant person names and phone numbers are deliberately not stored.
        })
    return rows


def collect_houston_plats(net, max_files: int = 6) -> dict:
    from urllib.parse import urljoin
    page = settings.SOURCES["houston_plats"]["page"]
    html = net.get_text(page)
    links = {}
    for m in PLAT_LINK.finditer(html):
        href, mm, dd, yyyy = m.groups()
        links[f"{yyyy}-{mm}-{dd}"] = urljoin(page, href)
    if not links:
        raise RuntimeError("No plat spreadsheet links found on the Planning Department page (format may have changed).")
    rows, used = [], []
    for when in sorted(links, reverse=True)[:max_files]:
        rows.extend(parse_plat_sheet(net.get_bytes(links[when]), links[when]))
        used.append(links[when])
    df = pd.DataFrame(rows)
    if not df.empty:
        df = df.drop_duplicates(subset=["app_no", "company_key"])
    return {"tables": {"houston_plats": df}, "raw": {"houston_plats_files": used}}


# ---------------------------------------------------------------------------
# Company contact details: addresses and phones for companies already found above
# ---------------------------------------------------------------------------
# Legal endings that mark a registered company (not a person's own name).
ENTITY_SUFFIX = re.compile(
    r"(^|[\s,])(L\.?\s?L\.?\s?C|INC|INCORPORATED|CORP|CORPORATION|L\.?\s?P|LTD|LIMITED|L\.?L\.?P|P\.?L\.?L\.?C|"
    r"CO|COMPANY|P\.?C)\.?$", re.I)
_NAME_ENDINGS = ["", " LLC", ", LLC", " L.L.C.", ", L.L.C.", " INC", " INC.", ", INC", ", INC.", " LP", ", LP",
                 ", L.P.", " LTD", ", LTD", ", LTD.", " CORP", " CORPORATION", ", CORP.", " CO", " CO.", ", CO.",
                 " COMPANY", " PLLC", ", PLLC"]


def is_registered_name(name) -> bool:
    """True if the name ends in a legal ending such as LLC, Inc., LP or Ltd."""
    return bool(ENTITY_SUFFIX.search(names.display(name).strip(" .,")))


def name_variants(name) -> set[str]:
    """Spellings a state register may use for one company name ('ABC, LLC', 'ABC LLC', 'ABC INC'…)."""
    upper = names.display(name).upper().strip()
    if not upper:
        return set()
    base = ENTITY_SUFFIX.sub("", upper.rstrip(" .")).strip(" ,")
    return {upper} | {base + e for e in _NAME_ENDINGS if base}


def format_phone(raw) -> str | None:
    """'7135551234' or '713-555-1234 x12' -> '(713) 555-1234'. Returns None if it is not a US number."""
    digits = re.sub(r"\D", "", str(raw or ""))
    if len(digits) >= 11 and digits[0] == "1":
        digits = digits[1:]
    if len(digits) < 10 or digits[0] in "01":
        return None
    return f"({digits[:3]}) {digits[3:6]}-{digits[6:10]}"


def collect_franchise_tax(fetch, targets: dict, batch: int = 12) -> dict:
    """Mailing addresses of registered companies (LLCs, corporations…) found in the other sources.

    Only companies that do not already have an address are looked up, by exact name.
    """
    ds = settings.SOURCES["franchise_tax"]["dataset"]
    wanted = targets.get("need_address", {})
    keys = sorted(wanted)
    rows, calls = [], 0
    for i in range(0, len(keys), batch):
        variants = sorted({v for k in keys[i:i + batch] for n in wanted[k] for v in name_variants(n)})
        if not variants:
            continue
        calls += 1
        raw = fetch(ds, {
            "$select": "taxpayer_number,taxpayer_name,taxpayer_address,taxpayer_city,taxpayer_state,taxpayer_zip",
            "$where": f"taxpayer_name in {quote_list(variants)}",
            "$order": "taxpayer_number",
        })
        for r in raw:
            key = names.normalize(r.get("taxpayer_name"))
            if key not in wanted or not r.get("taxpayer_number") or not r.get("taxpayer_address"):
                continue
            rows.append({
                "taxpayer_number": str(r["taxpayer_number"]),
                "name": names.display(r.get("taxpayer_name")),
                "company_key": key,
                "address": names.display(r.get("taxpayer_address")),
                "city": names.display(r.get("taxpayer_city")).title(),
                "state": names.display(r.get("taxpayer_state")).upper(),
                "zip": str(r.get("taxpayer_zip") or "")[:5],
                "source_url": _record_url(ds, taxpayer_number=r["taxpayer_number"]),
            })
    df = pd.DataFrame(rows, columns=["taxpayer_number", "name", "company_key", "address", "city", "state",
                                     "zip", "source_url"])
    return {"tables": {"franchise_tax": df}, "raw": {"franchise_tax": {"lookups": len(keys), "calls": calls,
                                                                           "found": len(df)}}}


# Column positions in the Comptroller's vendor files (same for web_name.csv and hub_name.csv;
# checked against the live files on 2026-12-18). Only these columns are ever read: the
# contact person and email columns are skipped on purpose.
VENDOR_COLS = {0: "vid", 1: "name", 2: "addr1", 3: "addr2", 4: "city", 5: "state", 6: "zip", 8: "phone"}


def parse_vendor_file(content: bytes) -> pd.DataFrame:
    """Read a vendor file. Its header row is one column shorter than its data rows, so the
    columns are taken by position (they are the same in both files), not by header name."""
    import csv
    import io
    reader = csv.reader(io.StringIO(content.decode("latin-1")))
    rows = []
    for r in reader:
        if len(r) < 14:
            continue
        vid = r[0].strip()
        if not vid[:11].isdigit():   # header row
            continue
        rows.append({name: r[i].strip() for i, name in VENDOR_COLS.items()})
    if not rows:
        raise RuntimeError("State vendor file had no vendor rows (format may have changed).")
    return pd.DataFrame(rows, columns=list(VENDOR_COLS.values()))


def collect_state_vendors(get_bytes, targets: dict) -> dict:
    """Business phones (and addresses) from the state vendor lists, for companies found in the other sources.

    A vendor is matched by Texas taxpayer number when one is known (the first 11 digits of the
    vendor ID), otherwise by exact company name.
    """
    keys = set(targets.get("keys", ()))
    taxpayers = set(targets.get("taxpayers", ()))
    rows, read = [], 0
    for list_name, url in settings.STATE_VENDOR_FILES.items():
        vendors = parse_vendor_file(get_bytes(url))
        read += len(vendors)
        for v in vendors.itertuples(index=False):
            tp = v.vid[:11]
            key = names.normalize(v.name)
            by_tp = tp in taxpayers
            if not by_tp and key not in keys:
                continue
            registered = by_tp or is_registered_name(v.name)
            if settings.CONTACTS_FOR_REGISTERED_COMPANIES_ONLY and not registered:
                continue
            phone = format_phone(v.phone)
            address = names.display(" ".join(x for x in (v.addr1, v.addr2) if x))
            if not phone and not address:
                continue
            rows.append({
                # the vendor ID is not stored: for a sole owner it can be based on a personal tax ID
                "vendor_id": f"{list_name}-" + hashlib.sha1(v.vid.encode()).hexdigest()[:16],
                "taxpayer_number": tp if registered else None,
                "name": names.display(v.name),
                "company_key": key,
                "matched_by": "taxpayer number" if by_tp else "name",
                "registered": registered,
                "address": address or None,
                "city": names.display(v.city).title() or None,
                "state": names.display(v.state).upper() or None,
                "zip": str(v.zip or "")[:5] or None,
                "phone": phone,
                "list": list_name,
                "source_url": settings.SOURCES["state_vendors"]["page"],
            })
    df = pd.DataFrame(rows, columns=["vendor_id", "taxpayer_number", "name", "company_key", "matched_by",
                                     "registered", "address", "city", "state", "zip", "phone", "list", "source_url"])
    df = df.drop_duplicates(subset=["vendor_id"])
    return {"tables": {"state_vendors": df}, "raw": {"state_vendors": {"vendors_read": read, "matched": len(df)}}}


# ---------------------------------------------------------------------------
# Registry: every collector takes a Net (or test fake) with .socrata/.post_json/.get_text
# ---------------------------------------------------------------------------
COLLECTORS = {
    "txdot_bids": lambda net: collect_txdot_bids(net.socrata),
    "txdot_awards": lambda net: collect_txdot_awards(net.get_text, net.get_bytes, net.known_award_dates()),
    "txdot_bonding": lambda net: collect_txdot_bonding(net.socrata),
    "txdot_recap": lambda net: collect_txdot_recap(net.socrata),
    "txdot_projects": lambda net: collect_txdot_projects(net.socrata),
    "txdot_planholders": lambda net: collect_txdot_planholders(net.socrata),
    "comptroller": lambda net: collect_comptroller(net.socrata),
    "tceq_concrete": lambda net: collect_tceq_concrete(net.socrata),
    "tceq_industrial": lambda net: collect_tceq_industrial(net.socrata),
    "tceq_wastewater": lambda net: collect_tceq_wastewater(net.socrata),
    "usaspending": lambda net: collect_usaspending(net.post_json),
    "houston_permits": lambda net: collect_houston_permits(net.get_text),
    "houston_plats": lambda net: collect_houston_plats(net),
    # these two only add contact details to companies found above, so they run last
    "franchise_tax": lambda net: collect_franchise_tax(net.socrata, net.targets()),
    "state_vendors": lambda net: collect_state_vendors(net.get_bytes, net.targets()),
}
