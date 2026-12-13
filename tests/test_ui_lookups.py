from datetime import date

AS_OF = date(2026, 5, 31)


def _ids(conn, crop, home, variety=None):
    cid = conn.execute("select analytics.commodity_id(%s)", [crop]).fetchone()[0]
    vid = conn.execute("select analytics.variety_id(%s, %s)", [crop, variety]).fetchone()[0] if variety else None
    mid = conn.execute("select mandi_id from core.mandi where core.norm_name(mandi_name) = %s", [home]).fetchone()[0]
    return cid, vid, mid


def _rows(cur):
    cols = [d.name for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def near(conn, crop, home, radius):
    cid, _, mid = _ids(conn, crop, home)
    return _rows(conn.execute("select * from analytics.varieties_near(%s, %s, %s, %s)", [cid, mid, radius, AS_OF]))


def smallest(conn, crop, home):
    cid, _, mid = _ids(conn, crop, home)
    return conn.execute("select analytics.smallest_radius_with_data(%s, %s, p_as_of => %s)",
                        [cid, mid, AS_OF]).fetchone()[0]


def test_varieties_near_counts_markets_in_radius(db):
    r = near(db, "Onion", "alpha", 100)
    assert r[0]["variety_name"] == "Red" and r[0]["markets"] == 2


def test_varieties_near_bigger_radius_adds_gamma(db):
    assert near(db, "Onion", "alpha", 200)[0]["markets"] == 3


def test_varieties_near_excludes_stale(db):
    assert all(x["variety_name"] != "Lokwan" for x in near(db, "Wheat", "alpha", 300))


def test_varieties_near_excludes_unlocated_market(tx):
    cid, _, alpha = _ids(tx, "Onion", "alpha")
    delta = _ids(tx, "Onion", "delta")[2]
    vid = tx.execute("insert into core.variety (commodity_id, variety_name) values (%s, 'Zed') returning variety_id",
                     [cid]).fetchone()[0]
    tx.execute("insert into core.price_daily values (%s,%s,%s,%s,'Faq',10,900,1100,1000)", [AS_OF, delta, cid, vid])
    names = [x["variety_name"] for x in near(tx, "Onion", "alpha", 300)]
    assert "Zed" not in names and "Red" in names


def test_varieties_near_ties_sorted_by_name(tx):
    # Two varieties with one market each (Alpha): equal counts fall back to alphabetical order.
    # "Zulu" is inserted first so neither insertion nor id order matches the expected order.
    cid, _, alpha = _ids(tx, "Onion", "alpha")
    for name in ("Zulu", "Able"):
        vid = tx.execute("insert into core.variety (commodity_id, variety_name) values (%s, %s) returning variety_id",
                         [cid, name]).fetchone()[0]
        tx.execute("insert into core.price_daily values (%s,%s,%s,%s,'Faq',10,900,1100,1000)", [AS_OF, alpha, cid, vid])
    rows = near(tx, "Onion", "alpha", 100)
    assert [x["markets"] for x in rows] == sorted((x["markets"] for x in rows), reverse=True)
    assert [x["variety_name"] for x in rows if x["variety_name"] in ("Zulu", "Able")] == ["Able", "Zulu"]
    assert {x["markets"] for x in rows if x["variety_name"] in ("Zulu", "Able")} == {1}


def test_varieties_near_home_without_location_is_empty(db):
    assert near(db, "Onion", "delta", 300) == []


def test_smallest_radius(db):
    assert smallest(db, "Onion", "alpha") == 25       # Alpha itself reports Onion/Red at 0 km
    assert smallest(db, "Potato", "alpha") == 100     # Jyoti only at Beta, 52.2 km
    assert smallest(db, "Wheat", "alpha") is None


def test_mandi_location(db):
    mid = _ids(db, "Onion", "alpha")[2]
    r = _rows(db.execute("select * from analytics.mandi_location(%s)", [mid]))[0]
    assert r["latitude"] == 20.0 and r["longitude"] == 74.0 and r["label"].startswith("Alpha Apmc, Nashik, ")
    delta = _ids(db, "Onion", "delta")[2]
    assert _rows(db.execute("select * from analytics.mandi_location(%s)", [delta]))[0]["latitude"] is None
    assert _rows(db.execute("select * from analytics.mandi_location(-1)")) == []


def test_where_to_sell_has_coordinates(db):
    cid, vid, mid = _ids(db, "Onion", "alpha", "Red")
    r = _rows(db.execute("select * from analytics.where_to_sell(%s,%s,%s,100,0,%s)", [cid, vid, mid, AS_OF]))
    beta = next(x for x in r if x["mandi_name"] == "Beta APMC")
    assert beta["latitude"] == 20.0 and beta["longitude"] == 74.5


def test_price_alerts_pct_vs_mean(db):
    r = _rows(db.execute("select * from analytics.price_alerts(%s)", [AS_OF]))
    assert len(r) == 1
    x = r[0]
    assert x["pct_vs_mean"] == round((x["modal_price"] - x["mean_30d"]) / x["mean_30d"] * 100, 1)
