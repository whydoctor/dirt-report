"""Tests for the Dirt Report pipeline.

The fixture files in tests/fixtures/ are REAL records copied from data.texas.gov
on 2026-12-16. They are used here only to check that parsing, privacy rules,
relevance and scoring behave correctly; they are never shown in the app.
The one synthetic record below (an individual sole owner) is clearly marked.
"""
import json
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from dirt import build, collectors, db, names, relevance, settings

FIX = Path(__file__).parent / "fixtures"


def load(name):
    return json.loads((FIX / name).read_text())


# SYNTHETIC USAspending response (not real data): my build environment cannot reach
# api.usaspending.gov, so this follows the documented response shape for
# /api/v2/search/spending_by_award/. The first live GitHub run verifies the real format.
FAKE_USASPENDING = {
    "results": [{"internal_id": 1, "Award ID": "TEST-AWARD-1", "Recipient Name": "JACKSON EXCAVATION, LLC",
                 "Award Amount": 250000.0, "Description": "DRAINAGE DITCH EXCAVATION AND RIPRAP",
                 "Start Date": "2026-10-01", "End Date": "2027-03-01",
                 "NAICS": {"code": "238910", "description": "SITE PREPARATION CONTRACTORS"},
                 "Awarding Agency": "Department of Defense", "Place of Performance Zip5": "77484",
                 "generated_internal_id": "CONT_AWD_TEST_1"}],
    "page_metadata": {"page": 1, "hasNext": False},
}


# SYNTHETIC franchise tax and state vendor records (not real data): comptroller.texas.gov is
# not reachable from my build environment. They follow the published layouts
# (data.texas.gov/d/9cir-efmm and comptroller.texas.gov/purchasing/downloads/web_name_doc.txt).
# Phone numbers use the fictional 555-01xx range.
FAKE_FRANCHISE = [
    {"taxpayer_number": "32000000001", "taxpayer_name": "JACKSON EXCAVATION, LLC", "taxpayer_address": "100 TEST RD",
     "taxpayer_city": "HEMPSTEAD", "taxpayer_state": "TX", "taxpayer_zip": "77445"},
    {"taxpayer_number": "32000000009", "taxpayer_name": "SOMEONE ELSE NOT IN THE DATA LLC",
     "taxpayer_address": "1 NOWHERE", "taxpayer_city": "AUSTIN", "taxpayer_state": "TX", "taxpayer_zip": "78701"},
]


def _vendor_row(vid, name, addr, city, zip_, phone, cols=25):
    row = [vid, name, addr, "", city, "TX", zip_, "USA", phone, "", "A", "HARRIS", "DESC", "123456",
           "", "TEST CONTACT PERSON", "Y", "contact@example.com", "N", "N", "Y", " ", "", "01", ""][:cols]
    return ",".join(f'"{x}"' for x in row)


FAKE_CMBL = "\n".join([
    # real files start with a header row that is one column shorter than the data rows
    ",".join(f"WEB_COL{i}" for i in range(24)),
    # matched by taxpayer number (franchise tax record) -> phone + address
    _vendor_row("3200000000100", "JACKSON EXCAVATION LLC", "PO BOX 5", "HEMPSTEAD", "77445", "979-555-0100"),
    # matched by taxpayer number to a sales tax permit holder
    _vendor_row("3208202924300", "GOLD ROSE LANDSCAPING LLC", "9 OTHER ST", "HOUSTON", "77045", "(713) 555-0101"),
    # two different vendors share Diamond R's name with different phones -> can't tell apart, skipped
    _vendor_row("3200000000200", "DIAMOND R CONTRACTING LLC", "1 A ST", "DALLAS", "75201", "2145550102"),
    _vendor_row("3200000000300", "DIAMOND R CONTRACTING, LLC", "2 B ST", "EL PASO", "79901", "9155550103"),
    # sole owner (no legal ending) -> never stored
    _vendor_row("1234567890100", "TEST SOLE MOWING", "5 HOME LN", "BRYAN", "77808", "9795550104"),
    # not in the data at all
    _vendor_row("3200000000400", "UNRELATED VENDOR INC", "3 C ST", "WACO", "76701", "2545550105"),
]).encode()
FAKE_HUB = _vendor_row("3200000000500", "BRAZOS PAVING, INC.", "4 D ST", "BRYAN", "77803", "979.555.0106", cols=21).encode()


