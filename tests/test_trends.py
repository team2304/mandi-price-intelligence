from decimal import Decimal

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
    assert yoy_row(db, "2025-12-01")["wavg_modal"] is None   # no data Nov 2025 – Apr 2026

def test_seasonality(db):
    m3 = [r for r in seasonality(db) if r["calendar_month"] == 3][0]
    assert (m3["avg_modal"], m3["n_years"]) == (Decimal("1365"), 2)

def test_state_ranking(db):
    r = ranking(db, "2025-07-01", "2025-07-31")
    assert [(x["state_name"], x["rank"]) for x in r] == [("Karnataka", 1), ("Maharashtra", 2)]
