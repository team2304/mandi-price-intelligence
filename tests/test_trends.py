from decimal import Decimal

import psycopg

ONION_RED = "analytics.commodity_id('Onion'), analytics.variety_id('Onion','Red')"


def _rows(db, sql, params=None):
    cur = db.execute(sql, params or [])
    cols = [c.name for c in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def yoy_row(db, month_str):
    rows = _rows(db, f"select * from analytics.trend_yoy({ONION_RED}) where month = %s", [month_str])
    return rows[0]


def seasonality(db):
    return _rows(db, f"select * from analytics.seasonality({ONION_RED})")


def ranking(db, d_from, d_to):
    return _rows(db, f"select * from analytics.state_ranking({ONION_RED}, %s, %s) order by rank", [d_from, d_to])


def test_volume_weighted_national_month(db):
    assert yoy_row(db, "2025-07-01")["wavg_modal"] == Decimal("1967.5")       # (1870*1 + 2000*3) / 4

def test_yoy(db):
    assert yoy_row(db, "2025-03-01")["yoy_pct"] == Decimal("10.0")
    assert yoy_row(db, "2025-07-01")["yoy_pct"] == Decimal("15.7")

def test_yoy_null_without_prior_year(db):                 # Review Focus 4
    assert yoy_row(db, "2024-03-01")["yoy_pct"] is None

def test_gap_months_present_with_null(db):
    # no data Nov 2025 - Apr 2026: every gap month must exist as a row, with NULL wavg_modal
    for m in ["2025-11-01", "2025-12-01", "2026-01-01", "2026-02-01", "2026-03-01", "2026-04-01"]:
        rows = _rows(db, f"select * from analytics.trend_yoy({ONION_RED}) where month = %s", [m])
        assert len(rows) == 1, m
        assert rows[0]["wavg_modal"] is None, m

def test_seasonality(db):
    m3 = [r for r in seasonality(db) if r["calendar_month"] == 3][0]
    assert (m3["avg_modal"], m3["n_years"]) == (Decimal("1365"), 2)
    rows = seasonality(db)
    assert all(r["n_years"] >= 1 for r in rows)
    assert [r["n_years"] for r in rows if r["calendar_month"] == 11] == [1]   # only 2024-11 has data

def test_state_ranking(db):
    r = ranking(db, "2025-07-01", "2025-07-31")
    assert [(x["state_name"], x["rank"]) for x in r] == [("Karnataka", 1), ("Maharashtra", 2)]
    assert [x["wavg_modal"] for x in r] == [Decimal("2000"), Decimal("1870")]
    assert [x["quartile"] for x in r] == [1, 2]

def test_state_ranking_date_bounds_inclusive(db):
    assert len(ranking(db, "2025-07-15", "2025-07-15")) == 2       # both rows dated the 15th
    assert ranking(db, "2025-07-16", "2025-07-31") == []

def test_monthly_state_mv(db):
    rows = _rows(db, f"""select s.state_name, v.wavg_modal, v.n_reports
        from analytics.mv_monthly_state v join core.state s using (state_id)
        where v.commodity_id = analytics.commodity_id('Onion')
          and v.variety_id = analytics.variety_id('Onion','Red') and v.month = '2025-07-01'
        order by s.state_name""")
    assert [(r["state_name"], r["wavg_modal"], r["n_reports"]) for r in rows] == [
        ("Karnataka", Decimal("2000"), 1), ("Maharashtra", Decimal("1870"), 1)]

def _june(db, rows):
    out = []
    try:
        with db.transaction():
            out.extend(_june_ranking_inner(db, rows))
            raise psycopg.Rollback()
    except psycopg.Rollback:
        pass
    return out

def _june_ranking_inner(db, rows):
    for d, modal, arr in rows:
        db.execute("""insert into core.price_daily
            (price_date, mandi_id, commodity_id, variety_id, grade, arrival_tonnes, min_price, max_price, modal_price)
            select %s, (select mandi_id from core.mandi where core.norm_name(mandi_name)='gamma'),
                   analytics.commodity_id('Onion'), analytics.variety_id('Onion','Red'), 'FAQ', %s, %s, %s, %s""",
                   [d, arr, modal - 100, modal + 100, modal])
    return ranking(db, "2026-06-01", "2026-06-30")

def test_weighting_ignores_null_arrivals_when_some_positive(db):
    r = _june(db, [("2026-06-01", 1000, 1), ("2026-06-02", 3000, None)])
    assert [(x["state_name"], x["wavg_modal"]) for x in r] == [("Maharashtra", Decimal("1000"))]

def test_weighting_falls_back_to_plain_average_when_all_zero(db):
    r = _june(db, [("2026-06-01", 1000, 0), ("2026-06-02", 2000, 0)])
    assert [(x["state_name"], x["wavg_modal"]) for x in r] == [("Maharashtra", Decimal("1500"))]

def test_rollback_left_no_june_rows(db):
    assert db.execute("select count(*) from core.price_daily where price_date >= '2026-06-01'").fetchone()[0] == 0
