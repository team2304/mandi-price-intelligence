from datetime import date, timedelta
from decimal import Decimal

import pytest

FAR = date(2027, 1, 15)   # as_of far after the fixture data, so only the rows a test inserts are in any window


def alerts(db, commodity=None, state=None):
    cid = db.execute("select analytics.commodity_id(%s)", [commodity]).fetchone()[0] if commodity else None
    sid = db.execute("select state_id from core.state where state_name = %s", [state]).fetchone()[0] if state else None
    cur = db.execute("select * from analytics.price_alerts(date '2026-05-31', %s, %s)", [sid, cid])
    cols = [d.name for d in cur.description]
    return [dict(zip(cols, row)) for row in cur.fetchall()]


def test_spike_flagged(db):
    r = alerts(db)                                   # as_of 2026-05-31
    assert [(x["mandi_name"], x["commodity_name"], x["direction"]) for x in r] == [("Alpha Apmc", "Tomato", "spike")]
    assert r[0]["z_score"] == Decimal("6.88") and r[0]["n_obs"] == 30 and round(r[0]["mean_30d"]) == 1050


def test_too_few_observations_not_flagged(db):       # N7: Beta, 6 observations
    assert all(x["mandi_name"] != "Beta APMC" for x in alerts(db))


def test_flat_history_not_flagged(db):               # Review Focus 3, N8
    assert all(x["mandi_name"] != "Gamma" for x in alerts(db))


def test_filters(db):
    assert alerts(db, commodity="Onion") == []
    assert len(alerts(db, state="Maharashtra")) == 1
    assert alerts(db, state="Karnataka") == []


def test_crash_classified(tx):
    # rolled-back series: 12 days alternating 1000/1100 (n = 12, sd > 0), then a modal far below the mean
    cid = tx.execute("select analytics.commodity_id('Onion')").fetchone()[0]
    vid = tx.execute("select analytics.variety_id('Onion','Red')").fetchone()[0]
    did = tx.execute("select district_id from core.district limit 1").fetchone()[0]
    mid = tx.execute("insert into core.mandi (district_id, mandi_name) values (%s, 'Crashville') returning mandi_id", [did]).fetchone()[0]
    for k in range(1, 13):
        modal = 1000 if k % 2 else 1100
        tx.execute("insert into core.price_daily values (%s,%s,%s,%s,'Faq',10,%s,%s,%s)",
                   [FAR - timedelta(k), mid, cid, vid, modal - 100, modal + 100, modal])
    tx.execute("insert into core.price_daily values (%s,%s,%s,%s,'Faq',10,400,600,500)", [FAR, mid, cid, vid])
    rows = tx.execute("select mandi_name, direction, n_obs, z_score from analytics.price_alerts(%s)", [FAR]).fetchall()
    assert [(r[0], r[1], r[2]) for r in rows] == [("Crashville", "crash", 12)]
    assert rows[0][3] < -2
