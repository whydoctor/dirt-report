"""Turn the source tables into companies, evidence and scored leads.

Output tables:
  project_relevance  - loader relevance + reasons for every TxDOT project
  txdot_results      - TxDOT decision (awarded/rejected/deferred) per project letting
  evidence           - one row per public record linked to a company
  companies          - one row per company with facts, scores and explanations
  company_counties   - which counties each company is documented in, and why
"""
from __future__ import annotations

import re
from datetime import date, timedelta

import pandas as pd

from . import db, relevance, settings


def _days_ago(d: str | None, today: date) -> int | None:
    if not d:
        return None
    try:
        return (today - date.fromisoformat(str(d)[:10])).days
    except ValueError:
        return None


def _current(df: pd.DataFrame, con, source: str) -> pd.DataFrame:
    """Keep only rows seen in the latest successful run of a source."""
    if df.empty or "last_seen" not in df:
        return df
    row = con.execute(
        "SELECT MAX(substr(run_at,1,10)) FROM source_runs WHERE source=? AND status='ok'", (source,)
    ).fetchone()
    if not row or not row[0]:
        return df
    return df[df["last_seen"] >= row[0]]


# ---------------------------------------------------------------------------
def project_relevance(let_projects, items, upcoming) -> pd.DataFrame:
    rows = []
    item_map = items.groupby("ccsj")["item"].apply(list).to_dict() if not items.empty else {}
    for _, p in let_projects.iterrows():
        texts = item_map.get(p["ccsj"]) or [p.get("description"), p.get("classification")]
        level, reasons = relevance.classify_many(texts)
        if level > relevance.MATERIALS_ONLY_LEVEL and any(
                relevance.is_materials_only(p.get(f)) for f in ("project_name", "description", "classification")):
            level = relevance.MATERIALS_ONLY_LEVEL
            reasons = [f"{r} ({relevance.MATERIALS_ONLY_NOTE})" for r in reasons]
        basis = "bid items" if p["ccsj"] in item_map else "project description"
        rows.append({"ccsj": p["ccsj"], "relevance": level,
                     "reasons": "; ".join(reasons), "basis": basis})
    seen = {r["ccsj"] for r in rows}
    for _, p in upcoming.iterrows():
        if p.get("ccsj") in seen or not p.get("ccsj"):
            continue
        level, reasons = relevance.classify_many([p.get("type_of_work"), p.get("description")])
        rows.append({"ccsj": p["ccsj"], "relevance": level,
                     "reasons": "; ".join(reasons), "basis": "project description"})
        seen.add(p["ccsj"])
    return pd.DataFrame(rows, columns=["ccsj", "relevance", "reasons", "basis"])


def txdot_results(bids: pd.DataFrame, awards: pd.DataFrame, contracts: dict | None = None) -> pd.DataFrame:
    """TxDOT's published decision for each project letting. One row per project and letting date.

    awards     the monthly commission lists (awarded, rejected or deferred)
    contracts  source name -> signed contracts, which confirm awards the lists don't cover

    A project can be let again after a rejection, so a decision only applies to bids opened before it
    and after any earlier letting. The winner is always the contractor TxDOT names, whatever its bid
    rank, even if that name is not among the saved bids.
    """
    cols = ["ccsj", "let_date", "decision", "award_date", "conditional", "company_key", "contractor", "confirmed_by", "source_url"]
    if bids.empty:
        return pd.DataFrame(columns=cols)
    by_project = dict(tuple(awards.sort_values("award_date").groupby("ccsj"))) if not awards.empty else {}
    signed: dict[tuple, dict] = {}
    for source, df in (contracts or {}).items():
        if df.empty:
            continue
        for key, g in df.groupby(["ccsj", "let_date"]):
            if g["company_key"].nunique() == 1:  # two different contractors on one record: don't guess
                signed.setdefault(key, {**g.iloc[0].to_dict(), "confirmed_by": source})

    rows = []
    for ccsj, g in bids.dropna(subset=["let_date"]).groupby("ccsj"):
        lets = sorted(g["let_date"].unique())
        for let, following in zip(lets, lets[1:] + ["9999"]):
            row = None
            if ccsj in by_project:
                a = by_project[ccsj]
                a = a[(a["award_date"] >= let) & (a["award_date"] < following)]
                if not a.empty:
                    a = a.iloc[-1]
                    row = {"decision": a["decision"], "award_date": a["award_date"], "confirmed_by": "txdot_awards",
                           "conditional": int(str(a["conditional"]) in ("1", "1.0", "True")), "source_url": a["source_url"]}
            if (row is None or row["decision"] == "Deferred") and (ccsj, let) in signed:
                a = signed[(ccsj, let)]
                row = {"decision": "Awarded", "award_date": a.get("signed_date"), "confirmed_by": a["confirmed_by"],
                       "conditional": 0, "source_url": a["source_url"]}
            if row is None:
                continue
            if row["decision"] == "Awarded":
                winner = _awarded_bid(g[g["let_date"] == let], a)
                row["company_key"] = winner["company_key"] if winner is not None else a["company_key"]
                row["contractor"] = winner["vendor_name"] if winner is not None else a["contractor"]
            rows.append({"ccsj": ccsj, "let_date": let, **row})
    return pd.DataFrame(rows, columns=cols)