# Two past meetings (minutes posted for the first only) and one that hasn't happened yet.
MEETING_PAGE = "".join(f'<a href="/content/dam/docs/commission/{f}.pdf">x</a>' for f in (
    "2024/1217/agenda", "2024/1217/minutes", "2025/0130/agenda", "2099/0101/agenda"))


@pytest.fixture(autouse=True)
def fake_agenda_links(monkeypatch):
    """The fake agendas are not PDFs: each links to one award list next to it."""
    monkeypatch.setattr(collectors, "award_list_links", lambda b: [b.decode().replace("agenda", "4b")])


class FakeNet:
    def __init__(self, fail=()):
        self.fail = set(fail)
        self.posts = []

    def socrata(self, dataset, params):
        if dataset == settings.SOURCES["tceq_concrete"]["dataset"]:
            key = "tceq_industrial" if "TXR05" in params["$where"] else "tceq_concrete"
            if key in self.fail:
                raise RuntimeError("server down")
            return load(f"{key}.json")
        if dataset == settings.SOURCES["tceq_wastewater"]["dataset"]:
            return load("tceq_wastewater.json")
        if dataset == settings.SOURCES["franchise_tax"]["dataset"]:
            self.franchise_queries = getattr(self, "franchise_queries", []) + [params["$where"]]
            return FAKE_FRANCHISE
        return fake_fetch(dataset, params)

    def post_json(self, url, body):
        self.posts.append(body)
        county = body["filters"]["place_of_performance_locations"][0]["county"]
        return FAKE_USASPENDING if county == settings.COUNTY_FIPS["Waller"] else {"results": [], "page_metadata": {"hasNext": False}}

    def get_text(self, url):
        if url in collectors.MEETING_PAGES:
            return MEETING_PAGE
        if "dev-reports" in url:
            # minimal stand-in for the Planning Department page: two monthly links
            return ('<a href="/sites/default/files/planning/2026/Plat-Current-Agenda-Spreadsheet-12-17-2026.xlsx">Dec 17</a>'
                    '<a href="/sites/default/files/planning/2026/Plat-Current-Agenda-Spreadsheet-12-03-2026.xlsx">Dec 3</a>')
        return (FIX / "houston_permits.html").read_text()

    def get_bytes(self, url):
        if "/docs/commission/" in url:
            self.award_files = getattr(self, "award_files", []) + [url]
            return url.encode() if url.endswith("agenda.pdf") else (FIX / "txdot_awards.pdf").read_bytes()
        if url == settings.STATE_VENDOR_FILES["CMBL"]:
            return FAKE_CMBL
        if url == settings.STATE_VENDOR_FILES["HUB"]:
            return FAKE_HUB
        self.downloads = getattr(self, "downloads", []) + [url]
        return (FIX / "houston_plats.xlsx").read_bytes()


def fake_fetch(dataset, params):
    if dataset == settings.SOURCES["txdot_bids"]["dataset"]:
        return load("txdot_bid_items.json") if "specification_description" in params["$select"] else load("txdot_bids.json")
    return {
        # SYNTHETIC contract records: Diamond R was awarded the debris-removal job it was low bidder on
        settings.SOURCES["txdot_bonding"]["dataset"]: [
            {"ccsj": "649991001", "let_date": "2026-12-08T00:00:00.000", "prime_contractor": "DIAMOND R CONTRACTING, LLC"}],
        settings.SOURCES["txdot_recap"]["dataset"]: [
            {"controlling_project_id_ccsj": "6499-91-001", "project_actual_let_date": "2026-12-08T00:00:00.000",
             "contractor": "DIAMOND R CONTRACTING, LLC", "execution_date": "2026-12-20T00:00:00.000"}],
        settings.SOURCES["txdot_projects"]["dataset"]: load("txdot_projects.json"),
        settings.SOURCES["txdot_planholders"]["dataset"]: load("txdot_planholders.json"),
        settings.SOURCES["comptroller"]["dataset"]: load("comptroller.json"),
        settings.SOURCES["tceq_concrete"]["dataset"]: load("tceq_concrete.json"),
    }[dataset]


# --- names -------------------------------------------------------------------
def test_normalize_strips_suffixes_and_punctuation():
    assert names.normalize("JACKSON EXCAVATION, LLC") == "JACKSON EXCAVATION"
    assert names.normalize("A. L. HELMCAMP, INC.") == "A L HELMCAMP"
    assert names.normalize("Texas Lawns & Maintenance LLC") == "TEXAS LAWNS AND MAINTENANCE"
    assert names.normalize("THE TRUESDELL CORPORATION") == "TRUESDELL"


