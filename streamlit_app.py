"""Dirt Report — compact-loader sales and rental prospects from Texas public records."""
from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import plotly.express as px
import pydeck as pdk
import streamlit as st

from dirt import settings, ui

st.set_page_config(page_title="Dirt Report", page_icon="assets/favicon.png", layout="wide")
st.markdown(ui.CSS, unsafe_allow_html=True)

ORANGE, LIGHT, GRAY = "#F97316", "#FDBA74", "#6B7280"
FIT_COLORS = {"High": [249, 115, 22, 230], "Medium": [253, 186, 116, 220], "Low": [107, 114, 128, 200], "None": [107, 114, 128, 200]}
px.defaults.template = "plotly_dark"

# Column settings shared by every table. Widths are set so tables fit the screen
# without sideways scrolling; long text is shortened and shown in full on hover.
COL = {
    "name": st.column_config.TextColumn("Company", width="large"),
    "county_short": st.column_config.TextColumn("Counties", width="small"),
    "county": st.column_config.TextColumn("County", width="small"),
    "lead_type": st.column_config.TextColumn("Lead type", width="small"),
    "relevance_level": st.column_config.TextColumn("Loader fit", width="small"),
    "sales_score": st.column_config.ProgressColumn("Sales", min_value=0, max_value=100, format="%d", width="small"),
    "rental_score": st.column_config.ProgressColumn("Rental", min_value=0, max_value=100, format="%d", width="small"),
    "date": st.column_config.TextColumn("Date", width="small"),
    "role": st.column_config.TextColumn("Record", width="medium"),
    "detail": st.column_config.TextColumn("Details", width="large"),
    "trade": st.column_config.TextColumn("Trade", width="medium"),
    "last_activity": st.column_config.TextColumn("Latest", width="small"),
    "url": st.column_config.LinkColumn("Source", display_text="Open", width="small"),
    "record_no": st.column_config.TextColumn("Record no.", width="small",
                                             help="Search for this number on the source page"),
    "amount": st.column_config.NumberColumn("Amount", format="$%,.0f", width="small"),
}


def table(df, cols, height=None, select=False, key=None, narrow=False):
    cfg = {c: COL[c] for c in cols if c in COL}
    if narrow and "name" in cfg:  # half-width tables: keep the score column on screen
        cfg["name"] = st.column_config.TextColumn("Company", width="medium")
    kwargs = dict(hide_index=True, width="stretch", column_config=cfg)
    if height:
        kwargs["height"] = height
    if select:
        kwargs.update(on_select="rerun", selection_mode=PICK_MODE, key=key)
    return st.dataframe(df[cols], **kwargs)


# Tables open a pop-up either from the row checkbox or by clicking the name in the row.
PICK_MODE = ["single-row", "single-cell"]
NAME_COLUMNS = {"name", "project"}


def selected_row(event):
    """Row the user picked: a checked row, or a clicked company or project name."""
    sel = event.selection if event is not None and event.selection else None
    if not sel:
        return None
    rows = sel.get("rows") or []
    if rows:
        return rows[0]
    for cell in sel.get("cells") or []:
        row, col = cell
        if col in NAME_COLUMNS:
            return int(row)
    return None


@st.dialog("Company profile", width="large")
def company_dialog(key: str):
    company_detail(ui.load(), key)


