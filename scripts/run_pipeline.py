"""Run the SQL pipeline: schemas + staging, raw COPY, then every other sql/*.sql file.

    python scripts/run_pipeline.py --source {fixture,sample,full} --db NAME
"""
import argparse
import sys
import time
from pathlib import Path

from db import connect

ROOT = Path(__file__).resolve().parent.parent
SQL_DIR = ROOT / "sql"
CHUNK = 1024 * 1024


def run_sql_files(conn, paths: list[Path]) -> dict[str, float]:
    """Run each file in its own transaction; return seconds per file name."""
    timings = {}
    for path in paths:
        start = time.perf_counter()
        with conn.transaction():
            conn.execute(Path(path).read_text(encoding="utf-8"))
        timings[Path(path).name] = time.perf_counter() - start
    return timings


def _copy_file(conn, table: str, csv_path: Path) -> int:
    with conn.cursor() as cur:
        with cur.copy(f"COPY {table} FROM STDIN WITH (FORMAT csv, HEADER true)") as copy:
            with open(csv_path, "rb") as f:
                while chunk := f.read(CHUNK):
                    copy.write(chunk)
    return conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def load_raw(conn, old_csv: Path, new_csv: Path) -> dict[str, int]:
    """Stream both CSVs into the staging tables; return row counts."""
    with conn.transaction():
        return {
            "raw_old": _copy_file(conn, "staging.raw_old", Path(old_csv)),
            "raw_new": _copy_file(conn, "staging.raw_new", Path(new_csv)),
        }


def build(conn, old_csv: Path, new_csv: Path) -> None:
    """00_*, 01_*, raw load, then all remaining sql files in sorted order."""
    files = sorted(SQL_DIR.glob("*.sql"))
    first = [p for p in files if p.name.startswith(("00_", "01_"))]
    rest = [p for p in files if p not in first]
    for name, secs in run_sql_files(conn, first).items():
        print(f"{name}: {secs:.2f}s")
    start = time.perf_counter()
    counts = load_raw(conn, old_csv, new_csv)
    print(f"load_raw: {counts} {time.perf_counter() - start:.2f}s")
    for name, secs in run_sql_files(conn, rest).items():
        print(f"{name}: {secs:.2f}s")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", choices=["fixture", "sample", "full"], required=True)
    ap.add_argument("--db", required=True, help="target database (must already exist)")
    args = ap.parse_args(argv)
    if args.source == "fixture":
        import tempfile
        sys.path.insert(0, str(ROOT / "tests" / "fixtures"))
        from build_fixtures import write_fixtures
        old_csv, new_csv = write_fixtures(Path(tempfile.mkdtemp()))
    elif args.source == "sample":
        old_csv, new_csv = ROOT / "data/sample/old_sample.csv", ROOT / "data/sample/new_sample.csv"
    else:
        raw = ROOT / "data" / "raw"
        old_csv, new_csv = raw / "apmc_prices_old_source.csv", raw / "apmc_prices_new_source.csv"
    with connect(args.db, autocommit=True) as conn:
        # session-level bulk-load tuning only (postgresql.conf is not touched)
        conn.execute("SET work_mem = '256MB'")
        conn.execute("SET maintenance_work_mem = '1GB'")
        build(conn, old_csv, new_csv)


if __name__ == "__main__":
    main()
