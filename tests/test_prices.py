import run_pipeline


def test_late_rejects(db):
    rows = dict(db.execute("select reason, count(*) from staging.rejected_rows group by reason").fetchall())
    assert rows["implausible_price"] == 1 and rows["duplicate"] == 2   # N4 (new) + Zulu's colliding old key (O8)


def test_every_raw_row_is_loaded_or_rejected(db):
    raw = db.execute("select (select count(*) from staging.raw_old) + (select count(*) from staging.raw_new)").fetchone()[0]
    out = db.execute("select (select count(*) from core.price_daily) + (select count(*) from staging.rejected_rows)").fetchone()[0]
    assert raw == out


def test_rows_land_in_year_partitions(db):
    assert db.execute("select count(*) from core.price_daily_2026").fetchone()[0] > 0
    assert db.execute("select count(*) from core.price_daily_default").fetchone()[0] == 0


def test_rebuild_is_idempotent(db, fixture_paths):      # Review Focus 5
    before = db.execute("select step, n from staging.load_report order by step").fetchall()
    checksum = "select md5(string_agg(t::text, '|' order by t::text)) from core.price_daily t"
    sum_before = db.execute(checksum).fetchone()[0]
    run_pipeline.build(db, *fixture_paths)
    assert db.execute("select step, n from staging.load_report order by step").fetchall() == before
    assert db.execute(checksum).fetchone()[0] == sum_before


def test_late_reject_identities(db):
    ids = db.execute("""select reason, source, source_row_id from staging.rejected_rows
                        where reason in ('implausible_price','duplicate') and source = 'new' order by reason""").fetchall()
    imp = db.execute("""select r.id::bigint from staging.raw_new r
                        where r.modal_price = '230000'""").fetchall()
    assert len(imp) == 1
    assert ids[0] == ("duplicate", "new", ids[0][2]) and ids[1] == ("implausible_price", "new", imp[0][0])
    # N4 is the later of the two identical new rows for A / Onion Red / 2026-05-31 / Faq
    both = db.execute("""select r.id::bigint from staging.raw_new r
                         where r.date = '2026-05-31' and r.market_center_name = 'Alpha Apmc'
                           and lower(r.commodity_name) = 'onion' and r.variety = 'Red'
                           and r.grade = 'Faq' and r.modal_price = '2000' order by r.id::bigint""").fetchall()
    assert len(both) == 2 and ids[0][2] == both[1][0]
    kept = db.execute("""select count(*) from core.price_daily p
        join core.mandi m using (mandi_id) join core.commodity c using (commodity_id)
        join core.variety v using (variety_id)
        where p.price_date = '2026-05-31' and m.mandi_name ilike 'alpha%' and c.commodity_name ilike 'onion'
          and v.variety_name ilike 'red' and p.grade = 'Faq' and p.modal_price = 2000""").fetchone()[0]
    assert kept == 1


def _arrivals(db, commodity, variety, mandi="delta%%"):
    return db.execute("""select p.price_date, p.arrival_tonnes, p.modal_price from core.price_daily p
        join core.commodity c using (commodity_id) join core.variety v using (variety_id)
        join core.mandi m using (mandi_id)
        where m.mandi_name ilike %s and c.commodity_name = %s and v.variety_name = %s
        order by p.price_date""", [mandi, commodity, variety]).fetchall()


def test_implausible_arrival_nulled_but_price_kept(db):
    rows = _arrivals(db, "Potato", "Pukhraj")
    assert len(rows) == 11
    huge = [r for r in rows if r[0].day == 11][0]
    assert huge[1] is None and huge[2] == 1411                 # arrival nulled, modal untouched
    assert all(r[1] == 10 for r in rows if r[0].day != 11)     # the other 10 keep their arrivals


def test_small_pair_uses_national_median(db):
    rows = _arrivals(db, "Tomato", "Hybrid", "zulu%%")      # 7 reports (< 10): national Tomato median 10 t, cap 200 t
    assert len(rows) == 7
    assert [r[1] for r in rows] == [10, 10, 10, 10, 200, None, 150]   # 200 = exactly 20x kept, 1000 nulled, 150 kept
    assert rows[5][2] == 906                                          # price row kept


def test_pair_with_exactly_10_reports_uses_own_median(db):
    rows = _arrivals(db, "Tomato", "Cherry")
    assert len(rows) == 10
    assert [r[1] for r in rows] == [1] * 9 + [None]   # 30 t > 20 x pair median 1, though below national cap 200


def test_load_report_counts_nulled_arrivals(db):
    n = db.execute("select n from staging.load_report where step = 'nulled:implausible_arrival'").fetchone()[0]
    assert n == 3     # Pukhraj 1000 t, Hybrid 1000 t, Cherry 30 t