def _awarded_bid(bids: pd.DataFrame, award):
    """The bid that got the contract: same company name, or (names are sometimes cut short) same amount."""
    hit = bids[bids["company_key"] == award["company_key"]]
    if hit.empty and pd.notna(award.get("low_bid")):
        hit = bids[(bids["bid_amount"] - award["low_bid"]).abs() < 0.01]
    return hit.iloc[0] if len(hit) == 1 else None


def award_role(bid, result: dict | None, role: str) -> tuple[str, bool]:
    """(record label, counts as a win) for one TxDOT bid.

    Only an award TxDOT has published counts as a win. Until then a low bid is just a low bid.
    """
    low = bool(bid.get("won"))
    if not result:
        return role, False
    if result["decision"] == "Awarded":  # by name, never by bid rank
        if bid["company_key"] == result["company_key"]:
            return "TxDOT contract awarded", True
        return ("TxDOT low bid (not awarded)" if low else role), False
    if low:
        return f"TxDOT low bid ({result['decision'].lower()})", False
    return role, False


# ---------------------------------------------------------------------------
# Company contact details (address and phone)
# ---------------------------------------------------------------------------
# Source tables and the column holding the company name, for every source that names companies.
NAME_COLUMNS = {
    "txdot_bids": "vendor_name", "txdot_planholders": "vendor_name", "concrete_plants": "operator",
    "tceq_industrial": "operator", "tceq_wastewater": "permittee", "federal_awards": "recipient",
    "houston_plats": "developer",
}


def _taxpayer_from_business_id(business_id) -> str | None:
    """'CPA-32082029243-1' -> '32082029243' (registered companies only)."""
    m = re.match(r"CPA-(\d{11})-", str(business_id or ""))
    return m.group(1) if m else None


def lookup_targets(con) -> dict:
    """Which companies the contact-detail sources should look up.

    keys          every company name key in the data (for phone matching)
    need_address  key -> original names, for companies with project records but no address yet
    taxpayers     Texas taxpayer numbers of registered companies (exact vendor-list matches)
    """
    names_by_key: dict[str, set] = {}
    for table, col in NAME_COLUMNS.items():
        df = db.read(con, table)
        if df.empty or col not in df:
            continue
        for key, name in zip(df["company_key"], df[col]):
            if isinstance(key, str) and key and isinstance(name, str):
                names_by_key.setdefault(key, set()).add(name)
    biz = db.read(con, "businesses")
    have_address, taxpayers, keys = set(), set(), set(names_by_key)
    if not biz.empty:
        ent = biz[biz["is_entity"].astype(str).isin(["1", "True", "true"])]
        for _, b in ent.iterrows():
            keys.update(k for k in (b.get("company_key"), b.get("legal_key")) if isinstance(k, str) and k)
            if isinstance(b.get("address"), str) and b["address"]:
                have_address.update(k for k in (b.get("company_key"), b.get("legal_key")) if isinstance(k, str))
            tp = _taxpayer_from_business_id(b.get("business_id"))
            if tp:
                taxpayers.add(tp)
    franchise = db.read(con, "franchise_tax")
    if not franchise.empty:
        taxpayers.update(franchise["taxpayer_number"].dropna().astype(str))
    return {
        "keys": keys,
        "need_address": {k: v for k, v in names_by_key.items() if k not in have_address},
        "taxpayers": taxpayers,
    }


