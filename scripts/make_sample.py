"""Build the committed sample CSVs from data/raw using DuckDB (dev tool only).

Maharashtra; Onion, Tomato, Potato, Wheat; old rows from 2025-01-01.
If an output exceeds 20 MB, restrict to districts Nashik, Pune, Ahmednagar.
Raw headers and column order are preserved; values stay strings.
"""
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
OUT = ROOT / "data" / "sample"
LIMIT = 20 * 1024 * 1024
COMMODITIES = "('Onion','Tomato','Potato','Wheat')"
DISTRICTS = "('Nashik','Pune','Ahmednagar')"

SPECS = {
    "old_sample.csv": (RAW / "apmc_prices_old_source.csv", "district_name",
                       "state_name = 'Maharashtra' and report_date >= '2025-01-01'"),
    "new_sample.csv": (RAW / "apmc_prices_new_source.csv", "district_name",
                       "state_name = 'Maharashtra'"),
}


def write(con, src, where, out):
    con.execute(f"""copy (select * from read_csv('{src.as_posix()}', all_varchar=true, header=true)
                     where {where}) to '{out.as_posix()}' (format csv, header true)""")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    for name, (src, dcol, where) in SPECS.items():
        out = OUT / name
        base = f"{where} and commodity_name in {COMMODITIES}"
        write(con, src, base, out)
        if out.stat().st_size > LIMIT:
            print(f"{name}: {out.stat().st_size} bytes > 20 MB, restricting districts")
            write(con, src, f"{base} and {dcol} in {DISTRICTS}", out)
        n = con.execute(f"select count(*) from read_csv('{out.as_posix()}', all_varchar=true)").fetchone()[0]
        print(f"{name}: {out.stat().st_size / 1e6:.2f} MB, {n} rows")


if __name__ == "__main__":
    main()
