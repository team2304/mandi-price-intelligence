from datetime import date


def test_data_max_date(db):
    assert db.execute("select analytics.data_max_date()").fetchone()[0] == date(2026, 5, 31)

def test_grade_rule_prefers_faq_over_bigger_local(db):
    assert db.execute("""select modal_price from analytics.price_ref p join core.mandi m using (mandi_id)
        where core.norm_name(m.mandi_name)='alpha' and price_date='2026-05-31'
          and variety_id = analytics.variety_id('Onion','Red')""").fetchone()[0] == 2000

def test_default_variety(db):
    q = "select analytics.default_variety(analytics.commodity_id(%s), (select mandi_id from core.mandi where core.norm_name(mandi_name)=%s), '2026-05-31')"
    assert db.execute(q, ["Onion", "alpha"]).fetchone()[0] == db.execute("select analytics.variety_id('Onion','Red')").fetchone()[0]
    assert db.execute(q, ["Onion", "echo"]).fetchone()[0] == db.execute("select analytics.variety_id('Onion','Red')").fetchone()[0]  # national fallback

def test_lookup_is_case_insensitive_and_null_when_missing(db):
    assert db.execute("select analytics.commodity_id('onion')").fetchone()[0] == db.execute("select analytics.commodity_id('Onion')").fetchone()[0]
    assert db.execute("select analytics.commodity_id('Onion')").fetchone()[0] is not None
    assert db.execute("select analytics.commodity_id('Nonexistent')").fetchone()[0] is None