def _one_line(address, city, state, zip_) -> str | None:
    parts = [str(x).strip() for x in (address, city) if isinstance(x, str) and x.strip()]
    if not parts:
        return None
    tail = " ".join(str(x).strip() for x in (state or "TX", zip_) if isinstance(x, str) and x.strip())
    return ", ".join(parts + ([tail] if tail else [])).upper()


SALES_TAX_LABEL = "Texas sales tax permit (business location)"
FRANCHISE_LABEL = "Texas franchise tax record (mailing address)"
VENDOR_LABEL = "Texas state vendor list (CMBL/HUB)"


def contact_details(businesses, franchise, vendors, canon) -> dict:
    """company_key -> {address, address_source, address_url, phone, phone_source}.

    Address: the sales tax permit's business location first, then the franchise tax
    mailing address, then the state vendor list. Phone: state vendor list only.
    A name match that points to two different companies is skipped (it can't be told apart).
    """
    out: dict[str, dict] = {}

    def put(key, **vals):
        row = out.setdefault(key, {})
        for k, v in vals.items():
            row.setdefault(k, v)

    tp_to_key = {}
    if not businesses.empty:
        ent = businesses[businesses["is_entity"].astype(str).isin(["1", "True", "true"])]
        for _, b in ent.iterrows():
            tp = _taxpayer_from_business_id(b.get("business_id"))
            if tp:
                tp_to_key.setdefault(tp, b["company_key"])
            line = _one_line(b.get("address"), b.get("city"), "TX", str(b.get("zip") or "")[:5])
            if line:
                put(b["company_key"], address=line, address_source=SALES_TAX_LABEL, address_url=b.get("source_url"))
    if not franchise.empty:
        franchise = franchise.assign(key=franchise["company_key"].map(canon))
        for key, g in franchise.groupby("key"):
            if g["taxpayer_number"].nunique() != 1:
                continue  # two registered companies with the same name: don't guess
            r = g.iloc[0]
            tp_to_key.setdefault(str(r["taxpayer_number"]), key)
            line = _one_line(r.get("address"), r.get("city"), r.get("state"), r.get("zip"))
            if line:
                put(key, address=line, address_source=FRANCHISE_LABEL, address_url=r.get("source_url"))
    if not vendors.empty:
        v = vendors.copy()
        by_tp = v["taxpayer_number"].astype(str).map(tp_to_key)
        v["key"] = by_tp.where(by_tp.notna(), v["company_key"].map(canon))
        v["exact"] = by_tp.notna()
        for key, g in v.groupby("key"):
            g = g[g["exact"]] if g["exact"].any() else g
            phones = g["phone"].dropna().unique()
            if len(phones) == 1:
                put(key, phone=phones[0], phone_source=VENDOR_LABEL)
            places = g.dropna(subset=["address"]).drop_duplicates(subset=["address", "city"])
            if len(places) == 1:
                r = places.iloc[0]
                line = _one_line(r.get("address"), r.get("city"), r.get("state"), r.get("zip"))
                if line:
                    put(key, address=line, address_source=VENDOR_LABEL, address_url=r.get("source_url"))
    return out


