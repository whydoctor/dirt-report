"""Dirt Report — compact-loader sales and rental prospects from Texas public records."""
from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import plotly.express as px
import streamlit as st

from dirt import settings, ui

st.set_page_config(page_title="Dirt Report", page_icon="🚜", layout="wide")
st.markdown(ui.CSS, unsafe_allow_html=True)

BLUE, EARTH, GRAY = "#FDBA74", "#F97316", "#6B7280"   # light orange, orange, gray
PALETTE = ["#F97316", "#FDBA74", "#9CA3AF", "#C2410C", "#FCD34D"]
px.defaults.template = "plotly_dark"
SCORE_COLS = {
    "sales_score": st.column_config.ProgressColumn("Sales score", min_value=0, max_value=100, format="%d"),
    "rental_score": st.column_config.ProgressColumn("Rental score", min_value=0, max_value=100, format="%d"),
}


def style(fig):
    fig.update_layout(paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
    return fig


def disclaimer():
    st.caption(
        "Dirt Report is an independent project using public government records. Scores rank leads worth "
        "investigating; a permit, bid or contract is evidence of activity, **not** proof that a company will "
        "buy or rent equipment. Not affiliated with any dealer or manufacturer."
    )


# =============================================================================
def page_overview():
    data = ui.require_data()
    counties = ui.county_filter()
    comp = ui.companies_in(data, counties)
    ev = data["evidence"]; ev = ev[ev["county"].isin(counties)]
    proj = data["txdot_projects"]; proj = proj[proj["county"].isin(counties)] if not proj.empty else proj
    today = date.today().isoformat()

    st.title("Dirt Report")
    st.markdown("Compact-loader prospects in Southeast Texas, built from public records. "
                f"<span class='dr-note'>Last updated {ui.last_updated(data)}</span>", unsafe_allow_html=True)

    upcoming = proj[(proj["actual_let_date"].isna()) & (proj["estimated_let_date"].fillna("") >= today)] if not proj.empty else proj
    new_biz = comp[comp["lead_type"] == "New business"]
    c = st.columns(4)
    c[0].metric("Companies identified", f"{len(comp):,}")
    c[1].metric("With documented project activity", f"{(comp['lead_type'] == 'Documented activity').sum():,}")
    c[2].metric("New businesses (12 months)", f"{len(new_biz):,}")
    c[3].metric("Upcoming TxDOT projects", f"{len(upcoming):,}")

    left, right = st.columns([3, 2])
    with left:
        st.subheader("Activity by county")
        by = (ev.groupby(["county", "source"]).size().reset_index(name="records"))
        by["source"] = by["source"].map(ui.SOURCE_LABELS)
        order = by.groupby("county")["records"].sum().sort_values(ascending=True).index.tolist()
        fig = px.bar(by, x="records", y="county", color="source", orientation="h",
                     category_orders={"county": order}, height=max(350, 22 * len(order)),
                     color_discrete_sequence=PALETTE)
        fig.update_layout(margin=dict(l=0, r=0, t=10, b=0), legend_title_text="", yaxis_title="", xaxis_title="Public records")
        st.plotly_chart(style(fig), width="stretch")
    with right:
        st.subheader("Top sales leads")
        top = comp.sort_values("sales_score", ascending=False).head(12)
        st.dataframe(top[["name", "counties", "sales_score"]], hide_index=True, width="stretch",
                     column_config={"name": "Company", "counties": "Counties", **SCORE_COLS})
        st.subheader("Newest businesses")
        nb = new_biz.sort_values("permit_date", ascending=False).head(8)
        st.dataframe(nb[["name", "trade", "counties", "permit_date"]], hide_index=True, width="stretch",
                     column_config={"name": "Company", "trade": "Trade", "counties": "County", "permit_date": "Permit issued"})

    bids = data["txdot_bids"]
    if not bids.empty:
        b = bids[bids["county"].isin(counties) & bids["let_date"].notna()].copy()
        b["month"] = b["let_date"].str[:7]
        monthly = b.groupby("month").agg(projects=("ccsj", "nunique"), companies=("company_key", "nunique")).reset_index()
        st.subheader("TxDOT letting activity by month")
        fig = px.line(monthly, x="month", y=["projects", "companies"], markers=True,
                      color_discrete_sequence=[EARTH, BLUE])
        fig.update_layout(margin=dict(l=0, r=0, t=10, b=0), legend_title_text="", xaxis_title="", yaxis_title="Count", height=300)
        st.plotly_chart(style(fig), width="stretch")
    disclaimer()


# =============================================================================
def page_leads():
    data = ui.require_data()
    counties = ui.county_filter()
    comp = ui.companies_in(data, counties).copy()

    st.title("Leads")
    st.markdown(f"{ui.label('inference')} Scores and loader relevance are calculated from public records "
                "to help you prioritize. Each lead shows exactly why it scored the way it did.")

    f1, f2, f3, f4 = st.columns([2, 2, 2, 1])
    sort = f1.radio("Rank by", ["Sales score", "Rental score"], horizontal=True)
    types = f2.multiselect("Lead type", ["Documented activity", "New business", "Registered business"],
                           default=["Documented activity", "New business"])
    rel = f3.multiselect("Loader relevance", ["High", "Medium", "Low", "None"], default=["High", "Medium"])
    min_score = f4.number_input("Min score", 0, 100, 20, step=5)
    search = st.text_input("Search company name", placeholder="e.g. excavation, landscaping…")

    sort_col = "sales_score" if sort == "Sales score" else "rental_score"
    view = comp[comp["lead_type"].isin(types) & comp["relevance_level"].isin(rel) & (comp[sort_col] >= min_score)]
    if search:
        view = view[view["name"].str.contains(search, case=False, na=False)]
    view = view.sort_values(sort_col, ascending=False)

    st.markdown(f"**{len(view):,} leads**")
    cols = ["name", "lead_type", "trade", "counties", "sales_score", "rental_score", "relevance_level",
            "txdot_wins_24m", "txdot_bids_24m", "last_activity", "city"]
    event = st.dataframe(
        view[cols], hide_index=True, width="stretch", height=460,
        on_select="rerun", selection_mode="single-row",
        column_config={"name": "Company", "lead_type": "Lead type", "trade": "Trade", "counties": "Counties",
                       "relevance_level": "Loader relevance", "txdot_wins_24m": "TxDOT wins (24 mo)",
                       "txdot_bids_24m": "TxDOT bids (24 mo)", "last_activity": "Latest activity",
                       "city": "City", **SCORE_COLS})
    export = view.drop(columns=["company_key"]).copy()
    st.download_button("Download these leads (CSV, opens in Excel)", export.to_csv(index=False).encode(),
                       file_name=f"dirt-report-leads-{date.today()}.csv", mime="text/csv")

    rows = event.selection.rows if event and event.selection else []
    if rows:
        st.divider()
        company_detail(data, view.iloc[rows[0]]["company_key"])
    else:
        st.caption("Select a row to see the company's evidence and score breakdown.")
    disclaimer()


def company_detail(data, key: str):
    comp = data["companies"].set_index("company_key")
    if key not in comp.index:
        st.info("Company not found.")
        return
    c = comp.loc[key]
    ev = data["evidence"]; ev = ev[ev["company_key"] == key].sort_values("date", ascending=False)

    st.header(c["name"])
    meta = [x for x in [c.get("trade"), c.get("city"), c.get("address")] if isinstance(x, str) and x]
    if meta:
        st.markdown(" · ".join(meta))
    st.markdown(f"**Counties with documented activity or location:** {c['counties']}")

    m = st.columns(5)
    m[0].metric("Sales score", int(c["sales_score"]))
    m[1].metric("Rental score", int(c["rental_score"]))
    m[2].metric("TxDOT wins (24 mo)", int(c["txdot_wins_24m"]))
    m[3].metric("TxDOT bids (24 mo)", int(c["txdot_bids_24m"]))
    m[4].metric("Won value (24 mo)", ui.money(c["txdot_won_value_24m"]))

    a, b = st.columns(2)
    with a:
        st.markdown(f"**Why this sales score** {ui.label('inference')}")
        for r in str(c["sales_reasons"] or "No positive signals").split(" | "):
            st.markdown(f"- {r}")
        st.markdown(f"**Why this rental score** {ui.label('inference')}")
        for r in str(c["rental_reasons"] or "No positive signals").split(" | "):
            st.markdown(f"- {r}")
    with b:
        st.markdown(f"**Why a compact loader may fit** {ui.label('inference')}")
        if c["relevance_reasons"]:
            for r in str(c["relevance_reasons"]).split(" | "):
                st.markdown(f"- Compact track loader / skid-steer potentially relevant — {r}")
        else:
            st.markdown("- No loader-related work found in the public records yet.")
        st.caption("Possible equipment uses based on the documented work — not a confirmed need. "
                   "Dirt Report has no information about this company's fleet or purchase plans.")

    st.markdown(f"**Public records** {ui.label('fact')}")
    show = ev[["date", "role", "county", "detail", "amount", "url"]].copy()
    st.dataframe(show, hide_index=True, width="stretch",
                 column_config={"date": "Date", "role": "Record", "county": "County", "detail": "Details",
                                "amount": st.column_config.NumberColumn("Bid amount", format="$%,.0f"),
                                "url": st.column_config.LinkColumn("Source", display_text="View record")})


# =============================================================================
def page_companies():
    data = ui.require_data()
    counties = ui.county_filter()
    comp = ui.companies_in(data, counties).sort_values("name")
    st.title("Companies")
    if comp.empty:
        st.info("No companies in the selected counties.")
        return
    options = dict(zip(comp["name"] + "  ·  " + comp["counties"], comp["company_key"]))
    choice = st.selectbox("Find a company", list(options), index=None, placeholder="Start typing a name…")
    if choice:
        company_detail(data, options[choice])
    else:
        st.caption(f"{len(comp):,} companies in the selected counties.")
    disclaimer()


# =============================================================================
def page_projects():
    data = ui.require_data()
    counties = ui.county_filter()
    proj = data["txdot_projects"]
    st.title("Projects")
    st.markdown(f"{ui.label('fact')} TxDOT projects in the selected counties. "
                f"{ui.label('inference')} Loader relevance is judged from bid items when available, otherwise from the work type.")
    if proj.empty:
        st.info("No TxDOT project data yet.")
        return
    rel = data["project_relevance"].drop_duplicates("ccsj")
    proj = proj[proj["county"].isin(counties)].merge(rel, on="ccsj", how="left")
    proj["relevance"] = proj["relevance"].fillna(0).astype(int)
    proj["loader_relevance"] = proj["relevance"].map({3: "High", 2: "Medium", 1: "Low", 0: "None"})
    today = date.today().isoformat()
    proj["timing"] = proj.apply(lambda r: "Let (awarded/bid)" if pd.notna(r["actual_let_date"]) else
                                ("Upcoming" if (r["estimated_let_date"] or "") >= today else "Past estimate"), axis=1)

    f1, f2, f3 = st.columns(3)
    timing = f1.multiselect("Timing", ["Upcoming", "Let (awarded/bid)", "Past estimate"], default=["Upcoming", "Let (awarded/bid)"])
    rel_f = f2.multiselect("Loader relevance", ["High", "Medium", "Low", "None"], default=["High", "Medium"])
    work = f3.multiselect("Type of work", sorted(proj["type_of_work"].dropna().unique()))
    view = proj[proj["timing"].isin(timing) & proj["loader_relevance"].isin(rel_f)]
    if work:
        view = view[view["type_of_work"].isin(work)]

    mapped = view.dropna(subset=["latitude", "longitude"])
    st.markdown(f"**{len(view):,} projects** · {len(mapped):,} with map coordinates from TxDOT")
    if not mapped.empty:
        fig = px.scatter_map(mapped, lat="latitude", lon="longitude", color="loader_relevance",
                             color_discrete_map={"High": EARTH, "Medium": BLUE, "Low": GRAY, "None": GRAY},
                             hover_name="project_name", hover_data={"county": True, "type_of_work": True,
                                                                    "estimated_let_date": True, "latitude": False, "longitude": False},
                             zoom=7, height=420, map_style="carto-darkmatter")
        fig.update_layout(margin=dict(l=0, r=0, t=0, b=0), legend_title_text="Loader relevance")
        st.plotly_chart(style(fig), width="stretch")
        st.caption("Points mark the project's starting location as published by TxDOT.")

    cols = ["project_name", "county", "city", "type_of_work", "timing", "estimated_let_date", "actual_let_date",
            "estimated_cost", "working_days", "loader_relevance", "reasons", "source_url"]
    view = view.sort_values("estimated_let_date").reset_index(drop=True)
    event = st.dataframe(
        view[cols], hide_index=True, width="stretch", height=420,
        on_select="rerun", selection_mode="single-row",
        column_config={"project_name": "Project", "county": "County", "city": "City", "type_of_work": "Work type",
                       "timing": "Status", "estimated_let_date": "Est. letting", "actual_let_date": "Let date",
                       "estimated_cost": st.column_config.NumberColumn("Est. cost", format="$%,.0f"),
                       "working_days": "Working days", "loader_relevance": "Loader relevance",
                       "reasons": "Why", "source_url": st.column_config.LinkColumn("Source", display_text="View record")})
    rows = event.selection.rows if event and event.selection else []
    if rows:
        p = view.iloc[rows[0]]
        ccsj = p["ccsj"]
        bids = data["txdot_bids"]
        b = bids[bids["ccsj"] == ccsj].sort_values("rank") if not bids.empty else bids
        st.subheader(p["project_name"])
        if b.empty:
            st.caption("No bids published for this project yet.")
        else:
            st.markdown(f"**Bidders** {ui.label('fact')}")
            st.dataframe(b[["rank", "vendor_name", "bid_amount", "won"]], hide_index=True, width="stretch",
                         column_config={"rank": "Rank", "vendor_name": "Company", "won": "Low bidder",
                                        "bid_amount": st.column_config.NumberColumn("Bid", format="$%,.0f")})
    disclaimer()


# =============================================================================
def page_county():
    data = ui.require_data()
    st.title("County view")
    county = st.selectbox("County", list(settings.COUNTIES), index=list(settings.COUNTIES).index("Harris"))
    comp = ui.companies_in(data, [county])
    ev = data["evidence"]; ev = ev[ev["county"] == county]
    proj = data["txdot_projects"]; proj = proj[proj["county"] == county] if not proj.empty else proj

    st.markdown(f"**Data coverage in {county} County** {ui.label('derived')}")
    cov = ev.groupby("source").size().reindex(list(settings.SOURCES), fill_value=0)
    cov.index = cov.index.map(ui.SOURCE_LABELS)
    cols = st.columns(len(cov) + 1)
    for col, (name, n) in zip(cols, cov.items()):
        col.metric(name, f"{n:,}")
    cols[-1].metric("TxDOT projects listed", f"{len(proj):,}")
    if ev.empty:
        st.info(f"No public records found for {county} County in the current sources.")
        return

    a, b = st.columns(2)
    with a:
        st.subheader("Top sales leads")
        st.dataframe(comp.sort_values("sales_score", ascending=False).head(15)[["name", "lead_type", "sales_score"]],
                     hide_index=True, width="stretch",
                     column_config={"name": "Company", "lead_type": "Lead type", **SCORE_COLS})
    with b:
        st.subheader("Top rental leads")
        st.dataframe(comp.sort_values("rental_score", ascending=False).head(15)[["name", "lead_type", "rental_score"]],
                     hide_index=True, width="stretch",
                     column_config={"name": "Company", "lead_type": "Lead type", **SCORE_COLS})
    st.subheader("Recent public records")
    st.dataframe(ev.sort_values("date", ascending=False).head(50)[["date", "name", "role", "detail", "url"]],
                 hide_index=True, width="stretch",
                 column_config={"date": "Date", "name": "Company", "role": "Record", "detail": "Details",
                                "url": st.column_config.LinkColumn("Source", display_text="View record")})
    disclaimer()


# =============================================================================
def page_methods():
    data = ui.load()
    st.title("Data sources & methods")
    runs = data.get("source_runs", pd.DataFrame()) if data else pd.DataFrame()

    st.subheader("Source status")
    rows = []
    for key, s in settings.SOURCES.items():
        r = runs[runs["source"] == key] if not runs.empty else runs
        ok = r[r["status"] == "ok"] if not r.empty else r
        last = r.sort_values("run_at").iloc[-1] if not r.empty else None
        rows.append({
            "Source": s["name"], "Agency": s["agency"], "What it provides": s["what"],
            "Last successful update": (ok["run_at"].max() + " UTC") if not ok.empty else "never",
            "Latest run": "OK" if last is not None and last["status"] == "ok" else
                          (f"FAILED — {last['message']}" if last is not None else "not run yet"),
            "Rows (latest)": int(ok.sort_values("run_at").iloc[-1]["rows"]) if not ok.empty else 0,
            "Dataset": s["page"],
        })
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch",
                 column_config={"Dataset": st.column_config.LinkColumn(display_text="Open dataset")})

    st.subheader("How it works")
    st.markdown(f"""
- **Collection.** Every day, an automated job downloads the sources above from **data.texas.gov**, the State of Texas
  open-data portal, for these {len(settings.COUNTIES)} counties: {", ".join(settings.COUNTIES)}.
  If a source fails, the others still update and the last good data is kept.
- **History.** Records are never deleted when they drop out of a source (for example, TxDOT bids older than 24 months),
  so company histories grow over time.
- **Companies.** Names are cleaned (punctuation and endings like "LLC" removed) and merged only when the cleaned names
  match **exactly**. Different businesses are never merged on a guess, so the same company can occasionally appear twice.
- **Counties.** A company is listed in a county when it bid on a project there, holds plans for a project there, or has a
  registered location or plant there. The issuing agency and the county where the work happens are kept separate.
- **Loader relevance** {ui.label('inference')}. TxDOT bid items (for example *Excavation*, *Embankment*, *Preparing right of way*,
  *Riprap*, *Sodding*, *Curb and gutter*) and registered trades (for example landscaping or site preparation) are matched
  against rules for work where skid-steers and compact track loaders are commonly used.
- **Scores** {ui.label('inference')}. Separate 0–100 sales and rental scores. Sales favors repeated wins, steady loader-relevant
  work, recent activity, several counties, new businesses and concrete plants. Rental favors recent short jobs, one-off wins,
  very new businesses and current bidding. Every point is explained on the company page. Weights are in `dirt/settings.py`.
""")
    st.subheader("Privacy")
    st.markdown("""
Only business information is shown. For businesses registered to an individual owner, Dirt Report keeps only a
business name that differs from the owner's name, and never stores the owner's name, taxpayer number or street address.
""")
    st.subheader("Known limitations")
    st.markdown("""
- TxDOT data names **prime bidders**, not their subcontractors. Many site-work subcontractors are therefore missing from
  project records and appear only through business registrations.
- Business registrations show a company **exists** in a trade, not that it is active or growing.
- City and county building permits are not included yet. Rural counties have fewer records.
- Bid rank 1 means the **low bidder**; TxDOT's award decision is not shown in this dataset.
- Nothing here reveals a company's existing equipment, fleet size or purchase plans.
""")
    disclaimer()


# =============================================================================
pages = [
    st.Page(page_overview, title="Overview", icon="📊", default=True),
    st.Page(page_leads, title="Leads", icon="🎯", url_path="leads"),
    st.Page(page_companies, title="Companies", icon="🏢", url_path="companies"),
    st.Page(page_projects, title="Projects", icon="🛣️", url_path="projects"),
    st.Page(page_county, title="County view", icon="📍", url_path="county"),
    st.Page(page_methods, title="Data & methods", icon="📄", url_path="methods"),
]
if __name__ == "__main__":  # lets tests import the page functions without running navigation
    st.navigation(pages).run()