def test_normalize_does_not_merge_different_companies():
    assert names.normalize("BIG CREEK CONSTRUCTION, LTD.") != names.normalize("BIG CREEK CONCRETE, LTD.")


# --- relevance ---------------------------------------------------------------
def test_item_relevance():
    assert relevance.classify_text("EXCAVATION")[0] == 3
    assert relevance.classify_text("PREPARING RIGHT OF WAY")[0] == 3
    assert relevance.classify_text("METAL BEAM GUARD FENCE")[0] == 0   # guard fence is not loader work
    assert relevance.classify_text("RETROREFLECTORIZED PAVEMENT MARKINGS")[0] == 0
    assert relevance.classify_text(None) == (0, None)


def test_naics_relevance():
    assert relevance.classify_naics("561730")[0] == 3
    assert relevance.classify_naics(999999)[0] == 0


# --- collectors --------------------------------------------------------------
def test_bids_exclude_engineer_estimate_and_mark_winner():
    out = collectors.collect_txdot_bids(fake_fetch)["tables"]
    bids = out["txdot_bids"]
    assert not bids["vendor_name"].str.contains("Estimate").any()
    winner = bids[bids["won"]]
    assert set(winner["vendor_name"]) == {"DIAMOND R CONTRACTING, LLC"}  # only rank-1 rows in the fixture
    proj = out["txdot_let_projects"].set_index("ccsj")
    assert proj.loc["6499-91-001", "engineer_estimate"] == 758000.0
    assert len(out["txdot_bid_items"]) == 44  # 45 rows minus the one with no description


def test_projects_parse_coordinates():
    df = collectors.collect_txdot_projects(fake_fetch)["tables"]["txdot_projects"]
    assert len(df) == 3 and df["latitude"].notna().all()


def test_comptroller_entity_kept_with_details():
    df = collectors.collect_comptroller(fake_fetch)["tables"]["businesses"]
    row = df[df["name"] == "GOLD ROSE LANDSCAPING LLC"].iloc[0]
    assert row["county"] == "Harris" and row["address"] == "14087 AMBROSE ST"
    assert row["trade"] == "Landscaping services"


def test_privacy_individual_without_business_name_is_dropped():
    # SYNTHETIC record (not real): an individual whose outlet name is just their own name.
    r = {"taxpayer_number": "10000000000", "outlet_number": "1", "taxpayer_name": "JANE Q PUBLIC",
         "outlet_name": "JANE Q PUBLIC", "outlet_address": "1 MAIN ST", "outlet_city": "HOUSTON",
         "outlet_zip_code": "77000", "outlet_county_code": "101", "outlet_naics_code": "561730",
         "outlet_permit_issue_date": "2026-12-01T00:00:00.000", "taxpayer_organization_type": "IS"}
    assert collectors.privacy_filter_comptroller(r) is None


def test_privacy_individual_with_business_name_hides_personal_details():
    # SYNTHETIC record (not real).
    r = {"taxpayer_number": "10000000000", "outlet_number": "1", "taxpayer_name": "JANE Q PUBLIC",
         "outlet_name": "PUBLIC LAWN CARE", "outlet_address": "1 MAIN ST", "outlet_city": "HOUSTON",
         "outlet_zip_code": "77000", "outlet_county_code": "101", "outlet_naics_code": "561730",
         "outlet_permit_issue_date": "2026-12-01T00:00:00.000", "taxpayer_organization_type": "IS"}
    rec = collectors.privacy_filter_comptroller(r)
    assert rec["name"] == "PUBLIC LAWN CARE"
    assert rec["address"] is None and rec["legal_name"] is None
    assert "10000000000" not in rec["business_id"] and "10000000000" not in rec["source_url"]
    assert "taxpayer_name" not in rec["_raw"] and "taxpayer_number" not in rec["_raw"]
    # stable across runs
    assert rec["business_id"] == collectors.privacy_filter_comptroller(r)["business_id"]


def test_comptroller_rejects_counties_outside_coverage():
    r = load("comptroller.json")[0] | {"outlet_county_code": "227"}  # Travis
    assert collectors.privacy_filter_comptroller(r) is None


# --- full pipeline -----------------------------------------------------------
@pytest.fixture()
def env(tmp_path, monkeypatch):
    import run_update
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "work.db")
    monkeypatch.setattr(db, "TABLE_DIR", tmp_path / "tables")
    monkeypatch.setattr(run_update, "RAW_DIR", tmp_path / "raw")
    return run_update, tmp_path