# ---------------------------------------------------------------------------
def build(con, today: date | None = None) -> dict:
    today = today or date.today()
    cutoff_24m = (today - timedelta(days=730)).isoformat()

    bids = db.read(con, "txdot_bids")
    let_projects = db.read(con, "txdot_let_projects")
    results = txdot_results(bids, db.read(con, "txdot_awards"), {t: db.read(con, t) for t in ("txdot_recap", "txdot_bonding")})
    db.write(con, "txdot_results", results)
    items = db.read(con, "txdot_bid_items")
    upcoming = db.read(con, "txdot_projects")
    planholders = _current(db.read(con, "txdot_planholders"), con, "txdot_planholders")
    businesses = _current(db.read(con, "businesses"), con, "comptroller")
    plants = _current(db.read(con, "concrete_plants"), con, "tceq_concrete")
    industrial = db.read(con, "tceq_industrial")
    wastewater = db.read(con, "tceq_wastewater")
    federal = db.read(con, "federal_awards")
    plats = db.read(con, "houston_plats")
    franchise = _current(db.read(con, "franchise_tax"), con, "franchise_tax")
    vendors = _current(db.read(con, "state_vendors"), con, "state_vendors")
    site_permits(con, db.read(con, "houston_permits"), businesses)

    prel = project_relevance(let_projects, items, upcoming)
    db.write(con, "project_relevance", prel)
    rel_map = prel.set_index("ccsj")[["relevance", "reasons"]].to_dict("index") if not prel.empty else {}
    proj_map = let_projects.set_index("ccsj").to_dict("index") if not let_projects.empty else {}

    # --- link names across sources: a business's legal name -> its DBA key ---
    alias = {}
    if not businesses.empty:
        for _, b in businesses.iterrows():
            if b.get("legal_key") and b["legal_key"] != b["company_key"]:
                alias.setdefault(b["legal_key"], b["company_key"])

    def canon(key):
        return alias.get(key, key)

    result_map = results.set_index(["ccsj", "let_date"]).to_dict("index") if not results.empty else {}

    # --- evidence ---------------------------------------------------------
    ev = []
    if not bids.empty:
        for _, b in bids.iterrows():
            p = proj_map.get(b["ccsj"], {})
            r = rel_map.get(b["ccsj"], {"relevance": 0, "reasons": ""})
            rank = b.get("rank")
            role = "TxDOT low bidder" if b.get("won") else (
                f"TxDOT bid (rank {int(rank)})" if pd.notna(rank) and rank not in (0, 901) else "TxDOT bid")
            role, won = award_role(b, result_map.get((b["ccsj"], b.get("let_date"))), role)
            ev.append({
                "company_key": canon(b["company_key"]), "name": b["vendor_name"],
                "source": "txdot_bids", "role": role, "date": b.get("let_date"),
                "county": b["county"],
                "detail": f"{p.get('project_name') or ''} — {p.get('description') or ''}".strip(" —"),
                "amount": b.get("bid_amount"), "relevance": r["relevance"],
                "relevance_reasons": r["reasons"], "ccsj": b["ccsj"],
                "working_days": p.get("working_days"), "won": won,
                "url": b.get("source_url"),
            })
    if not planholders.empty:
        for _, h in planholders.iterrows():
            r = rel_map.get(h["ccsj"], {"relevance": 0, "reasons": ""})
            ev.append({
                "company_key": canon(h["company_key"]), "name": h["vendor_name"],
                "source": "txdot_planholders", "role": "Bidding now (TxDOT)",
                "date": h.get("bids_due"), "county": h["county"],
                "detail": f"Project {h['ccsj']} — bids due {h.get('bids_due')}",
                "amount": None, "relevance": r["relevance"], "relevance_reasons": r["reasons"],
                "ccsj": h["ccsj"], "working_days": None, "won": False, "url": h.get("source_url"),
            })
    if not businesses.empty:
        for _, b in businesses.iterrows():
            lvl, why = relevance.classify_naics(b.get("naics"))
            ev.append({
                "company_key": b["company_key"], "name": b["name"],
                "source": "comptroller", "role": "Business registered",
                "date": b.get("permit_date"), "county": b["county"],
                "detail": f"{b.get('trade')} — {b.get('city') or ''}, permit issued {b.get('permit_date')}",
                "amount": None, "relevance": lvl, "relevance_reasons": why or "",
                "ccsj": None, "working_days": None, "won": False, "url": b.get("source_url"),
            })
    if not plants.empty:
        for _, c in plants.iterrows():
            ev.append({
                "company_key": canon(c["company_key"]), "name": c["operator"],
                "source": "tceq_concrete", "role": "Concrete plant",
                "date": c.get("permit_start"), "county": c["county"],
                "detail": f"{c.get('site_name')} — {c.get('city') or ''}",
                "amount": None, "relevance": 2,
                "relevance_reasons": "concrete plant: loaders feed aggregate bins and clean up daily",
                "ccsj": None, "working_days": None, "won": False, "url": c.get("source_url"),
            })
    if not industrial.empty:
        for _, r in industrial.iterrows():
            lvl, why = industrial_relevance(f"{r.get('operator')} {r.get('site_name')}")
            ev.append({
                "company_key": canon(r["company_key"]), "name": r["operator"],
                "source": "tceq_industrial", "role": "New industrial permit",
                "date": r.get("permit_start"), "county": r["county"],
                "detail": f"{r.get('site_name')} — {r.get('city') or ''}",
                "amount": None, "relevance": lvl, "relevance_reasons": why,
                "ccsj": None, "working_days": None, "won": False, "url": r.get("source_url"),
            })
    if not wastewater.empty:
        for _, r in wastewater.iterrows():
            ev.append({
                "company_key": canon(r["company_key"]), "name": r["permittee"],
                "source": "tceq_wastewater", "role": "New wastewater permit",
                "date": r.get("permit_start"), "county": r["county"],
                "detail": f"{r.get('site_name')} — {r.get('city') or ''}".strip(" —"),
                "amount": None, "relevance": 2,
                "relevance_reasons": "new wastewater plant: usually a new subdivision or development with site work",
                "ccsj": None, "working_days": None, "won": False, "url": r.get("source_url"),
            })
    if not federal.empty:
        for _, r in federal.iterrows():
            lvl, why = relevance.classify_naics(r.get("naics"))
            lvl2, why2 = relevance.classify_many([r.get("description")])
            if lvl2 > lvl:
                lvl, why = lvl2, "; ".join(why2)
            if not lvl and str(r.get("naics") or "").startswith("23"):
                lvl, why = 1, f"federal construction contract (NAICS {r.get('naics')})"
            ev.append({
                "company_key": canon(r["company_key"]), "name": r["recipient"],
                "source": "usaspending", "role": "Federal contract",
                "date": r.get("start_date"), "county": r["county"],
                "detail": f"{r.get('agency') or ''} — {r.get('description') or ''}".strip(" —")[:200],
                "amount": r.get("amount"), "relevance": lvl or 0, "relevance_reasons": why or "",
                "ccsj": None, "working_days": None, "won": True, "url": r.get("source_url"),
            })
    if not plats.empty:
        for _, r in plats.iterrows():
            lvl, why = plat_relevance(r)
            by = f" (prepared by {r['prepared_by']})" if isinstance(r.get("prepared_by"), str) and r["prepared_by"] else ""
            ev.append({
                "company_key": canon(r["company_key"]), "name": r["developer"],
                "source": "houston_plats", "role": "New subdivision plat",
                "date": r.get("submitted") or r.get("pc_date"), "county": r["county"],
                "detail": f"{r['subdivision']} — {int(r.get('lots') or 0)} lots, {float(r.get('acres') or 0):,.1f} ac, "
                          f"{r.get('land_use') or ''}{by}",
                "amount": None, "relevance": lvl, "relevance_reasons": why,
                "ccsj": None, "working_days": None, "won": False,
                "url": r.get("plat_pdf") if isinstance(r.get("plat_pdf"), str) and r["plat_pdf"] else r.get("source_url"),
            })
    evidence = pd.DataFrame(ev)
    if evidence.empty:
        for t in ("evidence", "companies", "company_counties"):
            db.write(con, t, pd.DataFrame())
        return {"companies": 0, "evidence": 0}
    evidence = evidence[evidence["company_key"].astype(bool)]
    db.write(con, "evidence", evidence)

    # --- counties ---------------------------------------------------------
    basis = evidence["source"].map({
        "txdot_bids": "TxDOT project location", "txdot_planholders": "TxDOT project location",
        "comptroller": "business location", "tceq_concrete": "plant location",
        "tceq_industrial": "facility location", "tceq_wastewater": "plant location",
        "usaspending": "federal contract location", "houston_plats": "subdivision location"})
    cc = evidence.assign(basis=basis)[["company_key", "county", "basis"]].drop_duplicates()
    db.write(con, "company_counties", cc)

    # --- companies --------------------------------------------------------
    biz_by_key = businesses.groupby("company_key") if not businesses.empty else None
    contacts = contact_details(businesses, franchise, vendors, canon)
    companies = []
    for key, g in evidence.groupby("company_key"):
        companies.append(_company_row(key, g, biz_by_key, today, cutoff_24m, contacts.get(key, {})))
    comp = pd.DataFrame(companies).sort_values("sales_score", ascending=False)
    db.write(con, "companies", comp)
    return {"companies": len(comp), "evidence": len(evidence)}


