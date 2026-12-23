"""SQLite storage with history.

Every source table keeps `first_seen` and `last_seen` dates. A record that drops
out of a source (e.g. a TxDOT bid older than 24 months) is kept, not deleted, so
company activity histories keep growing over time.

To move to PostgreSQL later, only this module needs to change.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
import os
# Working database (rebuilt from the CSV files each run; not saved to GitHub).
DB_PATH = Path(os.environ["DIRT_DB"]) if os.environ.get("DIRT_DB") else ROOT / "data" / "dirt_report.db"
# Saved data: one sorted CSV per table. Text files keep the GitHub repository small,
# because Git stores only the lines that change each day.
TABLE_DIR = Path(os.environ["DIRT_TABLES"]) if os.environ.get("DIRT_TABLES") else ROOT / "data" / "tables"

STRING_COLS = ["app_no", "permit_number", "award_id", "project_no", "naics", "ccsj", "company_key", "business_id", "project_id", "permit_no", "item", "zip",
               "legal_key", "taxpayer_number", "vendor_id", "phone", "source", "county", "run_at", "first_seen", "last_seen"]
EXPORT_ORDER = {
    "companies": ["company_key"],
    "evidence": ["company_key", "source", "date", "ccsj", "detail"],
    "company_counties": ["company_key", "county", "basis"],
    "project_relevance": ["ccsj"],
    "txdot_results": ["ccsj", "let_date"],
    "source_runs": ["run_at", "source"],
}

# table -> columns that uniquely identify one record
KEYS = {
    "txdot_bids": ["ccsj", "company_key"],
    "txdot_let_projects": ["ccsj"],
    "txdot_awards": ["ccsj", "award_date"],
    "txdot_bonding": ["ccsj", "let_date", "company_key"],
    "txdot_recap": ["ccsj", "let_date", "company_key"],
    "txdot_bid_items": ["ccsj", "item"],
    "txdot_projects": ["project_id"],
    "txdot_planholders": ["ccsj", "company_key"],
    "businesses": ["business_id"],
    "concrete_plants": ["permit_no"],
    "tceq_industrial": ["permit_no"],
    "tceq_wastewater": ["permit_number", "company_key"],
    "federal_awards": ["award_id", "company_key"],
    "houston_permits": ["project_no"],
    "houston_plats": ["app_no", "company_key"],
    "franchise_tax": ["taxpayer_number"],
    "state_vendors": ["vendor_id"],
}


def connect(path: Path | str | None = None) -> sqlite3.Connection:
    path = path or DB_PATH  # looked up at call time so tests can redirect it
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path))
    con.execute("""CREATE TABLE IF NOT EXISTS source_runs (
        run_at TEXT, source TEXT, status TEXT, rows INTEGER, message TEXT)""")
    return con


def table_exists(con, name: str) -> bool:
    return con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def read(con, name: str) -> pd.DataFrame:
    if not table_exists(con, name):
        return pd.DataFrame()
    return pd.read_sql_query(f'SELECT * FROM "{name}"', con)


def upsert_snapshot(con, name: str, new: pd.DataFrame, run_date: str) -> int:
    """Merge a fresh snapshot into a table, preserving history.

    * rows in the snapshot: values refreshed, last_seen = run_date,
      first_seen kept from before (or run_date if new)
    * rows no longer in the snapshot: kept unchanged (their last_seen stays old)
    """
    keys = KEYS[name]
    new = new.copy()
    old = read(con, name)
    # Sources occasionally list the same record twice. Keep one copy so the merge below
    # (which matches records by their keys) can never fail on duplicates.
    if not new.empty and set(keys).issubset(new.columns):
        new = new.drop_duplicates(subset=keys, keep="first")
    if not old.empty and set(keys).issubset(old.columns):
        old = old.drop_duplicates(subset=keys, keep="first")
    if new.empty and old.empty:
        return 0
    new["last_seen"] = run_date
    if not old.empty and set(keys).issubset(old.columns):
        first = old.set_index(keys)["first_seen"] if "first_seen" in old else None
        if first is not None and not new.empty:
            idx = pd.MultiIndex.from_frame(new[keys]) if len(keys) > 1 else pd.Index(new[keys[0]])
            new["first_seen"] = first.reindex(idx).to_numpy()
        new_keys = set(map(tuple, new[keys].astype(str).to_numpy())) if not new.empty else set()
        old_only = old[[tuple(k) not in new_keys for k in old[keys].astype(str).to_numpy()]]
        combined = pd.concat([new, old_only], ignore_index=True)
    else:
        combined = new
    if "first_seen" not in combined:
        combined["first_seen"] = run_date
    combined["first_seen"] = combined["first_seen"].fillna(run_date)
    combined.to_sql(name, con, if_exists="replace", index=False)
    return len(new)


def log_run(con, run_at: str, source: str, status: str, rows: int, message: str = "") -> None:
    con.execute("INSERT INTO source_runs VALUES (?,?,?,?,?)", (run_at, source, status, rows, message[:1000]))
    con.commit()


def write(con, name: str, df: pd.DataFrame) -> None:
    if df.shape[1] == 0:  # nothing to store: remove any stale copy instead
        con.execute(f'DROP TABLE IF EXISTS "{name}"')
        return
    df.to_sql(name, con, if_exists="replace", index=False)


def import_csv(con) -> None:
    """Load the saved CSV tables into the working database."""
    if not TABLE_DIR.exists():
        return
    for f in sorted(TABLE_DIR.glob("*.csv")):
        df = read_csv_table(f)
        if f.stem == "source_runs":
            con.execute("DELETE FROM source_runs")
            df.to_sql("source_runs", con, if_exists="append", index=False)
        else:
            df.to_sql(f.stem, con, if_exists="replace", index=False)
    con.commit()


def export_csv(con) -> None:
    """Save every table as a sorted CSV (stable order = small daily changes in Git)."""
    TABLE_DIR.mkdir(parents=True, exist_ok=True)
    names = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")]
    for name in names:
        df = read(con, name)
        order = [c for c in (KEYS.get(name) or EXPORT_ORDER.get(name) or list(df.columns)) if c in df.columns]
        if order and not df.empty:
            df = df.sort_values(order, kind="stable", na_position="last")
        df.to_csv(TABLE_DIR / f"{name}.csv", index=False)


def read_csv_table(path) -> pd.DataFrame:
    head = pd.read_csv(path, nrows=0)
    dtypes = {c: str for c in STRING_COLS if c in head.columns}
    return pd.read_csv(path, dtype=dtypes, keep_default_na=True)
