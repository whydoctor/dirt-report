"""Shared helpers for the Streamlit app: data loading, filters and labels."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from . import db, settings

TABLES = ["companies", "evidence", "company_counties", "txdot_projects", "txdot_let_projects",
          "project_relevance", "txdot_bids", "txdot_results", "txdot_planholders", "businesses", "concrete_plants",
          "tceq_industrial", "tceq_wastewater", "federal_awards", "site_permits", "houston_plats", "source_runs"]

LEAD_TYPES = {
    "Project activity": "Has public records of real work: bid on or won a contract, holds plans for an open "
                        "bid, or was granted a permit or subdivision plat.",
    "New business": "Registered with the state in the last 12 months in a loader-heavy trade, with no project "
                    "records yet. New companies often need their first machines.",
    "Business listing": "An existing business registered in a loader-heavy trade (landscaping, site prep, "
                        "utilities, concrete…) with no project records yet. Useful for prospecting by trade.",
}

# Groups used by the "Recent public records" feed. "Contract bids" holds every bid and federal
# contract; "Lowest bids" holds TxDOT awards, low bidders still waiting on a decision, and federal contracts.
RECORD_GROUPS = {
    "txdot_bids": "Contract bids",
    "usaspending": "Contract bids",
    "txdot_planholders": "Bidding now",
    "tceq_industrial": "New permits",
    "tceq_wastewater": "New permits",
    "tceq_concrete": "New permits",
    "comptroller": "New businesses",
    "houston_plats": "New subdivisions",
}
FEED_GROUPS = ["New permits", "New subdivisions", "Contract bids", "Lowest bids", "Bidding now"]


def in_record_groups(ev: pd.DataFrame, picked: list[str]) -> pd.Series:
    """True for evidence rows that belong to any of the picked feed groups."""
    mask = ev["source"].map(RECORD_GROUPS).isin(picked)
    if "Lowest bids" in picked:
        won = ev["won"].astype(str).str.strip().str.lower().isin(["1", "1.0", "true"])
        waiting = ev["role"].isin(["TxDOT low bidder", "TxDOT low bid (deferred)"])
        mask |= ((ev["source"] == "txdot_bids") & (won | waiting)) | (ev["source"] == "usaspending")
    return mask


def bid_label(bid, results: pd.DataFrame) -> str:
    """'Contract awarded', 'Low bidder', 'Bidder (rank 2)'... for one TxDOT bid, by the company TxDOT names."""
    low = bid["rank"] == 1
    hit = results[(results["ccsj"] == bid["ccsj"]) & (results["let_date"] == bid["let_date"])] if not results.empty else results
    if not hit.empty:
        r = hit.iloc[0]
        if r["decision"] == "Awarded" and r["company_key"] == bid["company_key"]:
            return "Contract awarded"
        if low:
            return "Low bid (not awarded)" if r["decision"] == "Awarded" else f"Low bid ({r['decision'].lower()})"
    return "Low bidder" if low else f"Bidder (rank {int(bid['rank'])})" if pd.notna(bid["rank"]) else "Bidder"


SOURCE_LABELS = {k: v["name"] for k, v in settings.SOURCES.items()}


def _data_version() -> str:
    """Changes whenever the daily update saves new files, so the app reloads right away."""
    files = sorted(db.TABLE_DIR.glob("*.csv")) if db.TABLE_DIR.exists() else []
    return "|".join(f"{f.name}:{f.stat().st_mtime_ns}:{f.stat().st_size}" for f in files)


def load() -> dict[str, pd.DataFrame]:
    """Read the saved CSV tables (written by the daily update)."""
    return _load(_data_version())


@st.cache_data(show_spinner="Loading public records…", max_entries=2)
def _load(version: str) -> dict[str, pd.DataFrame]:
    if not (db.TABLE_DIR / "companies.csv").exists():
        return {}
    out = {}
    for t in TABLES:
        f = db.TABLE_DIR / f"{t}.csv"
        try:
            out[t] = db.read_csv_table(f) if f.exists() else pd.DataFrame()
        except pd.errors.EmptyDataError:
            out[t] = pd.DataFrame()
    return out


def require_data() -> dict[str, pd.DataFrame]:
    data = load()
    if not data or data.get("companies", pd.DataFrame()).empty:
        st.warning(
            "No data has been collected yet. The daily update runs automatically on GitHub; "
            "you can also start it by hand from the repository's **Actions** tab → "
            "**Update data** → **Run workflow**."
        )
        st.stop()
    return data


def county_filter() -> list[str]:
    """Sidebar county picker shared by every page. Leaving it empty means all 25 counties."""
    all_counties = list(settings.COUNTIES)
    with st.sidebar:
        picked = st.multiselect("Choose counties", all_counties, key="counties", placeholder="Showing all counties",
                                help="Pick one or more counties to narrow every page. Leave empty to show all 25.")
    return picked or all_counties


def companies_in(data, counties) -> pd.DataFrame:
    cc = data["company_counties"]
    keys = set(cc[cc["county"].isin(counties)]["company_key"])
    comp = data["companies"]
    out = comp[comp["company_key"].isin(keys)].copy()
    out["trade"] = out["trade"].fillna("—")
    out["county_short"] = out["counties"].map(short_counties)
    return out


def short_counties(text) -> str:
    """'Austin, Brazos, Harris' -> 'Austin +2' so tables stay narrow."""
    parts = [p.strip() for p in str(text or "").split(",") if p.strip()]
    if not parts:
        return "—"
    return parts[0] if len(parts) == 1 else f"{parts[0]} +{len(parts) - 1}"


def money(x) -> str:
    if x is None or pd.isna(x):
        return "—"
    return f"${x/1e6:,.1f}M" if x >= 1e6 else f"${x:,.0f}"


def label(kind: str) -> str:
    """Small text labels separating facts from calculations and inferences."""
    return {
        "fact": ":green-badge[Public record]",
        "derived": ":blue-badge[Calculated]",
        "inference": ":orange-badge[Inference]",
    }[kind]


CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Anton&display=swap');
.block-container {padding-top: 2rem; max-width: 1300px;}
[data-testid="stMetricValue"] {font-size: 1.8rem;}
.dr-note {color: #9CA3AF; font-size: 0.85rem;}
ul.dr-reasons {margin: 0 0 0.25rem 0; padding-left: 1.1rem; font-size: 0.85rem; line-height: 1.35;}
ul.dr-reasons li {margin: 0 0 0.15rem 0; padding: 0;}
h1, h1 span {color: #F97316 !important;}
/* Page titles: Impact, with Anton (a free look-alike) for devices that don't have Impact */
h1, h1 span {font-family: Impact, Anton, "Arial Narrow", sans-serif !important;
             font-weight: 400 !important; letter-spacing: 0.02em;}
</style>
"""