# ---------------------------------------------------------------------------
def _company_row(key, g, biz_by_key, today, cutoff_24m, contact=None) -> dict:
    contact = contact or {}
    bids = g[(g["source"] == "txdot_bids") & (g["date"].fillna("") >= cutoff_24m)]
    wins = bids[bids["won"]]
    plans = g[(g["source"] == "txdot_planholders") & (g["date"].fillna("") >= today.isoformat())]
    biz = biz_by_key.get_group(key) if biz_by_key is not None and key in biz_by_key.groups else pd.DataFrame()
    plant = g[g["source"] == "tceq_concrete"]
    fed = g[(g["source"] == "usaspending") & (g["date"].fillna("") >= cutoff_24m)]
    permits = g[g["source"].isin(["tceq_industrial", "tceq_wastewater", "houston_plats"])]
    recent_permits = permits[permits["date"].map(lambda d: (_days_ago(d, today) or 9999) <= 365).astype(bool)]

    name = g["name"].mode().iloc[0]
    if not biz.empty:
        name = biz["name"].iloc[0]
    rel_rows = g[g["relevance"] > 0]
    rel = int(rel_rows["relevance"].max()) if not rel_rows.empty else 0
    reasons = []
    if rel > 1 and re.search(settings.SPECIALTY_NAME_PATTERN, str(name).upper()):
        rel = 1
        reasons.append("company name suggests a specialty trade (e.g. traffic control, signs, electrical, steel) "
                       "that bids on earthwork projects without doing the earthwork, so loader fit is judged low")
    for txt in rel_rows.sort_values("relevance", ascending=False)["relevance_reasons"]:
        for part in str(txt).split("; "):
            if part and part not in reasons:
                reasons.append(part)
    newest_permit = biz["permit_date"].max() if not biz.empty else None
    permit_age = _days_ago(newest_permit, today)
    # bidding on an open letting counts as activity today
    dated = g[g["source"] != "comptroller"]["date"].dropna().map(lambda d: min(str(d), today.isoformat()))
    last_activity = dated.max() if not dated.empty else None
    recent_mask = wins["date"].map(lambda d: (_days_ago(d, today) or 9999) <= 180).astype(bool)
    recent_wins = wins.loc[recent_mask]
    short_recent = recent_wins.loc[recent_wins["working_days"].astype(float).fillna(9999) <= 120]

    f = {
        "wins": len(wins) + len(fed), "bids": len(bids), "relevance": rel,
        "recent_permits": len(recent_permits),
        "last_activity": last_activity, "counties": g["county"].nunique(),
        "permit_age": permit_age, "plant": not plant.empty,
        "recent_wins": len(recent_wins), "short_recent_wins": len(short_recent),
        "bidding_now": len(plans),
    }
    sales, sales_why = score_sales(f, today)
    rental, rental_why = score_rental(f)

    entity = biz[biz["is_entity"].astype(str).isin(["1", "True", "true"])] if not biz.empty and "is_entity" in biz else pd.DataFrame()
    documented = bool(g["source"].isin(["txdot_bids", "txdot_planholders", "tceq_concrete", "tceq_industrial",
                                         "tceq_wastewater", "usaspending", "houston_plats"]).any())
    if documented:
        lead_type = "Project activity"
    elif permit_age is not None and permit_age <= settings.NEW_BUSINESS_DAYS:
        lead_type = "New business"
    else:
        lead_type = "Business listing"

    return {
        "company_key": key,
        "name": name,
        "lead_type": lead_type,
        "trade": "; ".join(sorted(set(biz["trade"]))) if not biz.empty else None,
        "city": entity["city"].iloc[0] if not entity.empty else (biz["city"].iloc[0] if not biz.empty else None),
        "address": contact.get("address"),
        "address_source": contact.get("address_source"),
        "address_url": contact.get("address_url"),
        "phone": contact.get("phone"),
        "phone_source": contact.get("phone_source"),
        "counties": ", ".join(sorted(g["county"].unique())),
        "county_count": f["counties"],
        "sources": ", ".join(sorted(g["source"].unique())),
        "txdot_wins_24m": len(wins),
        "txdot_bids_24m": f["bids"],
        "txdot_won_value_24m": float(wins["amount"].fillna(0).sum()) if not wins.empty else 0.0,
        "bidding_now": f["bidding_now"],
        "federal_awards_24m": len(fed),
        "federal_value_24m": float(fed["amount"].fillna(0).sum()) if not fed.empty else 0.0,
        "recent_permits": len(recent_permits),
        "concrete_plants": len(plant),
        "permit_date": newest_permit,
        "last_activity": last_activity,
        "relevance": rel,
        "relevance_level": relevance.LEVEL_NAMES[rel],
        "relevance_reasons": " | ".join(reasons[:6]),
        "sales_score": sales,
        "sales_reasons": " | ".join(sales_why),
        "rental_score": rental,
        "rental_reasons": " | ".join(rental_why),
        "evidence_count": len(g),
    }


