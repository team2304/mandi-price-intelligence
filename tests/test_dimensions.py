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
    assert db.execute("select count(*) from core.mandi").fetchone()[0] == 10
    assert db.execute("select * from staging.mandi_match_report").fetchone() == (5, 2, 3)

def test_early_rejects(db):
    rows = dict(db.execute("select reason, count(*) from staging.rejected_rows group by reason").fetchall())
    assert rows["non_quintal_unit"] == 2 and rows["bad_price"] == 1 and rows["min_gt_max"] == 1

def test_varieties(db):
    assert db.execute("""select count(*) from core.variety v join core.commodity c using (commodity_id)
                         where c.commodity_name = 'Onion'""").fetchone()[0] == 2   # Red, White


def test_old_codes_of_one_mandi_collapse_into_one_entity(db):
    rows = db.execute("select old_code, new_code, mandi_id from core.mandi where core.norm_name(mandi_name) = 'zulu'").fetchall()
    assert len(rows) == 1
    old_code, new_code, mid = rows[0]
    assert new_code == "1006"
    assert old_code == "10006"                      # 3 rows beat 10007's 2 rows
    lookup = db.execute("select mandi_code from staging.mandi_lookup where source = 'old' and mandi_id = %s order by 1", [mid]).fetchall()
    assert lookup == [("10006",), ("10007",)]
    assert db.execute("select mandi_id from staging.mandi_lookup where source = 'new' and mandi_code = '1006'").fetchone()[0] == mid


def test_colliding_key_under_two_old_codes_keeps_one_price_row(db):
    n = db.execute("""select count(*) from core.price_daily p join core.mandi m using (mandi_id)
                      where core.norm_name(m.mandi_name) = 'zulu' and p.price_date = '2025-10-20'""").fetchone()[0]
    assert n == 1
    dup = db.execute("""select r.source_row_id from staging.rejected_rows r join staging.raw_old o on o.id::bigint = r.source_row_id
                        where r.reason = 'duplicate' and r.source = 'old' and o.market_code = '10007'""").fetchall()
    assert len(dup) == 1                            # F2's row lost to F1's (lowest source row id)
    assert db.execute("select count(*) from staging.rejected_rows where reason = 'duplicate'").fetchone()[0] == 2


def test_same_name_in_different_districts_is_not_grouped(db):
    rows = db.execute("""select d.lgd_code, m.old_code from core.mandi m join core.district d using (district_id)
                         where core.norm_name(m.mandi_name) = 'yankee' order by 1""").fetchall()
    assert rows == [(516, "10008"), (521, "10009")]


def test_fv_flag_breaks_tie_when_two_new_mandis_claim_one_old_group(db):
    # Old "Kilo (F&V)" is claimed by new "Kilo Apmc" and "Kilo(F&V) Apmc" (same normalised name).
    # Only the new mandi whose F&V flag equals the old group's matches; the other stays new-only.
    rows = dict(db.execute("""select new_code, old_code from core.mandi
                              where core.norm_name(mandi_name) = 'kilo'""").fetchall())
    assert rows == {"1008": "10010", "1007": None}
