"""Export the tick log to CSV for offline analysis / optimization.

    python scripts/export_data.py --db data/live_paper.sqlite --out data/export.csv

Every recorded tick (features, proposal, risk verdict, execution, equity) is one
row. Open it in Excel / pandas to study why trades were taken, rejected, or
clamped, and to tune the strategy and risk config later.
"""

from __future__ import annotations

import argparse
import csv
import sqlite3
from pathlib import Path


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--db", default="data/live_paper.sqlite")
    p.add_argument("--out", default=None)
    args = p.parse_args()

    db = Path(args.db)
    if not db.exists():
        print(f"db not found: {db}")
        return
    out = Path(args.out) if args.out else db.with_suffix(".csv")

    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        cur = conn.execute("SELECT * FROM ticks ORDER BY id ASC")
        cols = [d[0] for d in cur.description]
        rows = cur.fetchall()
    finally:
        conn.close()

    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(cols)
        w.writerows(rows)
    print(f"exported {len(rows)} rows -> {out}")


if __name__ == "__main__":
    main()
