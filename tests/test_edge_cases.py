"""Edge cases for unification and matching, run on a small extra database whose
CSVs are the shared fixtures plus a few appended rows (fixture files are untouched)."""
import os
import sys

import pytest

from db import connect
from build_fixtures import write_fixtures
from run_pipeline import build

OLD_TAIL = [  # id 9001+ ; columns follow the old header
    "9001,2024-02-10,Maharashtra,27,Nashik,516,Zulu,70001,,,Veg,Okra,Green,,5,Tonnes,100,200,150,Rs/Quintal",
    "9002,2025-02-30,Maharashtra,27,Nashik,516,Zulu,70001,,,Veg,Okra,Green,,5,Tonnes,100,200,150,Rs/Quintal",
    "9003,garbage,Maharashtra,27,Nashik,516,Zulu,70001,,,Veg,Okra,Green,,5,Tonnes,100,200,150,Rs/Quintal",
    "9004,2024-02-11,Maharashtra,27,,516,Zulu,70001,,,Veg,Okra,Green,,5,Tonnes,100,200,150,Rs/Quintal",
    "9005,2024-02-12,Maharashtra,27,Nashik,516,Zulu,70001,,,Veg,Okra,Green,,5,Nos,100,200,150,Rs/Quintal",
    "9006,2024-02-12,Maharashtra,27,Nashik,516,Apmc,70002,,,Veg,Okra,Green,,5,Tonnes,100,200,150,Rs/Quintal",
]
NEW_TAIL = [  # id 9001+ ; columns follow the new header
    "9001,2026-05-01,Maharashtra,27,Nashik,516,Market Yard,2002,APMC,1980,,,Okra,9,Green,Faq,5,Metric Tonnes,100,200,150,Rs./Quintal",
]


@pytest.fixture(scope="module")
def edge(tmp_path_factory):
    name = os.environ.get("MANDI_TEST_DB", "mandi_test") + "_edge"
    with connect("postgres", autocommit=True) as admin:
        admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        admin.execute(f'CREATE DATABASE "{name}"')
    old_csv, new_csv = write_fixtures(tmp_path_factory.mktemp("edge"))
    for path, rows in ((old_csv, OLD_TAIL), (new_csv, NEW_TAIL)):
        text = path.read_text(encoding="utf-8")
        sep = "" if text.endswith("\n") else "\n"
        path.write_text(text + sep + "\n".join(rows) + "\n", encoding="utf-8", newline="")
    conn = connect(name, autocommit=True)
    build(conn, old_csv, new_csv)
    yield conn
    conn.close()


@pytest.mark.parametrize("raw,expected", [
    ("2025-02-30", None), ("2025-04-31", None), ("0000-01-01", None), ("garbage", None),
    ("", None), ("1999-12-31", None), ("2025-10-26", "2025-10-26")])
def test_to_date_safe(db, raw, expected):
    got = db.execute("select core.to_date_safe(%s)::text", [raw]).fetchone()[0]
    assert got == expected


def reasons(conn, ids):
    return dict(conn.execute("select source_row_id, reason from staging.rejected_rows "
                             "where source='old' and source_row_id = any(%s)", [ids]).fetchall())


def test_bad_dates_and_null_district_name_become_missing_key(edge):
    assert reasons(edge, [9001, 9002, 9003, 9004, 9005]) == {
        9002: "missing_key", 9003: "missing_key", 9004: "missing_key"}


def test_non_tonne_arrival_is_null_but_row_kept(edge):
    v = edge.execute("select arrival_tonnes from staging.unified where source='old' and source_row_id=9005").fetchone()
    assert v == (None,)
    v = edge.execute("select arrival_tonnes from staging.unified where source='old' and source_row_id=9001").fetchone()
    assert v == (5,)


def test_empty_norm_name_never_matches(edge):
    # old 'Apmc' and new 'Market Yard' both normalise to '' in the same state: stay separate.
    rows = edge.execute("""select old_code, new_code from core.mandi
                           where old_code = '70002' or new_code = '2002' order by 1 nulls last""").fetchall()
    assert rows == [("70002", None), (None, "2002")]


@pytest.mark.parametrize("fixture", ["db", "edge"])
def test_every_raw_row_is_unified_or_rejected(request, fixture):
    c = request.getfixturevalue(fixture)
    total = c.execute("select (select count(*) from staging.raw_old)+(select count(*) from staging.raw_new)").fetchone()[0]
    kept = c.execute("select (select count(*) from staging.unified)+(select count(*) from staging.rejected_rows where reason not in ('implausible_price','duplicate'))").fetchone()[0]
    assert total == kept


def test_to_date_safe_survives_parallel_plans(db):
    """Regression: a plpgsql EXCEPTION handler turned valid dates into NULL in parallel workers."""
    with db.transaction():
        for g in ("parallel_setup_cost", "parallel_tuple_cost", "min_parallel_table_scan_size"):
            db.execute(f"set local {g} = 0")
        db.execute("""create temp table t2 on commit drop as
            select 'old' s, core.to_date_safe(report_date) d from staging.raw_old
            union all select 'new', core.to_date_safe(date) from staging.raw_new""")
        assert db.execute("select count(*) from t2 where d is null").fetchone()[0] == 0
