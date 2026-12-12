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


def test_all_tabs_render(app_at_fixture_db, db):
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert not at.exception, at.exception
    assert "Prices as of 31 May 2026" in at.caption[0].value
    assert len(at.tabs) == 3

    # Where to sell: Alpha / Onion / Red -> table with Beta APMC first and a headline
    crop = at.selectbox(key="ws_crop")
    crop.select(db.execute("select analytics.commodity_id('Onion')").fetchone()[0])
    at.run()
    home = at.selectbox(key="ws_home")
    home.select(db.execute("select mandi_id from core.mandi where core.norm_name(mandi_name)='alpha'").fetchone()[0])
    at.run()
    assert not at.exception, at.exception
    var = [s for s in at.selectbox if s.key and s.key.startswith("ws_var_")][0]
    assert "Red" in var.options and var.options[var.index] == "Red"
    assert any("Beta APMC" in s.value for s in at.success)
    assert len(at.dataframe) >= 1
    assert at.dataframe[0].value.iloc[0]["mandi_name"] == "Beta APMC"
    # Alerts tab: the fixture has exactly one alert; Trends tab: charts and ranking table render
    assert len(at.dataframe) >= 3
    assert len(at.dataframe[1].value) == 1