@pytest.fixture()
def built_db(env):
    run_update, tmp_path = env
    assert run_update.main(net=FakeNet()) == 0
    con = db.connect()
    yield con
    con.close()


def test_daily_cycle_rebuilds_from_saved_csv_and_keeps_history(env):
    """Simulates two GitHub runs: each starts with no database, only the saved CSV files."""
    run_update, tmp_path = env
    run_update.main(net=FakeNet())
    first = db.read_csv_table(tmp_path / "tables" / "companies.csv")
    (tmp_path / "work.db").unlink()                      # GitHub starts each run clean
    run_update.main(net=FakeNet())
    second = db.read_csv_table(tmp_path / "tables" / "companies.csv")
    assert list(first["company_key"]) == list(second["company_key"])
    runs = db.read_csv_table(tmp_path / "tables" / "source_runs.csv")
    assert len(runs) == 2 * len(collectors.COLLECTORS)    # every source x 2 runs, history kept
    bids = db.read_csv_table(tmp_path / "tables" / "txdot_bids.csv")
    assert bids["first_seen"].notna().all()


def test_failed_source_keeps_previous_data(env):
    run_update, tmp_path = env
    run_update.main(net=FakeNet())
    assert run_update.main(net=FakeNet(fail={"tceq_concrete"})) == 0   # other sources still succeed
    plants = db.read_csv_table(tmp_path / "tables" / "concrete_plants.csv")
    assert len(plants) == 2                                          # last good data kept
    runs = db.read_csv_table(tmp_path / "tables" / "source_runs.csv")
    assert (runs["status"] == "failed").sum() == 1


def test_pipeline_builds_companies(built_db):
    comp = db.read(built_db, "companies").set_index("company_key")
    # Diamond R won the debris-removal job (high loader relevance)
    d = comp.loc["DIAMOND R CONTRACTING"]
    assert d["txdot_wins_24m"] == 1 and d["relevance"] == 3
    assert "won 1 public contract" in d["sales_reasons"]
    # Losing bidder on the intersection job still gets the earthwork evidence
    big = comp.loc["BIG CREEK CONSTRUCTION"]
    assert big["txdot_wins_24m"] == 0 and big["txdot_bids_24m"] == 1
    assert "earthwork" in big["relevance_reasons"]
    # New landscaping business is a lead even with no project activity
    g = comp.loc["GOLD ROSE LANDSCAPING"]
    assert g["lead_type"] in ("New business", "Business listing")
    # Concrete plant operator appears once, with both plants
    assert comp.loc["PORTER READY MIX"]["concrete_plants"] == 2


def test_every_evidence_row_has_a_source_link(built_db):
    ev = db.read(built_db, "evidence")
    assert ev["url"].str.match(r"https://(data\.texas\.gov|www\.usaspending\.gov|houstontx\.gov|sablobgtxpptprod\.blob\.core\.usgovcloudapi\.net)").all()


def test_history_is_preserved_when_a_record_disappears(tmp_path):
    import pandas as pd
    con = db.connect(tmp_path / "h.db")
    db.upsert_snapshot(con, "concrete_plants", pd.DataFrame([{"permit_no": "A", "operator": "X"},
                                                           {"permit_no": "B", "operator": "Y"}]), "2026-01-01")
    db.upsert_snapshot(con, "concrete_plants", pd.DataFrame([{"permit_no": "A", "operator": "X2"}]), "2026-02-01")
    df = db.read(con, "concrete_plants").set_index("permit_no")
    assert df.loc["A", "operator"] == "X2" and df.loc["A", "first_seen"] == "2026-01-01"
    assert df.loc["A", "last_seen"] == "2026-02-01"
    assert df.loc["B", "last_seen"] == "2026-01-01"  # kept, not deleted


def test_scores_stay_in_range():
    s, why = build.score_sales({"wins": 50, "bids": 99, "relevance": 3, "last_activity": "2026-12-01",
                                "counties": 9, "permit_age": 10, "plant": True}, date(2026, 12, 16))
    assert 0 <= s <= 100 and why
    r, _ = build.score_rental({"short_recent_wins": 1, "recent_wins": 1, "wins": 1, "relevance": 3,
                               "permit_age": 10, "bidding_now": 2})
    assert 0 <= r <= 100