def open_company(df, event, table_key: str):
    """Open the company profile in a pop-up when the user clicks a row.

    It opens only when the selected row changes, so re-sorting or filtering the table
    (which can leave a row position selected) never pops it open again by itself.
    To reopen the same company, unselect the row and select it again.
    """
    row = selected_row(event)
    memo = st.session_state.setdefault("_opened", {})
    if row is None:
        memo.pop(table_key, None)
        return
    if memo.get(table_key) != row:
        memo[table_key] = row
        if row < len(df):
            company_dialog(df.iloc[row]["company_key"])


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
    today = date.today()

    st.title("Dirt Report")
    st.markdown("Compact-loader prospects in Southeast Texas, built from public records.")

    proj = data["txdot_projects"]
    proj = proj[proj["county"].isin(counties)] if not proj.empty else proj
    upcoming = proj[proj["actual_let_date"].isna() & (proj["estimated_let_date"].fillna("") >= today.isoformat())] if not proj.empty else proj
    c = st.columns(4)
    c[0].metric("Companies identified", f"{len(comp):,}")
    c[1].metric("With project activity", f"{(comp['lead_type'] == 'Project activity').sum():,}")
    c[2].metric("New businesses (12 mo)", f"{(comp['lead_type'] == 'New business').sum():,}")
    c[3].metric("Upcoming TxDOT projects", f"{len(upcoming):,}")

    # ---- Recent public records -------------------------------------------
    st.subheader("Recent public records")
    st.caption("New permits, subdivision plats, contract wins and bids tied to a named company — "
               "signs a company may be in the market. Click a company name to open its profile.")
    groups = ui.FEED_GROUPS
    picked = st.pills("Show", groups, selection_mode="multi",
                      default=["New permits", "New subdivisions", "Lowest bids"], label_visibility="collapsed")
    f2, f3, _ = st.columns([2, 2, 4])
    order = f2.selectbox("Sort", ["Newest first", "Highest sales score", "Highest rental score"],
                         label_visibility="collapsed")
    days = f3.selectbox("Window", [30, 60, 90, 180], index=2, format_func=lambda d: f"Last {d} days",
                        label_visibility="collapsed")
    ev = data["evidence"].copy()
    ev = ev[ev["county"].isin(counties)]
    # open lettings are current activity: show them as today, bid due date stays in the details
    ev.loc[ev["source"] == "txdot_planholders", "date"] = today.isoformat()
    start = (today - timedelta(days=days)).isoformat()
    # plan holders are dated by their bid due date (future) — include open lettings
    in_window = (ev["date"].fillna("") >= start) & (ev["date"].fillna("") <= today.isoformat())
    feed = ev[in_window & ui.in_record_groups(ev, picked or groups)]
    scores = comp.set_index("company_key")[["sales_score", "rental_score", "relevance_level"]]
    feed = feed.join(scores, on="company_key", how="inner")
    feed = feed[feed["relevance_level"].isin(["High", "Medium"])]
    feed["date"] = feed["date"].str[:10]
    # one row per company, record type and day (a bidder on a multi-county project appears once)
    feed = feed.drop_duplicates(subset=["company_key", "source", "date"])
    sort_cols = {"Highest sales score": ["sales_score", "date"], "Highest rental score": ["rental_score", "date"],
                 "Newest first": ["date", "sales_score"]}[order]
    # one row per company: its latest record, with a count of the others
    counts = feed.groupby("company_key").size()
    feed = feed.sort_values("date", ascending=False).drop_duplicates("company_key").copy()
    more = feed["company_key"].map(counts) - 1
    feed["role"] = feed["role"] + more.map(lambda n: f" (+{n} more)" if n > 0 else "")
    feed = feed.sort_values(sort_cols, ascending=False).reset_index(drop=True)
    score_col = "rental_score" if order == "Highest rental score" else "sales_score"
    st.markdown(f"**{len(feed):,} companies with new records**")
    event = table(feed, ["date", "name", "role", "county", score_col], height=420, select=True, key="feed")
    open_company(feed, event, "feed")

    # ---- New businesses ----------------------------------------------------
    st.subheader("New businesses")
    st.caption("Businesses in loader-heavy trades that registered in the last 12 months — new companies often need "
               "their first machines. Newest first.")
    nb = comp[comp["lead_type"] == "New business"].sort_values(["permit_date", "sales_score"], ascending=False).head(50)
    nb = nb.reset_index(drop=True)
    nb["permit_date"] = nb["permit_date"].astype(str).str[:10]
    cfg_nb = {"permit_date": st.column_config.TextColumn("Registered", width="small")}
    ev_nb = st.dataframe(nb[["permit_date", "name", "trade", "county_short", "sales_score"]], hide_index=True,
                         width="stretch", height=380, on_select="rerun", selection_mode=PICK_MODE, key="newbiz",
                         column_config={**{c: COL[c] for c in ["name", "trade", "county_short", "sales_score"]}, **cfg_nb})
    open_company(nb, ev_nb, "newbiz")

    # ---- Top leads ---------------------------------------------------------
    st.divider()
    a, b = st.columns(2)
    with a:
        st.subheader("Top sales leads")
        top_s = comp.sort_values("sales_score", ascending=False).head(10).reset_index(drop=True)
        open_company(top_s, table(top_s, ["name", "county_short", "sales_score"], narrow=True, select=True, key="ov_sales"), "ov_sales")
    with b:
        st.subheader("Top rental leads")
        top_r = comp.sort_values("rental_score", ascending=False).head(10).reset_index(drop=True)
        open_company(top_r, table(top_r, ["name", "county_short", "rental_score"], narrow=True, select=True, key="ov_rental"), "ov_rental")
    disclaimer()