def _pts(p: float) -> str:
    return f"+{p:.0f}" if p >= 1 else f"+{p:.1f}"


# Activity only counts fully when the work is loader work: a traffic-control firm with
# 20 wins should not outrank a landscaper with 3.
RELEVANCE_FACTOR = {3: 1.0, 2: 0.75, 1: 0.35, 0: 0.15}


def score_sales(f: dict, today: date) -> tuple[int, list[str]]:
    w, pts, why = settings.SALES_WEIGHTS, 0.0, []
    k = RELEVANCE_FACTOR[f["relevance"]]
    note = "" if k == 1 else f" (×{k} for {relevance.LEVEL_NAMES[f['relevance']].lower()} loader relevance)"
    if f["wins"]:
        p = w["wins"] * min(f["wins"], 10) / 10 * k
        pts += p; why.append(f"{_pts(p)} won {f['wins']} public contract(s) (TxDOT/federal) in 24 months{note}")
    if f["bids"]:
        p = w["bids"] * min(f["bids"], 20) / 20 * k
        pts += p; why.append(f"{_pts(p)} submitted {f['bids']} TxDOT bid(s){note}")
    if f["relevance"]:
        p = w["relevance"] * f["relevance"] / 3
        pts += p; why.append(f"{_pts(p)} {relevance.LEVEL_NAMES[f['relevance']].lower()} loader relevance")
    age = _days_ago(f["last_activity"], today)
    if age is not None:
        p = w["recency"] * (1 if age <= 90 else 0.66 if age <= 365 else 0.33 if age <= 730 else 0) * k
        if p:
            pts += p; why.append(f"{_pts(p)} activity {age} days ago{note}")
    if f["counties"] > 1:
        p = w["multi_county"] * min(f["counties"], 4) / 4 * k
        pts += p; why.append(f"{_pts(p)} active in {f['counties']} counties{note}")
    if f["permit_age"] is not None and f["permit_age"] <= settings.NEW_BUSINESS_DAYS:
        pts += w["new_business"]; why.append(f"+{w['new_business']} new business (permit {f['permit_age']} days ago)")
    if f["plant"]:
        pts += w["concrete_plant"]; why.append(f"+{w['concrete_plant']} operates a concrete plant")
    if f.get("recent_permits"):
        pts += w["recent_permit"]; why.append(f"+{w['recent_permit']} new permit or subdivision plat in the last 12 months")
    return int(round(min(pts, 100))), why