# --- new sources (round 2) -------------------------------------------------------
def test_wastewater_splits_multiple_permittees():
    df = collectors.collect_tceq_wastewater(FakeNet().socrata)["tables"]["tceq_wastewater"]
    pleak = df[df["permit_number"] == "WQ0016841001"]
    assert set(pleak["permittee"]) == {"HTX UTILITY SOLUTIONS LLC", "PLEAK 54 HOLDINGS LLC"}
    assert set(df["county"]) == {"Harris", "Fort Bend"}


def test_usaspending_queries_every_county_with_fips():
    net = FakeNet()
    df = collectors.collect_usaspending(net.post_json)["tables"]["federal_awards"]
    assert len(net.posts) == len(settings.COUNTIES)
    assert {b["filters"]["place_of_performance_locations"][0]["county"] for b in net.posts} == set(settings.COUNTY_FIPS.values())
    assert df.iloc[0]["county"] == "Waller" and df.iloc[0]["naics"] == "238910"


def test_houston_permits_keep_site_work_and_demolition_only():
    df = collectors.collect_houston_permits(FakeNet().get_text)["tables"]["houston_permits"]
    kept = " ".join(df["comments"])
    assert "SITEWORK" in kept and "DEMO" in kept and "HIRISE APARTMENTS" in kept
    assert "REMODEL" not in kept and "FOUNDATION REPAIR" not in kept


def test_specialty_trade_relevance_capped(built_db):
    import pandas as pd
    # same project evidence for an earthwork bidder and a traffic-control bidder
    assert re_specialty("AUSTIN BARRICADE COMPANY, L.L.C.") and re_specialty("PROFESSIONAL TRAFFIC CONTROL LLC")
    assert not re_specialty("JACKSON EXCAVATION, LLC") and not re_specialty("GOLD ROSE LANDSCAPING LLC")


def re_specialty(name):
    import re
    return bool(re.search(settings.SPECIALTY_NAME_PATTERN, name.upper()))


def test_new_sources_create_leads_with_reasons(built_db):
    comp = db.read(built_db, "companies").set_index("company_key")
    q = comp.loc["QUADVEST"]
    assert q["lead_type"] == "Project activity" and q["recent_permits"] == 1
    assert "wastewater" in q["relevance_reasons"]
    le = comp.loc["LETCO GROUP"]       # Living Earth mulch/compost yard
    assert le["relevance"] == 2
    j = comp.loc["JACKSON EXCAVATION"]  # TxDOT bidder + synthetic federal award merge into one company
    assert j["federal_awards_24m"] == 1 and "public contract" in j["sales_reasons"]
    sp = db.read(built_db, "site_permits")
    assert len(sp) == 5 and sp["relevance"].min() >= 2


def test_empty_tables_are_handled(tmp_path):
    import pandas as pd
    con = db.connect(tmp_path / "e.db")
    db.write(con, "site_permits", pd.DataFrame())          # must not crash
    assert db.read(con, "site_permits").empty


def test_plats_keep_companies_drop_people_and_phone_numbers():
    net = FakeNet()
    df = collectors.collect_houston_plats(net)["tables"]["houston_plats"]
    assert net.downloads[0].endswith("12-17-2026.xlsx")                 # newest file first
    assert net.downloads[0].startswith("https://houstontx.gov/sites/")  # relative link resolved
    devs = set(df["developer"])
    assert "Bridgeland Development , LP" in devs or "Bridgeland Development, LP" in devs
    assert "Jane Example" not in devs                                     # personal name dropped
    assert not any("phone" in c.lower() or "applicant" in c.lower() for c in df.columns)
    big = df[df["subdivision"] == "Bridgeland Prairieland Village Sec 48"].iloc[0]
    assert big["lots"] == 94 and big["county"] == "Harris"


def test_plat_developer_filter():
    ok = collectors.plat_developer_ok
    assert ok("JEG-ZER LLC") and ok("Mark-Dana Corporation") and ok("BHA") and ok("New Era Development & Land Services")
    assert not ok("Jane Example") and not ok(None)


def test_plat_creates_high_relevance_lead(built_db):
    comp = db.read(built_db, "companies").set_index("company_key")
    key = [k for k in comp.index if k.startswith("BRIDGELAND DEVELOPMENT")][0]
    assert comp.loc[key, "relevance"] == 3 and comp.loc[key, "lead_type"] == "Project activity"



