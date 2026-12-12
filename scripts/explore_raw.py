"""Quick profile of the raw mandi CSV using DuckDB (no database load needed).

Usage: python scripts/explore_raw.py [path_to_csv]
"""
import sys
from pathlib import Path

import duckdb

sys.stdout.reconfigure(encoding="utf-8")  # Windows console can't print DuckDB's box characters otherwise

csv = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent.parent / "data/raw/apmc_prices_new_source.csv"
con = duckdb.connect()
con.execute(f"CREATE VIEW raw AS SELECT * FROM read_csv_auto('{csv.as_posix()}', header=true, sample_size=-1)")

queries = {
    "Rows, date range": "SELECT COUNT(*) rows, MIN(date) first_day, MAX(date) last_day, COUNT(DISTINCT date) num_days FROM raw",
    "Coverage": """SELECT COUNT(DISTINCT state_name) states, COUNT(DISTINCT district_name) districts,
                          COUNT(DISTINCT market_center_code) mandis, COUNT(DISTINCT commodity_name) commodities FROM raw""",
    "Top 10 commodities by rows": "SELECT commodity_name, COUNT(*) n FROM raw GROUP BY 1 ORDER BY n DESC LIMIT 10",
    "Missing / bad values": """SELECT
            SUM(modal_price IS NULL OR modal_price <= 0) bad_modal,
            SUM(min_price > max_price) min_gt_max,
            SUM(latitude IS NULL) no_lat,
            COUNT(DISTINCT price_unit) price_units,
            COUNT(DISTINCT arrival_units) arrival_units
        FROM raw""",
}
for title, q in queries.items():
    print(f"\n== {title} ==")
    print(con.sql(q))
