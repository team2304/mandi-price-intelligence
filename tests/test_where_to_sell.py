from datetime import date, timedelta
from decimal import Decimal

import psycopg
import pytest


def wts(db, crop, variety, home, radius=100, cost=0):
    cid = db.execute("select analytics.commodity_id(%s)", [crop]).fetchone()[0]
    vid = db.execute("select analytics.variety_id(%s, %s)", [crop, variety]).fetchone()[0]
    mid = db.execute("select mandi_id from core.mandi where core.norm_name(mandi_name) = %s", [home]).fetchone()[0]
    cur = db.execute("select * from analytics.where_to_sell(%s, %s, %s, %s, %s, %s)",
                     [cid, vid, mid, radius, cost, date(2026, 5, 31)])
    cols = [d.name for d in cur.description]
    return [dict(zip(cols, row)) for row in cur.fetchall()]


def test_ranks_by_gain_within_radius(db):
    r = wts(db, "Onion", "Red", "alpha")
    assert [x["mandi_name"] for x in r] == ["Beta APMC", "Alpha Apmc"]       # Gamma 156.7 km excluded, Delta has no location
    assert (r[0]["distance_km"], r[0]["modal_price"], r[0]["price_gain"]) == (Decimal("52.2"), 2300, 300)
    assert r[0]["baseline_source"] == "home_mandi" and r[0]["baseline_price"] == 2000

def test_transport_cost_reduces_net_gain(db):
    assert wts(db, "Onion", "Red", "alpha", cost=2)[0]["net_gain"] == Decimal("195.51")   # 300 - round(2 * 52.2446, 2)

def test_bigger_radius_includes_gamma(db):
    assert wts(db, "Onion", "Red", "alpha", radius=200)[0]["mandi_name"] == "Gamma"

def test_district_median_baseline_when_home_has_no_recent_price(db):
    r = wts(db, "Potato", "Jyoti", "alpha")
    assert r[0]["baseline_source"] == "district_median" and r[0]["baseline_price"] == 1800
    assert [(x["mandi_name"], x["price_gain"]) for x in r] == [("Beta APMC", -100)]

def test_home_without_location_raises(db):                      # Review Focus 1
    with pytest.raises(psycopg.errors.RaiseException, match="has no location"):
        wts(db, "Onion", "Red", "delta")

def test_no_recent_prices_returns_empty(db):                    # Review Focus 2
    assert wts(db, "Wheat", "Lokwan", "alpha") == []            # the only wheat row was rejected


# --- window / NULL-baseline tests: rolled-back inserts on a private non-autocommit connection ---

import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from db import connect  # noqa: E402

FAR = date(2027, 1, 15)   # as_of far after the fixture data, so only the rows inserted by a test are in any window


@pytest.fixture
def tx(db):
    """Non-autocommit connection to the test DB; everything a test inserts is rolled back."""
    conn = connect(os.environ.get("MANDI_TEST_DB", "mandi_test"), autocommit=False)
    yield conn
    conn.rollback()
    conn.close()


def _ids(conn, home):
    cid = conn.execute("select analytics.commodity_id('Onion')").fetchone()[0]
    vid = conn.execute("select analytics.variety_id('Onion','Red')").fetchone()[0]
    mid = conn.execute("select mandi_id from core.mandi where core.norm_name(mandi_name)=%s", [home]).fetchone()[0]
    return cid, vid, mid


def _put(conn, mandi_id, cid, vid, day, modal):
    conn.execute("insert into core.price_daily values (%s,%s,%s,%s,'Faq',10,%s,%s,%s)",
                 [day, mandi_id, cid, vid, modal - 100, modal + 100, modal])


def _call(conn, cid, vid, mid, as_of, radius=100, cost=0):
    cur = conn.execute("select * from analytics.where_to_sell(%s,%s,%s,%s,%s,%s)", [cid, vid, mid, radius, cost, as_of])
    cols = [d.name for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def test_constant_history_gives_zero_vs_30d(db):
    assert [x["vs_30d_avg_pct"] for x in wts(db, "Onion", "Red", "alpha")] == [0, 0]


def test_null_baseline_orders_by_modal_desc(tx):
    cid, vid, alpha = _ids(tx, "alpha")
    # two new mandis ~19 km from Alpha in a brand-new district; Alpha and its district (Nashik) have no price
    did = tx.execute("insert into core.district (state_id, district_name) "
                     "select state_id, 'Newdist' from core.district limit 1 returning district_id").fetchone()[0]
    ids = [tx.execute("insert into core.mandi (district_id, mandi_name, latitude, longitude) "
                      "values (%s,%s,20.0,%s) returning mandi_id", [did, n, lon]).fetchone()[0]
           for n, lon in (("Xray", 74.2), ("Yankee", 74.3))]
    _put(tx, ids[0], cid, vid, FAR, 1500)
    _put(tx, ids[1], cid, vid, FAR, 1800)
    r = _call(tx, cid, vid, alpha, FAR)
    assert [x["mandi_name"] for x in r] == ["Yankee", "Xray"]
    assert [x["rank"] for x in r] == [1, 2]
    assert all(x["price_gain"] is None and x["net_gain"] is None and x["baseline_price"] is None
               and x["baseline_source"] is None for x in r)
    assert all(x["transport_cost"] is not None for x in r)


def test_latest_price_window_boundary(tx):
    cid, vid, alpha = _ids(tx, "alpha")
    beta = _ids(tx, "beta")[2]
    _put(tx, alpha, cid, vid, FAR - timedelta(6), 1000)     # as_of-6: inside the "latest" window
    _put(tx, beta, cid, vid, FAR - timedelta(7), 2000)      # as_of-7: outside, Beta must not appear
    r = _call(tx, cid, vid, alpha, FAR)
    assert [x["mandi_name"] for x in r] == ["Alpha Apmc"]
    assert r[0]["report_date"] == FAR - timedelta(6) and r[0]["modal_price"] == 1000


def test_30_day_average_window_boundary(tx):
    cid, vid, alpha = _ids(tx, "alpha")
    _put(tx, alpha, cid, vid, FAR - timedelta(30), 9999)    # as_of-30: excluded from the average
    _put(tx, alpha, cid, vid, FAR - timedelta(29), 1300)    # as_of-29: included
    _put(tx, alpha, cid, vid, FAR - timedelta(6), 1000)     # latest
    r = _call(tx, cid, vid, alpha, FAR)
    assert r[0]["vs_30d_avg_pct"] == Decimal("-13.0")       # (1000 - 1150) / 1150 * 100 = -13.04