def test_duplicate_records_do_not_break_daily_merge(tmp_path):
    """Real case: a company with two bids on one project, and a business listed twice."""
    import pandas as pd
    con = db.connect(tmp_path / "d.db")
    dup = pd.DataFrame([{"business_id": "A", "name": "GENCO SERVICES"}, {"business_id": "A", "name": "GENCO SERVICES"},
                        {"business_id": "B", "name": "OTHER"}])
    db.upsert_snapshot(con, "businesses", dup, "2026-12-15")
    db.upsert_snapshot(con, "businesses", dup, "2026-12-16")   # second day used to crash here
    df = db.read(con, "businesses")
    assert sorted(df["business_id"]) == ["A", "B"]


def test_alternate_bids_keep_best_rank():
    rows = load("txdot_bids.json")
    extra = dict(rows[1], bid_rank_sequence_number="4", bid_total_amount="999999.0")  # Jackson bids again
    bids = collectors.collect_txdot_bids(lambda ds, p: load("txdot_bid_items.json") if "specification_description" in p["$select"] else rows + [extra])["tables"]["txdot_bids"]
    jackson = bids[bids["company_key"] == "JACKSON EXCAVATION"]
    assert len(jackson) == 1 and jackson.iloc[0]["rank"] == 2


def test_source_links_open_readable_pages():
    from dirt import ui
    assert ui.readable_source("https://data.texas.gov/resource/7fq8-wig2.json?permit_number=WQ0011545002") == (
        "https://data.texas.gov/d/7fq8-wig2", "Permit WQ0011545002")
    assert ui.readable_source("https://www.usaspending.gov/award/ABC") == ("https://www.usaspending.gov/award/ABC", "")
    assert ui.readable_source(None) == (None, "")


# --- addresses and phones ------------------------------------------------------
def test_contact_details_added_with_sources(built_db):
    comp = db.read(built_db, "companies").set_index("company_key")
    j = comp.loc["JACKSON EXCAVATION"]
    assert j["address"] == "100 TEST RD, HEMPSTEAD, TX 77445"
    assert j["address_source"] == build.FRANCHISE_LABEL
    assert j["phone"] == "(979) 555-0100" and j["phone_source"] == build.VENDOR_LABEL
    g = comp.loc["GOLD ROSE LANDSCAPING"]
    assert g["address"] == "14087 AMBROSE ST, HOUSTON, TX 77045" and g["address_source"] == build.SALES_TAX_LABEL
    assert g["phone"] == "(713) 555-0101"
    assert comp.loc["BRAZOS PAVING"]["phone"] == "(979) 555-0106"      # from the HUB file, matched by name
    d = comp.loc["DIAMOND R CONTRACTING"]
    assert not isinstance(d["phone"], str)                              # ambiguous name match: skipped


def test_vendor_file_never_stores_people_details(built_db):
    v = db.read(built_db, "state_vendors")
    text = v.to_csv()
    for private in ("TEST CONTACT PERSON", "contact@example.com", "TEST SOLE MOWING", "1234567890100"):
        assert private not in text
    assert "UNRELATED VENDOR" not in text
    assert set(v.columns) >= {"name", "phone", "address"}
    assert not {"contact", "email", "gender", "ethnicity", "vid"} & set(v.columns)


def test_sole_owner_phone_only_when_setting_allows(monkeypatch):
    targets = {"keys": {"TEST SOLE MOWING"}, "taxpayers": set()}
    get = lambda url: FAKE_CMBL if "web_name" in url else FAKE_HUB
    assert collectors.collect_state_vendors(get, targets)["tables"]["state_vendors"].empty
    monkeypatch.setattr(settings, "CONTACTS_FOR_REGISTERED_COMPANIES_ONLY", False)
    df = collectors.collect_state_vendors(get, targets)["tables"]["state_vendors"]
    assert df["phone"].tolist() == ["(979) 555-0104"] and df["taxpayer_number"].isna().all()


def test_franchise_lookup_only_for_companies_without_address(built_db):
    targets = build.lookup_targets(built_db)
    assert "JACKSON EXCAVATION" in targets["need_address"]
    assert "GOLD ROSE LANDSCAPING" not in targets["need_address"]      # already has its permit address
    assert "32082029243" in targets["taxpayers"]


def test_name_variants_and_phone_format():
    v = collectors.name_variants("Jackson Excavation, LLC")
    assert {"JACKSON EXCAVATION, LLC", "JACKSON EXCAVATION LLC", "JACKSON EXCAVATION INC."} <= v
    assert collectors.format_phone("1-713-555-0100 ext 4") == "(713) 555-0100"
    assert collectors.format_phone("555-0100") is None
    assert collectors.is_registered_name("Big Creek Construction, Ltd.")
    assert not collectors.is_registered_name("Servin Mowing")