# Source links: the pipeline stores exact-record API links (raw JSON). For people,
# send them to the dataset's normal web page and show the number to search for there.
_RECORD_FIELDS = {
    "permit_no": "Permit",
    "permit_number": "Permit",
    "taxpayer_number": "Taxpayer",
    "controlling_project_id_ccsj": "CCSJ",
    "project_id": "Project",
}


def readable_source(url) -> tuple[str | None, str]:
    """Return (web page link, record number to search for) for a stored source link."""
    if not isinstance(url, str) or not url:
        return None, ""
    from urllib.parse import parse_qsl, urlsplit
    parts = urlsplit(url)
    if not parts.path.startswith("/resource/") or not parts.path.endswith(".json"):
        return url, ""
    dataset = parts.path[len("/resource/"):-len(".json")]
    page = f"{parts.scheme}://{parts.netloc}/d/{dataset}"
    for field, value in parse_qsl(parts.query):
        if field in _RECORD_FIELDS and value:
            return page, f"{_RECORD_FIELDS[field]} {value}"
    return page, ""


def readable_sources(df: pd.DataFrame, col: str = "url") -> pd.DataFrame:
    """Copy of df with `col` pointing at web pages and a `record_no` column added."""
    out = df.copy()
    pairs = [readable_source(u) for u in out[col]] if col in out else []
    out[col] = [p for p, _ in pairs]
    out["record_no"] = [r for _, r in pairs]
    return out
