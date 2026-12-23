"""Update all Dirt Report data.

Run by GitHub Actions every day (see .github/workflows/update-data.yml),
or by hand with:   python run_update.py

Each source is collected independently: if one fails, the others still update,
the failure is logged, and the app keeps showing that source's last good data.
"""
from __future__ import annotations

import gzip
import json
import sys
import traceback
from datetime import datetime, timezone

from dirt import build, collectors, db, settings
from dirt.net import Net

# Raw downloads are kept for auditing as GitHub Actions run artifacts (90 days),
# not in the repository, so the repository stays small.
RAW_DIR = db.ROOT / "data" / "raw"


def save_raw(source: str, raw: dict) -> None:
    """Keep the latest raw response of each source (privacy-filtered) for auditing."""
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    with gzip.open(RAW_DIR / f"{source}.json.gz", "wt", encoding="utf-8") as fh:
        json.dump(raw, fh)


def main(net=None, only: list[str] | None = None) -> int:
    net = net or Net()
    fresh = not db.DB_PATH.exists()
    con = db.connect()
    if fresh:
        db.import_csv(con)  # start from the data saved in GitHub
    run_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    run_date = run_at[:10]
    failures = 0
    # the contact-detail sources look up companies found by the sources that run before them
    net.targets = lambda: build.lookup_targets(con)
    net.known_award_dates = lambda: set(db.read(con, "txdot_awards").get("award_date", []))

    for source, collect in collectors.COLLECTORS.items():
        if only and source not in only:
            continue
        label = settings.SOURCES[source]["name"]
        try:
            result = collect(net)
            total = 0
            for table, df in result["tables"].items():
                total += db.upsert_snapshot(con, table, df, run_date)
            con.commit()
            if total == 0:
                raise RuntimeError("Source returned 0 usable rows (possible format change). Kept previous data.")
            save_raw(source, result["raw"])
            db.log_run(con, run_at, source, "ok", total, "")
            print(f"[ok]     {label}: {total:,} rows")
        except Exception as exc:  # noqa: BLE001 - we want to log anything
            failures += 1
            con.rollback()
            db.log_run(con, run_at, source, "failed", 0, f"{type(exc).__name__}: {exc}")
            print(f"[FAILED] {label}: {exc}")
            traceback.print_exc()

    stats = build.build(con)
    con.commit()
    db.export_csv(con)
    con.close()
    print(f"Built {stats['companies']:,} companies from {stats['evidence']:,} public records.")
    # Exit code 1 only if EVERY source failed, so a single outage doesn't block saving the rest.
    return 1 if failures == len(only or collectors.COLLECTORS) else 0


if __name__ == "__main__":
    sys.exit(main())
