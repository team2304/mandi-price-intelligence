"""Smoke-test the Streamlit app against the fixture database using streamlit's AppTest."""
import importlib
import os
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parent.parent / "app" / "streamlit_app.py")


@pytest.fixture()
def app_at_fixture_db(db, monkeypatch):
    import db as dbmod
    from psycopg.conninfo import make_conninfo
    dsn = make_conninfo(dbmod.DSN, dbname=db.info.dbname)   # same host/user/password as every other test
    monkeypatch.setenv("MANDI_DSN", dsn)
    monkeypatch.setattr(dbmod, "DSN", dsn)
    import streamlit as st
    st.cache_resource.clear()
    st.cache_data.clear()
    yield
    st.cache_resource.clear()
    st.cache_data.clear()


def _id(db, sql, *params):
    return db.execute(sql, params).fetchone()[0]


def _frames(at, col):
    return [d.value for d in at.dataframe if col in d.value.columns]


def test_all_tabs_render(app_at_fixture_db, db):
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert not at.exception, at.exception
    assert "Prices as of 31 May 2026" in at.caption[0].value
    assert len(at.tabs) == 3

    # Defaults land on the most active crop (Onion) with data, not an empty state
    assert at.selectbox(key="ws_crop").options[0] == "Onion"
    assert at.selectbox(key="ws_crop").index == 0

    # Where to sell: Alpha / Onion / Red -> Beta APMC first, headline +300
    at.selectbox(key="ws_home").select(_id(db, "select mandi_id from core.mandi where core.norm_name(mandi_name)='alpha'"))
    at.run()
    assert not at.exception, at.exception
    var = [s for s in at.selectbox if s.key and s.key.startswith("ws_var_")][0]
    assert var.options[var.index] == "Red"
    assert any("Selling at Beta APMC instead of your home mandi = +\u20b9300/quintal" in s.value for s in at.success)
    assert any("home mandi's latest price" in c.value for c in at.caption)
    wts = _frames(at, "net_gain")
    assert len(wts) == 1 and wts[0].iloc[0]["mandi_name"] == "Beta APMC"

    # Alerts tab: exactly one alert
    alerts = _frames(at, "z_score")
    assert len(alerts) == 1 and len(alerts[0]) == 1

    # Trends tab: both charts and the ranking table render
    # st.line_chart / st.bar_chart both surface as vega_lite_chart in AppTest (no dedicated accessor)
    assert len(at.get("vega_lite_chart")) == 2
    assert len(_frames(at, "quartile")) == 1


def _messages(at):
    return [i.value for i in at.info] + [w.value for w in at.warning] + [s.value for s in at.success]


def test_no_recent_reports_shows_info(app_at_fixture_db, db):
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.slider(key="ws_radius").set_value(25)   # Alpha's last Potato report is 21 days old; nothing else is within 25 km
    at.selectbox(key="ws_home").select(_id(db, "select mandi_id from core.mandi where core.norm_name(mandi_name)='alpha'"))
    at.selectbox(key="ws_crop").select(_id(db, "select analytics.commodity_id('Potato')"))
    at.run()
    assert not at.exception, at.exception
    assert any(i.value == "No reports in the last 7 days for this crop within 25 km." for i in at.info), _messages(at)
    assert not at.success


def test_no_baseline_shows_ranked_table_without_gain_sentence(app_at_fixture_db, db):
    """Home mandi and its district have no recent price: no 'best option' claim, no crash, rows ranked by price."""
    cid = _id(db, "select analytics.commodity_id('Onion')")
    vid = _id(db, "select analytics.variety_id('Onion','Red')")
    sid = _id(db, "select state_id from core.state where state_name = 'Maharashtra'")
    ids = []
    try:
        # two new districts: the home mandi sits alone in one (no price), a priced mandi ~21 km away in the other
        for name, lon in (("Homeless", 70.0), ("Candidate", 70.2)):
            did = _id(db, "insert into core.district (state_id, district_name) values (%s, %s) returning district_id", sid, name)
            mid = _id(db, "insert into core.mandi (district_id, mandi_name, latitude, longitude) values (%s, %s, 20.0, %s) returning mandi_id",
                      did, name, lon)
            ids.append((did, mid))
        db.execute("insert into core.price_daily values ('2026-05-31', %s, %s, %s, 'Faq', 10, 1400, 1600, 1500)", (ids[1][1], cid, vid))
        import streamlit as st
        st.cache_data.clear()
        at = AppTest.from_file(APP, default_timeout=30).run()
        at.selectbox(key="ws_home").select(ids[0][1])
        at.run()
        var = [s for s in at.selectbox if s.key and s.key.startswith("ws_var_")][0]
        var.select(vid)
        at.run()
        assert not at.exception, at.exception
        assert [i.value for i in at.info] == ["No recent price at your home mandi or in its district, "
                                              "so gains cannot be computed; mandis are ranked by price."]
        assert not at.success
        assert not any(c.value.startswith("Baseline:") for c in at.caption)
        frames = _frames(at, "net_gain")
        assert len(frames) == 1 and frames[0]["mandi_name"].tolist() == ["Candidate"]
    finally:
        for did, mid in ids:
            db.execute("delete from core.price_daily where mandi_id = %s", (mid,))
            db.execute("delete from core.mandi where mandi_id = %s", (mid,))
            db.execute("delete from core.district where district_id = %s", (did,))
