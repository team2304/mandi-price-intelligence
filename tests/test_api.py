import pytest
from fastapi.testclient import TestClient

import server
from db import connect
from server import app, get_conn


@pytest.fixture
def calls():
    return []


class CountingConn:
    """Proxy that records every statement sent to the database."""

    def __init__(self, conn, calls):
        self._conn, self._calls = conn, calls

    def execute(self, *args, **kwargs):
        self._calls.append(args[0])
        return self._conn.execute(*args, **kwargs)


@pytest.fixture
def client(db, calls):
    def override():
        conn = connect(db.info.dbname, autocommit=True)
        try:
            yield CountingConn(conn, calls)
        finally:
            conn.close()

    app.dependency_overrides[get_conn] = override
    server.clear_cache()
    yield TestClient(app)
    app.dependency_overrides.clear()
    server.clear_cache()


def _ids(db, crop="Onion", variety="Red", home="alpha"):
    cid = db.execute("select analytics.commodity_id(%s)", [crop]).fetchone()[0]
    vid = db.execute("select analytics.variety_id(%s, %s)", [crop, variety]).fetchone()[0]
    mid = db.execute("select mandi_id from core.mandi where core.norm_name(mandi_name) = %s", [home]).fetchone()[0]
    return cid, vid, mid


def test_meta(client):
    assert client.get("/api/meta").json() == {"as_of": "2026-05-31"}


def test_lookups(client, db):
    cid, vid, mid = _ids(db)
    assert client.get("/api/commodities").json()[0]["commodity_name"] == "Onion"
    assert any(m["mandi_id"] == mid for m in client.get(f"/api/markets?commodity_id={cid}").json())
    assert client.get("/api/states").json()
    assert client.get(f"/api/varieties?commodity_id={cid}").json()[0]["variety_name"] == "Red"


def test_where_to_sell_json(client, db):
    cid, vid, mid = _ids(db)
    r = client.get("/api/where-to-sell", params=dict(commodity_id=cid, variety_id=vid, mandi_id=mid, radius_km=100, cost=0))
    assert r.status_code == 200
    first = r.json()[0]
    assert first["mandi_name"] == "Beta APMC"
    assert first["net_gain"] == 300
    assert first["latitude"] == 20.0


def test_where_to_sell_home_without_location_400(client, db):
    cid, vid, mid = _ids(db, home="delta")
    r = client.get("/api/where-to-sell", params=dict(commodity_id=cid, variety_id=vid, mandi_id=mid, radius_km=100, cost=0))
    assert r.status_code == 400
    assert "has no location" in r.json()["detail"]


@pytest.mark.parametrize("override", [
    dict(radius_km=10), dict(radius_km=400), dict(cost=-1), dict(commodity_id="abc"), dict(mandi_id=None),
])
def test_bad_params_422(client, db, override):
    cid, vid, mid = _ids(db)
    params = dict(commodity_id=cid, variety_id=vid, mandi_id=mid, radius_km=100, cost=0)
    params.update(override)
    params = {k: v for k, v in params.items() if v is not None}
    assert client.get("/api/where-to-sell", params=params).status_code == 422


def test_varieties_near_and_wider_radius(client, db):
    cid, vid, mid = _ids(db)
    rows = client.get("/api/varieties-near", params=dict(commodity_id=cid, mandi_id=mid, radius_km=100)).json()
    assert rows[0]["variety_name"] == "Red" and rows[0]["markets"] == 2
    wcid = 999999  # a crop with no reported rows (the fixture's only Wheat row is rejected)
    assert client.get("/api/wider-radius", params=dict(commodity_id=wcid, mandi_id=mid)).json() == {"radius_km": None}


def test_varieties_near_empty_is_200_and_empty_list(client, db):
    potato = db.execute("select analytics.commodity_id('Potato')").fetchone()[0]
    mid = _ids(db)[2]
    r = client.get("/api/varieties-near", params=dict(commodity_id=potato, mandi_id=mid, radius_km=25))
    assert r.status_code == 200 and r.json() == []  # nearest Potato report is at Beta, 52.2 km away


def test_alerts_filter_without_rows_is_empty_list(client, db):
    alert = client.get("/api/alerts").json()[0]  # the fixture's one alert
    other = next(c["commodity_id"] for c in client.get("/api/commodities").json()
                 if c["commodity_name"] != alert["commodity_name"])
    r = client.get("/api/alerts", params=dict(commodity_id=other))
    assert r.status_code == 200 and r.json() == []


def test_market_location_404(client):
    assert client.get("/api/markets/2147483647").status_code == 404


@pytest.mark.parametrize("url", [
    "/api/markets/-1", "/api/markets/99999999999", "/api/markets?commodity_id=99999999999",
    "/api/varieties?commodity_id=0", "/api/alerts?state_id=99999999999",
    "/api/varieties-near?commodity_id=1&mandi_id=99999999999&radius_km=100",
])
def test_out_of_range_ids_422(client, url):
    r = client.get(url)
    assert r.status_code == 422 and "detail" in r.json()


def test_sql_data_error_maps_to_400(client):
    @app.get("/api/_boom")
    def boom(conn=server.Depends(get_conn)):
        conn.execute("select 99999999999::int")

    r = client.get("/api/_boom")
    assert r.status_code == 400 and "out of range" in r.json()["detail"]


def test_alerts_has_pct_and_is_cached(client, calls):
    first = client.get("/api/alerts").json()
    assert len(first) == 1 and "pct_vs_mean" in first[0]
    n = len(calls)
    assert client.get("/api/alerts").json() == first
    assert len(calls) == n


def test_names_round_trip_literally(client, db):
    mid = db.execute("select mandi_id from core.mandi where mandi_name like '%(F&V)%'").fetchone()[0]
    assert "(F&V)" in client.get(f"/api/markets/{mid}").json()["label"]


def test_index_served(client):
    r = client.get("/")
    assert r.status_code == 200 and "text/html" in r.headers["content-type"]
    assert "Mandi Khata" in r.text


def test_trends_endpoints(client, db):
    cid, vid, _ = _ids(db)
    p = dict(commodity_id=cid, variety_id=vid)
    yoy = client.get("/api/trends/yoy", params=p).json()
    row = next(r for r in yoy if str(r["month"]).startswith("2025-07-01"))
    assert row["wavg_modal"] == 1967.5
    assert client.get("/api/trends/seasonality", params=p).json()
    assert client.get("/api/trends/state-ranking", params=dict(p, date_from="2025-01-01", date_to="2026-05-31")).json()