def score_rental(f: dict) -> tuple[int, list[str]]:
    w, pts, why = settings.RENTAL_WEIGHTS, 0.0, []
    k = RELEVANCE_FACTOR[f["relevance"]]
    note = "" if k == 1 else f" (×{k} for {relevance.LEVEL_NAMES[f['relevance']].lower()} loader relevance)"
    if f["short_recent_wins"]:
        p = w["recent_short_win"] * k
        pts += p; why.append(f"{_pts(p)} won a short job (≤120 working days) in the last 180 days{note}")
    elif f["recent_wins"]:
        p = w["recent_win"] * k
        pts += p; why.append(f"{_pts(p)} won a job in the last 180 days{note}")
    if 1 <= f["wins"] <= 2:
        p = w["few_wins"] * k
        pts += p; why.append(f"{_pts(p)} only {f['wins']} win(s): one-off work suits renting{note}")
    if f["relevance"]:
        p = w["relevance"] * f["relevance"] / 3
        pts += p; why.append(f"{_pts(p)} {relevance.LEVEL_NAMES[f['relevance']].lower()} loader relevance")
    if f["permit_age"] is not None and f["permit_age"] <= 180:
        pts += w["very_new_business"]; why.append(f"+{w['very_new_business']} very new business (may rent before buying)")
    if f["bidding_now"]:
        pts += w["bidding_now"]; why.append(f"+{w['bidding_now']} bidding on an open TxDOT letting now")
    if f.get("recent_permits"):
        pts += w["recent_permit"]; why.append(f"+{w['recent_permit']} new permitted site in the last 12 months (equipment needed for a set period)")
    return int(round(min(pts, 100))), why