# =============================================================================
def page_county():
    data = ui.require_data()
    st.title("Leads by County")
    county = st.selectbox("County", list(settings.COUNTIES), index=list(settings.COUNTIES).index("Harris"))
    comp = ui.companies_in(data, [county])
    ev = data["evidence"]; ev = ev[ev["county"] == county]

    st.subheader("Recent public records")
    st.caption("Newest records tied to a company in this county (High and Medium loader fit). "
               "Click a company name to open its profile and source links.")
    if ev.empty:
        st.info(f"No public records found for {county} County in the current sources.")
        return
    fit = comp.set_index("company_key")["relevance_level"]
    recent = ev[(ev["date"].fillna("") <= date.today().isoformat())
                & ev["company_key"].map(fit).isin(["High", "Medium"])]
    recent = recent.sort_values("date", ascending=False).head(60).copy()
    recent["date"] = recent["date"].str[:10]
    recent = recent.reset_index(drop=True)
    event = table(recent, ["date", "name", "role", "detail"], height=380, select=True, key="county_feed", narrow=True)
    open_company(recent, event, "county_feed")

    a, b = st.columns(2)
    with a:
        st.subheader("Top sales leads")
        top_s = comp.sort_values("sales_score", ascending=False).head(12).reset_index(drop=True)
        e1 = table(top_s, ["name", "sales_score"], select=True, key="county_sales", narrow=True)
        open_company(top_s, e1, "county_sales")
    with b:
        st.subheader("Top rental leads")
        top_r = comp.sort_values("rental_score", ascending=False).head(12).reset_index(drop=True)
        e2 = table(top_r, ["name", "rental_score"], select=True, key="county_rental", narrow=True)
        open_company(top_r, e2, "county_rental")

    proj = data["txdot_projects"]; proj = proj[proj["county"] == county] if not proj.empty else proj
    sp = data.get("site_permits", pd.DataFrame())
    sp = sp[sp["county"] == county] if not sp.empty else sp
    st.markdown(f"**Data coverage in {county} County** {ui.label('derived')}")
    m = st.columns(4)
    m[0].metric("Companies", f"{len(comp):,}")
    m[1].metric("Public records", f"{len(ev):,}")
    m[2].metric("TxDOT projects", f"{len(proj):,}")
    m[3].metric("City permits (site work)", f"{len(sp):,}")
    disclaimer()


# =============================================================================
def page_leads():
    data = ui.require_data()
    counties = ui.county_filter()
    comp = ui.companies_in(data, counties).copy()

    st.title("Leads Search")
    st.markdown(f"{ui.label('inference')} Scores and loader fit are calculated from public records to help "
                "you prioritize. Select a lead to see exactly why it scored the way it did.")

    st.markdown("**Which companies to include**")
    types = st.pills("Which companies to include", list(ui.LEAD_TYPES), selection_mode="multi",
                     default=["Project activity", "New business"], label_visibility="collapsed")
    st.caption("  \n".join(f"**{k}** — {v}" for k, v in ui.LEAD_TYPES.items()))
    f1, f3, f4 = st.columns([2, 3, 1])
    sort = f1.radio("Rank by", ["Sales score", "Rental score"], horizontal=True)
    rel = f3.multiselect("Loader fit", ["High", "Medium", "Low", "None"], default=["High", "Medium"],
                         help="How closely the company's documented work or trade matches compact-loader work.")
    min_score = f4.number_input("Min score", 0, 100, 20, step=5)
    types = types or list(ui.LEAD_TYPES)
    search = st.text_input("Search company name", placeholder="e.g. excavation, landscaping…")

    sort_col = "sales_score" if sort == "Sales score" else "rental_score"
    view = comp[comp["lead_type"].isin(types) & comp["relevance_level"].isin(rel) & (comp[sort_col] >= min_score)]
    if search:
        view = view[view["name"].str.contains(search, case=False, na=False)]
    view = view.sort_values(sort_col, ascending=False).reset_index(drop=True)

    st.markdown(f"**{len(view):,} leads**")
    event = table(view, ["name", "lead_type", "county_short", "relevance_level", "sales_score", "rental_score"],
                  height=460, select=True, key="leads")
    export = view.drop(columns=["company_key", "county_short", "address_url"], errors="ignore").copy()
    st.download_button("Download these leads (CSV, opens in Excel)", export.to_csv(index=False).encode(),
                       file_name=f"dirt-report-leads-{date.today()}.csv", mime="text/csv")
    open_company(view, event, "leads")
    disclaimer()


