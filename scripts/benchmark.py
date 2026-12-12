"""Capture EXPLAIN ANALYZE evidence for the three main queries via auto_explain.

    python scripts/benchmark.py --phase {before,after} [--db mandi]

Each query runs 5 times; nested plans are captured from server notices and written to
docs/perf/<phase>_<query>.txt together with the 5 timings and their median.
"""
import argparse
import statistics
import time
from pathlib import Path

from db import connect

OUT = Path(__file__).resolve().parent.parent / "docs" / "perf"
RUNS = 5

# Home mandi: norm_name 'lasalgaon' (prefer Nashik district); fallback = Nashik mandi with most Onion rows.
HOME_SQL = """
SELECT m.mandi_id, m.mandi_name, d.district_name FROM core.mandi m
JOIN core.district d USING (district_id)
WHERE core.norm_name(m.mandi_name) = 'lasalgaon'
ORDER BY (d.district_name ILIKE 'nashik') DESC, m.mandi_id LIMIT 1
"""
HOME_FALLBACK_SQL = """
SELECT m.mandi_id, m.mandi_name, d.district_name FROM core.mandi m
JOIN core.district d USING (district_id)
JOIN core.price_daily p USING (mandi_id)
WHERE d.district_name ILIKE 'nashik' AND p.commodity_id = analytics.commodity_id('Onion')
GROUP BY 1, 2, 3 ORDER BY count(*) DESC LIMIT 1
"""


def queries(conn):
    home = conn.execute(HOME_SQL).fetchone()
    note = "home mandi matched norm_name = 'lasalgaon'"
    if home is None:
        home = conn.execute(HOME_FALLBACK_SQL).fetchone()
        note = "no 'lasalgaon' mandi; fallback = Nashik mandi with most Onion rows"
    note += f": mandi_id={home[0]} {home[1]} ({home[2]})"
    onion = conn.execute("SELECT analytics.commodity_id('Onion')").fetchone()[0]
    variety = conn.execute("SELECT analytics.default_variety(%s, %s)", (onion, home[0])).fetchone()[0]
    return note, {
        "f1_where_to_sell": (
            "SELECT * FROM analytics.where_to_sell_core(%s, %s, %s, 100)", (onion, variety, home[0])),
        "f2_price_alerts": ("SELECT * FROM analytics.price_alerts()", ()),
        "f3_state_ranking": (
            "SELECT * FROM analytics.state_ranking(%s, %s, DATE '2025-01-01', DATE '2025-12-31')",
            (onion, variety)),
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", choices=["before", "after"], required=True)
    ap.add_argument("--db", default="mandi")
    args = ap.parse_args(argv)
    OUT.mkdir(parents=True, exist_ok=True)
    with connect(args.db, autocommit=True) as conn:
        notes = []
        conn.add_notice_handler(lambda d: notes.append(d.message_primary))
        note, qs = queries(conn)
        conn.execute("LOAD 'auto_explain'")
        for guc, val in [("log_min_duration", "0"), ("log_analyze", "on"), ("log_buffers", "on"),
                         ("log_nested_statements", "on"), ("log_level", "notice"),
                         ("log_timing", "on")]:
            conn.execute(f"SET auto_explain.{guc} = '{val}'")
        for name, (sql, params) in qs.items():
            times, plans, rows = [], [], 0
            for i in range(RUNS):
                notes.clear()
                t = time.perf_counter()
                rows = len(conn.execute(sql, params).fetchall())
                times.append((time.perf_counter() - t) * 1000)
                if i == RUNS - 1:
                    plans = list(notes)
            med = statistics.median(times)
            text = [f"phase: {args.phase}", f"query: {name}", f"sql: {sql}  params={params}", note,
                    f"rows returned: {rows}",
                    "timings_ms: " + ", ".join(f"{x:.1f}" for x in times),
                    f"median_ms: {med:.1f}", "", "== auto_explain plans (last run) =="]
            text += [p + "\n" for p in plans]
            (OUT / f"{args.phase}_{name}.txt").write_text("\n".join(text), encoding="utf-8")
            print(f"{name}: median {med:.1f} ms, rows {rows}")


if __name__ == "__main__":
    main()
