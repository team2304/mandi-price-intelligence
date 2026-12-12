from datetime import date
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