def company_detail(data, key: str):
    comp = data["companies"].set_index("company_key")
    if key not in comp.index:
        st.info("Company not found.")
        return
    c = comp.loc[key]
    ev = data["evidence"]; ev = ev[ev["company_key"] == key].sort_values("date", ascending=False).copy()
    ev["date"] = ev["date"].str[:10]

    st.header(c["name"])
    meta = [x for x in [c.get("trade"), c.get("city")] if isinstance(x, str) and x and x != "—"]
    if meta:
        st.markdown(" · ".join(meta))
    st.markdown(f"**Counties:** {c['counties']}")
    contact_info(c)

    m = st.columns(5)
    m[0].metric("Sales score", int(c["sales_score"]))
    m[1].metric("Rental score", int(c["rental_score"]))
    m[2].metric("TxDOT wins (24 mo)", int(c["txdot_wins_24m"]))
    m[3].metric("Federal awards (24 mo)", int(c.get("federal_awards_24m", 0) or 0))
    m[4].metric("New permits (12 mo)", int(c.get("recent_permits", 0) or 0))

    cols = st.columns(3)
    loader = c["relevance_reasons"] if isinstance(c["relevance_reasons"], str) and c["relevance_reasons"] \
        else "No loader-related work found in the public records yet."
    for col, title, text in zip(cols, ["Why this sales score", "Why this rental score", "Why a compact loader may fit"],
                                [c["sales_reasons"], c["rental_reasons"], loader]):
        with col:
            st.markdown(f"**{title}** {ui.label('inference')}")
            st.markdown(reason_list(text), unsafe_allow_html=True)
    st.caption("Loader fit shows possible equipment uses based on the documented work, not a confirmed need. "
               "Dirt Report has no information about this company's fleet or purchase plans.")

    st.markdown(f"**Public records** {ui.label('fact')}")
    table(ui.readable_sources(ev), ["date", "role", "county", "detail", "amount", "url", "record_no"])
    st.caption("Source opens the public dataset's web page. Search there for the record number to find this entry.")


def reason_list(text) -> str:
    """A tight, small-print bullet list (one HTML block, so the bullets don't get spaced apart)."""
    import html
    items = [r for r in str(text or "").split(" | ") if r.strip() and r != "nan"] or ["No positive signals"]
    return "<ul class='dr-reasons'>" + "".join(f"<li>{html.escape(r)}</li>" for r in items) + "</ul>"


def contact_info(c):
    """Address and business phone, each with the public record it came from."""
    def text(field):
        v = c.get(field)
        return v if isinstance(v, str) and v.strip() else None

    address, phone = text("address"), text("phone")
    lines = []
    if address:
        page, _ = ui.readable_source(text("address_url"))
        src = text("address_source") or "public record"
        src = f"[{src}]({page})" if page else src
        lines.append(f"**Address:** {address} <span class='dr-note'>· from {src}</span>")
    if phone:
        digits = "".join(ch for ch in phone if ch.isdigit())
        src = text("phone_source") or "public record"
        page = settings.SOURCES["state_vendors"]["page"]
        lines.append(f"**Phone:** [{phone}](tel:+1{digits}) <span class='dr-note'>· from [{src}]({page})</span>")
    if lines:
        st.markdown("  \n".join(lines) + f"  \n{ui.label('fact')}", unsafe_allow_html=True)
    else:
        st.markdown("<span class='dr-note'>No publicly listed business address or phone found yet.</span>",
                    unsafe_allow_html=True)


# =============================================================================
def page_companies():
    data = ui.require_data()
    counties = ui.county_filter()
    comp = ui.companies_in(data, counties).sort_values("name")
    st.title("Companies")
    if comp.empty:
        st.info("No companies in the selected counties.")
        return
    options = dict(zip(comp["name"] + "  ·  " + comp["county_short"], comp["company_key"]))
    choice = st.selectbox("Find a company", list(options), index=None, placeholder="Start typing a name…")
    if choice:
        company_detail(data, options[choice])
    else:
        st.caption(f"{len(comp):,} companies in the selected counties.")
    disclaimer()


# =============================================================================
def _project_contacts(data) -> pd.DataFrame:
    """For each TxDOT project: who to contact (low bidder, other bidders, plan holders)."""
    bids, ph = data["txdot_bids"], data.get("txdot_planholders", pd.DataFrame())
    res = data.get("txdot_results", pd.DataFrame())
    results = {(r["ccsj"], r["let_date"]): r for _, r in res.iterrows()}
    rows = {}
    if not bids.empty:
        for ccsj, g in bids.sort_values("rank").groupby("ccsj"):
            g = g[g["let_date"] == g["let_date"].max()]  # a rejected project can be bid again
            r = results.get((ccsj, g["let_date"].iloc[0])) if not g.empty else None
            if r is not None and r["decision"] == "Awarded":
                rows[ccsj] = {"ccsj": ccsj, "contact": f"Awarded: {r['contractor']}" + (f" (+{len(g) - 1} bidders)" if len(g) > 1 else ""),
                              "contact_key": r["company_key"]}
                continue
            if g.empty:
                continue
            what = f"Low bid ({r['decision'].lower()})" if r is not None else "Low bidder"
            low = g[g["won"].astype(str).isin(["True", "1", "true"])]
            low_name = low["vendor_name"].iloc[0] if not low.empty else g["vendor_name"].iloc[0]
            rows[ccsj] = {"ccsj": ccsj, "contact": f"{what}: {low_name}" + (f" (+{len(g) - 1} bidders)" if len(g) > 1 else ""),
                          "contact_key": low["company_key"].iloc[0] if not low.empty else g["company_key"].iloc[0]}
    if not ph.empty:
        for ccsj, g in ph.groupby("ccsj"):
            if ccsj in rows:
                continue
            names_ = list(g["vendor_name"])
            rows[ccsj] = {"ccsj": ccsj, "contact": "Plan holders: " + ", ".join(names_[:2]) + (f" (+{len(names_) - 2})" if len(names_) > 2 else ""),
                          "contact_key": g["company_key"].iloc[0]}
    return pd.DataFrame(rows.values(), columns=["ccsj", "contact", "contact_key"])


