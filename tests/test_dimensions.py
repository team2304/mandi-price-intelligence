from decimal import Decimal


def mandi(db, name):
    return db.execute("""select m.latitude, m.longitude, d.district_name, m.old_code, m.new_code
                         from core.mandi m join core.district d using (district_id)
                         where core.norm_name(m.mandi_name) = %s""", [name]).fetchone()

def test_matched_mandi_gets_location_from_old_file(db):
    assert mandi(db, "alpha")[:2] == (Decimal("20.000000"), Decimal("74.000000"))
    assert mandi(db, "alpha")[3:] == ("10001", "1001")

def test_new_file_district_wins(db):
    assert mandi(db, "beta")[2] == "Nashik"

def test_new_only_mandi_kept_without_location(db):
    assert mandi(db, "delta")[:2] == (None, None)

def test_mandi_counts(db):
    assert db.execute("select count(*) from core.mandi").fetchone()[0] == 5
    assert db.execute("select * from staging.mandi_match_report").fetchone() == (3, 1, 1)

def test_early_rejects(db):
    rows = dict(db.execute("select reason, count(*) from staging.rejected_rows group by reason").fetchall())
    assert rows["non_quintal_unit"] == 2 and rows["bad_price"] == 1 and rows["min_gt_max"] == 1

def test_varieties(db):
    assert db.execute("""select count(*) from core.variety v join core.commodity c using (commodity_id)
                         where c.commodity_name = 'Onion'""").fetchone()[0] == 2   # Red, White
