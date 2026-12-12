import run_pipeline


def test_late_rejects(db):
    rows = dict(db.execute("select reason, count(*) from staging.rejected_rows group by reason").fetchall())
    assert rows["implausible_price"] == 1 and rows["duplicate"] == 1


def test_every_raw_row_is_loaded_or_rejected(db):
    raw = db.execute("select (select count(*) from staging.raw_old) + (select count(*) from staging.raw_new)").fetchone()[0]
    out = db.execute("select (select count(*) from core.price_daily) + (select count(*) from staging.rejected_rows)").fetchone()[0]
    assert raw == out


def test_rows_land_in_year_partitions(db):
    assert db.execute("select count(*) from core.price_daily_2026").fetchone()[0] > 0
    assert db.execute("select count(*) from core.price_daily_default").fetchone()[0] == 0


def test_rebuild_is_idempotent(db, fixture_paths):      # Review Focus 5
    before = db.execute("select step, n from staging.load_report order by step").fetchall()
    run_pipeline.build(db, *fixture_paths)
    assert db.execute("select step, n from staging.load_report order by step").fetchall() == before