def page_projects():
    data = ui.require_data()
    counties = ui.county_filter()
    st.title("Projects Map")
    layer = st.segmented_control("Show", ["TxDOT projects", "New permitted sites", "Houston site permits"],
                                 default="TxDOT projects", label_visibility="collapsed")
    if layer == "New permitted sites":
        return _permitted_sites(data, counties)
    if layer == "Houston site permits":
        return _houston_permits(data, counties)

    proj = data["txdot_projects"]
    if proj.empty:
        st.info("No TxDOT project data yet.")
        return
    st.markdown(f"{ui.label('fact')} TxDOT projects with the companies bidding on them. "
                f"{ui.label('inference')} Loader fit comes from bid items when available, otherwise the work type.")
    rel = data["project_relevance"].drop_duplicates("ccsj")
    proj = proj[proj["county"].isin(counties)].merge(rel, on="ccsj", how="left").merge(_project_contacts(data), on="ccsj", how="left")
    proj["relevance"] = proj["relevance"].fillna(0).astype(int)
    proj["loader_fit"] = proj["relevance"].map({3: "High", 2: "Medium", 1: "Low", 0: "None"})
    proj["contact"] = proj["contact"].fillna("Not advertised yet")
    today = date.today().isoformat()
    proj["timing"] = proj.apply(lambda r: "Let" if pd.notna(r["actual_let_date"]) else
                                ("Upcoming" if (r["estimated_let_date"] or "") >= today else "Past estimate"), axis=1)
    proj["when"] = proj["actual_let_date"].fillna(proj["estimated_let_date"])

    f1, f2, f3 = st.columns(3)
    timing = f1.multiselect("Status", ["Upcoming", "Let", "Past estimate"], default=["Upcoming", "Let"])
    fit = f2.multiselect("Loader fit", ["High", "Medium", "Low", "None"], default=["High", "Medium"])
    has_contact = f3.toggle("Only projects with companies named", value=True)
    view = proj[proj["timing"].isin(timing) & proj["loader_fit"].isin(fit)]
    if has_contact:
        view = view[view["contact"] != "Not advertised yet"]
    view = view.sort_values("when", ascending=False).reset_index(drop=True)

    mapped = view.dropna(subset=["latitude", "longitude"])
    st.markdown(f"**{len(view):,} projects** · {len(mapped):,} with TxDOT map coordinates · "
                "click a point on the map or a project name in the table for details")
    if not mapped.empty:
        pts = mapped.assign(color=mapped["loader_fit"].map(FIT_COLORS))[
            ["longitude", "latitude", "ccsj", "project_name", "contact", "county", "when", "loader_fit", "color"]]
        st.caption("● orange = High loader fit · ● light orange = Medium · hover for details, click for the full project")
        map_event = map_chart(pts, "projects",
                              "<b>{project_name}</b><br/>{contact}<br/>{county} County · letting {when}", "proj_map")
        open_from_map(map_event, "projects", "ccsj", "proj_map", project_dialog)

    show = view.rename(columns={"project_name": "project"})
    cfg = {"project": st.column_config.TextColumn("Project", width="medium"),
           "contact": st.column_config.TextColumn("Companies to contact", width="large"),
           "county": COL["county"], "when": st.column_config.TextColumn("Letting", width="small"),
           "loader_fit": COL["relevance_level"]}
    event = st.dataframe(show[["project", "contact", "county", "when", "loader_fit"]], hide_index=True, width="stretch",
                         height=380, column_config=cfg, on_select="rerun", selection_mode=PICK_MODE, key="projects")
    row = selected_row(event)
    memo = st.session_state.setdefault("_opened", {})
    if row is None:
        memo.pop("projects", None)
    elif memo.get("projects") != row:
        memo["projects"] = row
        project_dialog(view.iloc[row]["ccsj"])
    disclaimer()


