def test_commodities_by_activity_most_reports_first(db):
    rows = db.execute("select * from analytics.commodities_by_activity()").fetchall()
    assert rows[0][1] == "Onion" and rows[0][2] == 22
    assert [r[2] for r in rows] == sorted((r[2] for r in rows), reverse=True)
    assert len(rows) == 3


def test_commodities_by_activity_includes_zero_report_crops_last(db):
    rows = db.execute("select * from analytics.commodities_by_activity('2020-01-01')").fetchall()
    assert len(rows) == 3 and all(r[2] == 0 for r in rows)
    assert [r[1] for r in rows] == sorted(r[1] for r in rows)


def test_home_mandis_for_onion(db):
    rows = db.execute("select * from analytics.home_mandis_for(analytics.commodity_id('Onion'))").fetchall()
    labels = [r[1] for r in rows]
    assert not any("Delta" in l for l in labels)
    assert rows[0][2] == 7 and labels[0].startswith("Alpha Apmc")
    assert [r[2] for r in rows] == sorted((r[2] for r in rows), reverse=True)


def test_varieties_by_activity_most_rows_first(db):
    cid = db.execute("select analytics.commodity_id('Onion')").fetchone()[0]
    rows = db.execute("select * from analytics.varieties_by_activity(%s)", [cid]).fetchall()
    assert [r[1] for r in rows] == ["Red", "White"]        # Red has hundreds of rows, White one (rejected -> 0)
    pid = db.execute("select analytics.commodity_id('Potato')").fetchone()[0]
    names = [r[1] for r in db.execute("select * from analytics.varieties_by_activity(%s)", [pid]).fetchall()]
    assert names == ["Pukhraj", "Jyoti"]   # Pukhraj 11 rows (N12) > Jyoti 10


def test_varieties_by_activity_counts_non_increasing(db):
    for crop in ("Onion", "Potato", "Tomato"):
        cid = db.execute("select analytics.commodity_id(%s)", [crop]).fetchone()[0]
        counts = [r[0] for r in db.execute("""
            select (select count(*) from core.price_daily p where p.variety_id = a.variety_id)
            from analytics.varieties_by_activity(%s) a""", [cid]).fetchall()]
        assert counts == sorted(counts, reverse=True)