def test_materials_only_work_is_capped_at_medium():
    lvl, why = relevance.classify_text("RIPRAP (MATERIALS ONLY)")
    assert lvl == 2 and "materials only" in why
    assert relevance.classify_text("RIPRAP (STONE PROTECTION)(12 IN)")[0] == 3
    import pandas as pd
    projects = pd.DataFrame([{"ccsj": "1", "project_name": "Brine FY 27 (Materials Only)", "description": "BACKFILL",
                              "classification": None}])
    prel = build.project_relevance(projects, pd.DataFrame(columns=["ccsj", "item"]), pd.DataFrame())
    assert prel.iloc[0]["relevance"] == 2 and "materials only" in prel.iloc[0]["reasons"]


# --- TxDOT contract awards ---------------------------------------------------
# txdot_awards.pdf and txdot_awards_sideways.pdf are single real pages of the commission's
# December 2024 and October 2025 maintenance lists.
def test_award_list_reads_awarded_and_rejected():
    text = collectors._pdf_text((FIX / "txdot_awards.pdf").read_bytes())
    rows = {r["ccsj"]: r for r in collectors.parse_award_list(text, "2024-12-17", "u")}
    assert len(rows) == 6
    assert rows["6471-90-001"]["decision"] == "Rejected"
    assert rows["6475-66-001"]["decision"] == "Awarded"
    assert rows["6475-66-001"]["company_key"] == "WALLER COUNTY ASPHALT" and rows["6475-66-001"]["low_bid"] == 125000


def test_award_list_reads_sideways_pages():
    text = collectors._pdf_text((FIX / "txdot_awards_sideways.pdf").read_bytes())
    rows = collectors.parse_award_list(text, "2025-10-30", "u")
    assert (rows[0]["ccsj"], rows[0]["contractor"]) == ("6491-29-001", "ROSS SA ENTERPRISE LLC")  # no amount in the name
    assert all(r["decision"] == "Awarded" and r["contractor"] and r["low_bid"] for r in rows)


def test_order_counts_only_after_the_vote():
    assert collectors.is_adopted("Minute Order Number and Date Passed\n117332 November 20, 2026\n____")
    assert not collectors.is_adopted("Minute Order Number and Date Passed\n_______\nPage 2 of 2")


def test_awards_skip_unvoted_future_and_saved_meetings():
    net = FakeNet()
    df = collectors.collect_txdot_awards(net.get_text, net.get_bytes)["tables"]["txdot_awards"]
    assert set(df["award_date"]) == {"2024-12-17"}          # Jan 2025 has no vote on record yet
    assert not any("2099" in u for u in net.award_files)
    net = FakeNet()
    collectors.collect_txdot_awards(net.get_text, net.get_bytes, known={"2024-12-17", "2025-01-30"})
    assert not any("2024/1217" in u for u in net.award_files)   # only the newest saved month is read again


def _bids(*rows):
    return pd.DataFrame([dict(zip(("ccsj", "company_key", "vendor_name", "won", "bid_amount", "let_date"), r)) for r in rows])


def _awards(*rows):
    return pd.DataFrame([dict(zip(("ccsj", "award_date", "decision", "company_key", "low_bid"), r),
                              conditional=0, contractor="Someone", source_url="u") for r in rows])


def test_award_results_and_roles():
    bids = _bids(("A", "LOW", "Low", True, 10.0, "2026-01-05"), ("A", "NEXT", "Next", False, 12.0, "2026-01-05"),
                 ("B", "LOW", "Low", True, 20.0, "2026-01-05"), ("C", "LOW", "Low", True, 30.0, "2026-01-05"),
                 ("D", "LOW", "Low", True, 40.0, "2026-01-05"))
    res = build.txdot_results(bids, _awards(
        ("A", "2026-01-29", "Awarded", "LOW", 10.0), ("B", "2026-01-29", "Rejected", "LOW", 20.0),
        ("C", "2026-01-29", "Awarded", "SOMEONE NOT BIDDING", 99.0)))
    got = res.set_index(["ccsj", "let_date"]).to_dict("index")
    def role(i):
        b = bids.iloc[i]
        return build.award_role(b, got.get((b["ccsj"], b["let_date"])), "as before")
    assert role(0) == ("TxDOT contract awarded", True)
    assert role(1) == ("as before", False)
    assert role(2) == ("TxDOT low bid (rejected)", False)      # a rejected bid is not a win
    # awarded to a company that isn't among the saved bids: the low bidder must not be shown as the winner
    assert role(3) == ("TxDOT low bid (not awarded)", False) and got[("C", "2026-01-05")]["contractor"] == "Someone"
    assert role(4) == ("as before", False)                     # no decision published: a low bid, not a win