INDUSTRIAL_LOADER = re.compile(
    r"MULCH|COMPOST|LIVING EARTH|SOIL|LANDSCAP|NURSERY|RECYCL|SCRAP|METAL|AGGREGATE|SAND|GRAVEL|"
    r"MATERIAL|CONCRETE|LANDFILL|WASTE|DEMOLI|CONSTRUCTION|YARD|TRANSFER|LUMBER|PALLET|FEED|GRAIN")


def industrial_relevance(text: str) -> tuple[int, str]:
    if INDUSTRIAL_LOADER.search(str(text).upper()):
        return 2, "new industrial site in a materials-handling business (yard, recycling, mulch, aggregate, construction)"
    return 1, "new industrial facility (loader use possible for yard and material handling)"


def site_permits(con, permits: pd.DataFrame, businesses: pd.DataFrame) -> None:
    """Houston permits have no company names; give each a county using ZIP codes.

    A ZIP's county is the county most businesses in that ZIP are registered in
    (from Comptroller records). Unknown ZIPs default to Harris and are flagged.
    """
    if permits.empty:
        db.write(con, "site_permits", pd.DataFrame())
        return
    zmap = {}
    if not businesses.empty and "zip" in businesses:
        b = businesses.dropna(subset=["zip"]).assign(zip=lambda d: d["zip"].astype(str).str[:5])
        zmap = b.groupby("zip")["county"].agg(lambda s: s.mode().iloc[0]).to_dict()
    out = permits.copy()
    out["zip"] = out["zip"].astype(str).str[:5]
    out["county"] = out["zip"].map(zmap).fillna("Harris")
    out["county_basis"] = out["zip"].map(lambda z: "ZIP code" if z in zmap else "assumed Harris (ZIP not matched)")
    lv = out["comments"].map(lambda c: relevance.classify_many([c]))
    out["relevance"] = [x[0] for x in lv]
    out["reasons"] = ["; ".join(x[1]) for x in lv]
    demo = out["permit_type"].str.lower().str.startswith("demol")
    out.loc[demo & (out["relevance"] < 3), "relevance"] = 3
    out.loc[demo & (out["reasons"] == ""), "reasons"] = "demolition / material removal"
    sitework = out["comments"].str.contains(r"SITE ?WORK|SITEWRK|STWRK|DETENTION", case=False, regex=True)
    out.loc[sitework, "relevance"] = 3
    out.loc[sitework & (out["reasons"] == ""), "reasons"] = "site work"
    out.loc[out["relevance"] == 0, "relevance"] = 2
    out.loc[out["reasons"] == "", "reasons"] = "new construction (site work likely)"
    db.write(con, "site_permits", out)


def plat_relevance(r) -> tuple[int, str]:
    lots, acres = int(r.get("lots") or 0), float(r.get("acres") or 0)
    if lots >= 20 or acres >= 5:
        return 3, f"new subdivision ({lots} lots, {acres:,.1f} acres): clearing, grading, utilities and paving ahead"
    if "(GP)" in str(r.get("app_type")) or lots >= 2:
        return 2, f"new subdivision or replat ({lots} lots, {acres:,.1f} acres): site work likely"
    return 1, f"small plat ({acres:,.1f} acres): limited site work"
