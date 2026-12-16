"""Shared helpers for the Streamlit app: data loading, filters and labels."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from . import db, settings

TABLES = ["companies", "evidence", "company_counties", "txdot_projects", "txdot_let_projects",
          "project_relevance", "txdot_bids", "txdot_planholders", "businesses", "concrete_plants",
          "tceq_industrial", "tceq_wastewater", "federal_awards", "site_permits", "source_runs"]

# Groups used by the "Recent public records" feed
RECORD_GROUPS = {
    "txdot_bids": "Contract wins & bids",
    "usaspending": "Contract wins & bids",
    "txdot_planholders": "Bidding now",
    "tceq_industrial": "New permits",
    "tceq_wastewater": "New permits",
    "tceq_concrete": "New permits",
    "comptroller": "New businesses",
}

SOURCE_LABELS = {k: v["name"] for k, v in settings.SOURCES.items()}


@st.cache_data(ttl=3600, show_spinner="Loading public records…")
def load() -> dict[str, pd.DataFrame]:
    """Read the saved CSV tables (written by the daily update)."""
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
    """Sidebar county picker shared by every page (all 25 counties by default)."""
    all_counties = list(settings.COUNTIES)
    with st.sidebar:
        st.markdown("**Counties**")
        mode = st.radio("Counties", ["All counties", "Choose counties"], key="county_mode",
                        label_visibility="collapsed")
        if mode == "All counties":
            return all_counties
        picked = st.multiselect("Pick one or more", all_counties, key="counties",
                                placeholder="Select counties…")
        if not picked:
            st.caption("No county picked — showing all.")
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


def last_updated(data) -> str:
    runs = data.get("source_runs", pd.DataFrame())
    ok = runs[runs["status"] == "ok"] if not runs.empty else runs
    return (ok["run_at"].max() + " UTC") if not ok.empty else "never"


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
.block-container {padding-top: 2rem; max-width: 1300px;}
[data-testid="stMetricValue"] {font-size: 1.8rem;}
.dr-note {color: #9CA3AF; font-size: 0.85rem;}
h1, h1 span {color: #F97316 !important;}
</style>
"""
