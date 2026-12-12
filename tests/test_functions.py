import pytest


@pytest.mark.parametrize("raw,expected", [
    ("Anakapally Apmc", "anakapally"), ("Delta Market Yard", "delta"),
    ("  Lasalgaon(Vinchur) ", "lasalgaon vinchur"), ("Beta APMC", "beta"), ("Gamma", "gamma")])
def test_norm_name(db, raw, expected):
    assert db.execute("select core.norm_name(%s)", [raw]).fetchone()[0] == expected

def test_haversine(db):
    q = "select core.haversine_km(%s,%s,%s,%s)"
    assert db.execute(q, [20, 74, 20, 74]).fetchone()[0] == 0
    assert abs(db.execute(q, [20, 74, 20, 74.5]).fetchone()[0] - 52.24) < 0.05
    assert abs(db.execute(q, [28.6139, 77.2090, 19.0760, 72.8777]).fetchone()[0] - 1148.1) < 0.5
    assert db.execute(q, [None, 74, 20, 74]).fetchone()[0] is None
