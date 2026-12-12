from datetime import date
from decimal import Decimal

import pandas as pd
import psycopg
import pytest

import queries as q


def _ids(db, crop="Onion", variety="Red", home="alpha"):
    cid = db.execute("select analytics.commodity_id(%s)", [crop]).fetchone()[0]
    vid = db.execute("select analytics.variety_id(%s, %s)", [crop, variety]).fetchone()[0]
    mid = db.execute("select mandi_id from core.mandi where core.norm_name(mandi_name) = %s", [home]).fetchone()[0]
    return cid, vid, mid


def test_data_max_date(db):
    assert q.data_max_date(db) == date(2026, 5, 31)


def test_lookups(db):
    cid, vid, mid = _ids(db)
    assert "Onion" in set(q.commodities(db)["commodity_name"])
    assert "Red" in set(q.varieties(db, cid)["variety_name"])
    assert q.default_variety(db, cid, mid) == vid


def test_varieties_by_activity(db):
    cid = _ids(db)[0]
    assert q.varieties_by_activity(db, cid).iloc[0]["variety_name"] == "Red"


def test_commodities_most_active_first(db):
    assert q.commodities(db).iloc[0]["commodity_name"] == "Onion"


def test_mandis_with_location_excludes_delta(db):
    df = q.mandis_with_location(db, _ids(db)[0])
    assert isinstance(df, pd.DataFrame)
    assert not df["label"].str.contains("Delta").any()
    assert df["label"].str.contains("Alpha Apmc").any()


def test_where_to_sell_first_is_beta(db):
    cid, vid, mid = _ids(db)
    df = q.where_to_sell(db, cid, vid, mid, 100, 0)
    assert isinstance(df, pd.DataFrame)
    assert df.iloc[0]["mandi_name"] == "Beta APMC"
    assert df.iloc[0]["net_gain"] == 300
    assert df.iloc[0]["baseline_price"] == 2000
    assert df.iloc[0]["baseline_source"] == "home_mandi"


def test_where_to_sell_home_without_location_raises(db):
    cid, vid, _ = _ids(db)
    delta = db.execute("select mandi_id from core.mandi where latitude is null order by mandi_id limit 1").fetchone()[0]
    with pytest.raises(psycopg.errors.RaiseException, match="has no location"):
        q.where_to_sell(db, cid, vid, delta, 100, 0)


def test_price_alerts_one_row(db):
    df = q.price_alerts(db)
    assert len(df) == 1
    row = df.iloc[0]
    assert (row["mandi_name"], row["direction"], row["z_score"]) == ("Alpha Apmc", "spike", Decimal("6.88"))


def test_trend_yoy_row(db):
    cid, vid, _ = _ids(db)
    df = q.trend_yoy(db, cid, vid)
    row = df[df["month"] == date(2025, 7, 1)].iloc[0]
    assert row["wavg_modal"] == Decimal("1967.5")


def test_seasonality_and_ranking(db):
    cid, vid, _ = _ids(db)
    assert len(q.seasonality(db, cid, vid)) > 0
    assert len(q.state_ranking(db, cid, vid, date(2025, 1, 1), date(2026, 5, 31))) > 0