def map_chart(points: pd.DataFrame, layer_id: str, tooltip_html: str, key: str):
    """Dark clickable map of points (pydeck). Returns the selection event."""
    points = points.copy()
    for c in points.columns:  # tooltips need text, not blanks
        if c not in ("longitude", "latitude", "color"):
            points[c] = points[c].fillna("—").astype(str)
    layer = pdk.Layer("ScatterplotLayer", data=points, id=layer_id, get_position=["longitude", "latitude"],
                      get_fill_color="color", get_line_color=[17, 19, 21, 255], line_width_min_pixels=1, stroked=True,
                      get_radius=900, radius_min_pixels=5, radius_max_pixels=14, pickable=True, auto_highlight=True)
    view = pdk.ViewState(latitude=float(points["latitude"].median()), longitude=float(points["longitude"].median()), zoom=7)
    deck = pdk.Deck(layers=[layer], initial_view_state=view, map_provider="carto", map_style="dark",
                    tooltip={"html": tooltip_html, "style": {"backgroundColor": "#1C1F23", "color": "#E5E7EB"}})
    return st.pydeck_chart(deck, height=440, on_select="rerun", selection_mode="single-object", key=key)


def open_from_map(event, layer_id: str, field: str, key: str, dialog):
    """Open a pop-up for the map point the user clicked (once per new click)."""
    objs = []
    try:
        objs = (event.selection or {}).get("objects", {}).get(layer_id, []) if event is not None else []
    except AttributeError:
        objs = []
    memo = st.session_state.setdefault("_opened", {})
    if not objs:
        memo.pop(key, None)
        return
    value = objs[0].get(field)
    if value and memo.get(key) != value:
        memo[key] = value
        dialog(value)


@st.dialog("Project details", width="large")
def project_dialog(ccsj: str):
    data = ui.load()
    proj = data["txdot_projects"]
    rows = proj[proj["ccsj"] == ccsj] if not proj.empty else proj
    let = data["txdot_let_projects"]
    let_rows = let[let["ccsj"] == ccsj] if not let.empty else let
    rel = data["project_relevance"]
    rel_row = rel[rel["ccsj"] == ccsj].head(1)
    p = rows.iloc[0] if not rows.empty else (let_rows.iloc[0] if not let_rows.empty else None)
    if p is None:
        st.info("Project not found.")
        return
    name = p.get("project_name") or ccsj
    st.header(name)
    desc = p.get("description") if isinstance(p.get("description"), str) else ""
    if desc:
        st.markdown(desc)
    m = st.columns(4)
    m[0].metric("County", p.get("county") or "—")
    when = p.get("actual_let_date") if isinstance(p.get("actual_let_date"), str) else p.get("estimated_let_date")
    m[1].metric("Let date" if isinstance(p.get("actual_let_date"), str) else "Est. letting", str(when or "—")[:10])
    m[2].metric("Est. cost", ui.money(p.get("estimated_cost") if "estimated_cost" in p else p.get("engineer_estimate")))
    wd = p.get("working_days")
    m[3].metric("Working days", f"{int(wd):,}" if pd.notna(wd) and wd else "—")
    facts = [x for x in [p.get("type_of_work"), p.get("highway"), p.get("city"), p.get("status")] if isinstance(x, str) and x]
    if facts:
        st.caption(" · ".join(facts))
    if not rel_row.empty and isinstance(rel_row.iloc[0]["reasons"], str) and rel_row.iloc[0]["reasons"]:
        st.markdown(f"**Why a compact loader may fit** {ui.label('inference')}")
        for r in rel_row.iloc[0]["reasons"].split("; "):
            st.markdown(f"- {r}")
    url = p.get("source_url") if isinstance(p.get("source_url"), str) else None
    if url:
        page, record = ui.readable_source(url)
        st.markdown(f"[Open the TxDOT dataset]({page})" + (f" and search for {record}" if record else ""))

    bids = data["txdot_bids"]
    b = bids[bids["ccsj"] == ccsj].sort_values("rank") if not bids.empty else bids
    ph = data.get("txdot_planholders", pd.DataFrame())
    h = ph[ph["ccsj"] == ccsj] if not ph.empty else ph
    people = pd.concat([
        b.assign(role=[ui.bid_label(x, data.get("txdot_results", pd.DataFrame())) for _, x in b.iterrows()])[["company_key", "vendor_name", "role", "bid_amount"]] if not b.empty else pd.DataFrame(),
        h.assign(role="Holds plans (bidding now)", bid_amount=None)[["company_key", "vendor_name", "role", "bid_amount"]] if not h.empty else pd.DataFrame(),
    ], ignore_index=True)
    st.markdown(f"**Companies on this project** {ui.label('fact')}")
    if people.empty:
        st.caption("No companies are named yet. Bidders appear once TxDOT advertises the project for bids.")
        return
    people = people.drop_duplicates("company_key").join(
        data["companies"].set_index("company_key")[["sales_score", "rental_score"]], on="company_key")
    people = people.rename(columns={"vendor_name": "name", "bid_amount": "amount"}).reset_index(drop=True)
    st.caption("Click a company name to see its profile here.")
    ev2 = st.dataframe(people[["name", "role", "amount", "sales_score"]], hide_index=True, width="stretch",
                       column_config={"name": st.column_config.TextColumn("Company", width="medium"),
                                      "role": st.column_config.TextColumn("Record", width="medium"),
                                      "amount": st.column_config.NumberColumn("Bid", format="$%,.0f", width="small"),
                                      "sales_score": COL["sales_score"]},
                       on_select="rerun", selection_mode=PICK_MODE, key=f"dlg_people_{ccsj}")
    r2 = selected_row(ev2)
    if r2 is not None:
        st.divider()
        company_detail(data, people.iloc[r2]["company_key"])