def test_award_to_a_higher_bidder_follows_the_name_not_the_rank():
    bids = _bids(("A", "LOW", "Low", True, 10.0, "2026-01-05"), ("A", "THIRD", "Third", False, 15.0, "2026-01-05"))
    res = build.txdot_results(bids, _awards(("A", "2026-01-29", "Awarded", "THIRD", 15.0))).iloc[0].to_dict()
    assert build.award_role(bids.iloc[0], res, "TxDOT low bidder") == ("TxDOT low bid (not awarded)", False)
    assert build.award_role(bids.iloc[1], res, "TxDOT bid (rank 3)") == ("TxDOT contract awarded", True)


def test_old_rejection_does_not_apply_to_a_new_letting():
    bids = _bids(("A", "FIRST", "First", True, 9.0, "2024-12-03"), ("A", "SECOND", "Second", True, 5.0, "2025-04-15"))
    res = build.txdot_results(bids, _awards(("A", "2024-12-17", "Rejected", "FIRST", 9.0)))
    assert list(res["let_date"]) == ["2024-12-03"]


def test_shortened_contractor_name_matches_on_amount():
    bids = _bids(("A", "NORTH TEXAS TRAFFIC SYSTEMS CONSTRUCTION GROUP", "North Texas", True, 877015.15, "2026-11-03"))
    res = build.txdot_results(bids, _awards(("A", "2026-11-20", "Awarded", "NORTH TEXAS TRAFFIC", 877015.15)))
    assert res.iloc[0]["company_key"] == "NORTH TEXAS TRAFFIC SYSTEMS CONSTRUCTION GROUP"


def _signed(*rows):
    return pd.DataFrame([dict(zip(("ccsj", "let_date", "company_key", "contractor", "signed_date"), r), source_url="u") for r in rows])


def test_contract_records_confirm_awards_missing_from_the_lists():
    bids = _bids(("A", "LOW", "Low", True, 10.0, "2026-01-05"), ("A", "NEXT", "Next", False, 12.0, "2026-01-05"),
                 ("B", "LOW", "Low", True, 20.0, "2026-01-05"), ("C", "LOW", "Low", True, 30.0, "2026-01-05"),
                 ("D", "LOW", "Low", True, 40.0, "2026-01-05"))
    contracts = {"txdot_recap": _signed(("A", "2026-01-05", "NEXT", "Next", "2026-02-01"),   # not the low bidder
                                        ("C", "2025-06-01", "LOW", "Low", "2025-07-01"),     # an older letting
                                        ("D", "2026-01-05", "LOW", "Low", None), ("D", "2026-01-05", "OTHER", "Other", None)),
                 "txdot_bonding": _signed(("B", "2026-01-05", "LOW", "Low", None))}
    res = build.txdot_results(bids, _awards(("B", "2026-01-29", "Rejected", "LOW", 20.0)), contracts).set_index("ccsj")
    assert res.loc["A", "company_key"] == "NEXT" and res.loc["A", "confirmed_by"] == "txdot_recap"
    assert build.award_role(bids.iloc[0], res.loc["A"].to_dict(), "x") == ("TxDOT low bid (not awarded)", False)
    assert build.award_role(bids.iloc[1], res.loc["A"].to_dict(), "x") == ("TxDOT contract awarded", True)
    assert res.loc["B", "decision"] == "Rejected"
    assert "C" not in res.index and "D" not in res.index       # wrong letting, or two different names: don't guess


def test_contract_numbers_match_with_or_without_dashes(built_db):
    for table in ("txdot_bonding", "txdot_recap"):
        assert list(db.read(built_db, table)["ccsj"]) == ["6499-91-001"]


def test_lowest_bids_filter_keeps_awards_and_waiting_low_bids():
    from dirt import ui
    ev = pd.DataFrame({"source": "txdot_bids", "won": [True, False, False, False],
                       "role": ["TxDOT contract awarded", "TxDOT low bidder", "TxDOT low bid (rejected)", "TxDOT bid (rank 2)"]})
    assert list(ui.in_record_groups(ev, ["Lowest bids"])) == [True, True, False, False]
