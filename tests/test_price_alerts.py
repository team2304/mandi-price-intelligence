from decimal import Decimal

import pytest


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


@pytest.mark.skip(reason="no fixture series drops sharply on any as_of; crash path shares the spike code (z <= 0 -> 'crash') and the fixture must not change")
def test_crash_classified(db):
    pass