def _permitted_sites(data, counties):
    st.markdown(f"{ui.label('fact')} Sites granted a TCEQ permit in the last 2 years, with the company that holds it. "
                "New wastewater plants usually mean a new subdivision; industrial permits mean a new or expanding yard or plant.")
    ww = data.get("tceq_wastewater", pd.DataFrame())
    ind = data.get("tceq_industrial", pd.DataFrame())
    parts = []
    if not ww.empty:
        parts.append(ww.rename(columns={"permittee": "name"}).assign(kind="New wastewater plant"))
    if not ind.empty:
        parts.append(ind.rename(columns={"operator": "name"}).assign(kind="New industrial facility"))
    if not parts:
        st.info("No permitted-site data yet. It appears after the next daily update.")
        return
    sites = pd.concat(parts, ignore_index=True)
    sites = sites[sites["county"].isin(counties)]
    sites = sites.join(data["companies"].set_index("company_key")[["sales_score", "rental_score"]], on="company_key")
    sites["date"] = sites["permit_start"].str[:10]
    sites = sites.sort_values("date", ascending=False).reset_index(drop=True)
    mapped = sites.dropna(subset=["latitude", "longitude"])
    if not mapped.empty:
        pts = mapped.assign(color=mapped["kind"].map({"New wastewater plant": FIT_COLORS["High"],
                                                      "New industrial facility": FIT_COLORS["Medium"]}))[
            ["longitude", "latitude", "company_key", "name", "site_name", "date", "kind", "color"]]
        st.caption("● orange = new wastewater plant · ● light orange = new industrial facility · "
                   "click a point or a company name for the profile")
        sev = map_chart(pts, "sites", "<b>{name}</b><br/>{site_name}<br/>{kind} · {date}", "sites_map")
        open_from_map(sev, "sites", "company_key", "sites_map", company_dialog)
    cfg = {"site_name": st.column_config.TextColumn("Site", width="medium"),
           "kind": st.column_config.TextColumn("Permit", width="medium")}
    event = st.dataframe(sites[["date", "name", "site_name", "kind", "sales_score"]], hide_index=True, width="stretch",
                         height=380, column_config={**{c: COL[c] for c in ["date", "sales_score"]},
                                                    "name": st.column_config.TextColumn("Company", width="medium"), **cfg},
                         on_select="rerun", selection_mode=PICK_MODE, key="sites")
    open_company(sites, event, "sites")
    disclaimer()


def _houston_permits(data, counties):
    sp = data.get("site_permits", pd.DataFrame())
    st.markdown(f"{ui.label('fact')} City of Houston weekly permits for site work, new construction and demolition. "
                "**The city does not publish contractor names**, so use the address to investigate who is on site. "
                "County is matched from the ZIP code.")
    if sp.empty:
        st.info("No Houston permit data yet. It appears after the next daily update.")
        return
    sp = sp[sp["county"].isin(counties)].sort_values("permit_date", ascending=False)
    cfg = {"permit_date": st.column_config.TextColumn("Date", width="small"),
           "address": st.column_config.TextColumn("Address", width="medium"),
           "comments": st.column_config.TextColumn("Work described", width="large"),
           "zip": st.column_config.TextColumn("ZIP", width="small"),
           "permit_type": st.column_config.TextColumn("Type", width="small")}
    st.markdown(f"**{len(sp):,} permits** · latest week published: {sp['permit_date'].max() if not sp.empty else '—'}")
    st.dataframe(sp[["permit_date", "address", "zip", "permit_type", "comments"]], hide_index=True, width="stretch",
                 height=480, column_config=cfg)
    disclaimer()


