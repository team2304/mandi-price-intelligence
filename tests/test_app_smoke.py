"""Smoke-test the Streamlit app against the fixture database using streamlit's AppTest."""
import importlib
import os
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parent.parent / "app" / "streamlit_app.py")


@pytest.fixture()
def app_at_fixture_db(db, monkeypatch):
    dsn = f"host=localhost port=5432 dbname={db.info.dbname} user=postgres password=postgres"
    monkeypatch.setenv("MANDI_DSN", dsn)
    import db as dbmod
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


def test_no_recent_reports_shows_info(app_at_fixture_db, db):
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.slider(key="ws_radius").set_value(25)   # nothing but the home mandi itself is in range
    at.selectbox(key="ws_home").select(_id(db, "select mandi_id from core.mandi where core.norm_name(mandi_name)='alpha'"))
    at.selectbox(key="ws_crop").select(_id(db, "select analytics.commodity_id('Potato')"))
    at.run()
    assert not at.exception, at.exception
    msgs = [i.value for i in at.info] + [w.value for w in at.warning] + [s.value for s in at.success]
    assert any("No reports in the last 7 days" in m or "already the best option" in m for m in msgs), msgs