# =============================================================================
def page_data():
    data = ui.load()
    st.title("Data")
    runs = data.get("source_runs", pd.DataFrame()) if data else pd.DataFrame()

    st.subheader("Source status")
    rows = []
    for key, s in settings.SOURCES.items():
        r = runs[runs["source"] == key] if not runs.empty else runs
        ok = r[r["status"] == "ok"] if not r.empty else r
        last = r.sort_values("run_at").iloc[-1] if not r.empty else None
        rows.append({
            "Source": s["name"],
            "Last good update": (ok["run_at"].max()[:16] + " UTC") if not ok.empty else "never",
            "Status": "OK" if last is not None and last["status"] == "ok" else
                      (f"FAILED — {last['message']}" if last is not None else "Not run yet"),
            "Rows": int(ok.sort_values("run_at").iloc[-1]["rows"]) if not ok.empty else 0,
            "Link": s["page"],
        })
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch",
                 column_config={"Source": st.column_config.TextColumn(width="large"),
                                "Status": st.column_config.TextColumn(width="medium"),
                                "Link": st.column_config.LinkColumn(display_text="Open", width="small")})
    with st.expander("What each source provides"):
        for s in settings.SOURCES.values():
            st.markdown(f"- **{s['name']}** ({s['agency']}): {s['what']}")

    st.subheader("How it works")
    st.markdown(f"""
- **Collection.** Every morning an automated job downloads the sources above for these {len(settings.COUNTIES)} counties:
  {", ".join(settings.COUNTIES)}. If a source fails, the others still update and its last good data is kept.
- **History.** Records are never deleted when they drop out of a source, so company histories grow over time.
- **Companies.** Names are cleaned (punctuation and endings like "LLC" removed) and merged only when the cleaned names
  match **exactly**, so different businesses are never merged on a guess.
- **Counties.** A company is listed in a county when it bid on, won, holds plans for, or holds a permit for work there,
  or has a registered location there. The issuing agency and the county where the work happens are kept separate.
- **Loader fit** {ui.label('inference')}. Bid items (e.g. *Excavation*, *Embankment*, *Riprap*, *Sodding*), project
  descriptions, permit types and registered trades are matched against rules for work where skid-steers and compact
  track loaders are commonly used. Companies whose names point to specialty trades (traffic control, signs, electrical,
  steel) are capped at Low, because they bid on earthwork projects without doing the earthwork.
- **Scores** {ui.label('inference')}. Separate 0–100 sales and rental scores. Activity (wins, bids, recency, counties) counts
  fully only for High loader fit and is scaled down otherwise. Every point is explained on the company profile.
  Weights are in `dirt/settings.py`.
""")
    st.subheader("Privacy")
    st.markdown("Only business information is shown. For businesses registered to an individual owner, only a business "
                "name that differs from the owner's name is kept; the owner's name, taxpayer number and street address "
                "are never stored.")
    st.markdown("**Addresses and phones** come only from public state records: the sales tax permit's business "
                "location, the franchise tax mailing address, and the state vendor list (CMBL/HUB). "
                + ("Phones and vendor-list addresses are shown only for registered companies (LLC, Inc., LP, Ltd.), "
                   "because sole owners often list a personal cell phone or home address. "
                   if settings.CONTACTS_FOR_REGISTERED_COMPANIES_ONLY else "")
                + "Contact person names, emails and owner details in those files are never stored.")
    st.subheader("Known limitations")
    st.markdown("""
- TxDOT data names **prime bidders**, not their subcontractors.
- Business registrations show a company **exists** in a trade, not that it is active or growing.
- Houston permits list addresses only, no companies. Other city and county permits are not included yet.
- **Low bidder** means no award decision is published yet. It changes to **awarded** or **rejected** once TxDOT's award lists or contract records show it. Only confirmed awards count as wins. Some maintenance contracts never appear in those records, so they stay as low bidder.
- Nothing here reveals a company's existing equipment, fleet size or purchase plans.
""")
    disclaimer()


# =============================================================================
pages = [
    st.Page(page_overview, title="Overview", default=True),
    st.Page(page_county, title="Leads by County", url_path="leads-by-county"),
    st.Page(page_leads, title="Leads Search", url_path="leads-search"),
    st.Page(page_companies, title="Companies", url_path="companies"),
    st.Page(page_projects, title="Projects Map", url_path="projects-map"),
    st.Page(page_data, title="Data", url_path="data"),
]
if __name__ == "__main__":  # lets tests import the page functions without running navigation
    st.navigation(pages).run()
    with st.sidebar:  # placed after the page runs so it sits at the bottom of the sidebar
        st.caption("Built by Cody Cantrell")
