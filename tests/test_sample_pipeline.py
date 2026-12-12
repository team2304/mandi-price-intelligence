import pytest


@pytest.mark.slow
def test_sample_builds_end_to_end(sample_db):
    if sample_db.execute("select to_regproc('analytics.where_to_sell')").fetchone()[0] is None:
        pytest.skip("needs Task 6 (where_to_sell)")
    n = sample_db.execute("select count(*) from core.price_daily").fetchone()[0]
    assert n > 1000
    home = "(select min(mandi_id) from core.mandi where latitude is not null)"
    q = (f"select count(*) from analytics.where_to_sell(analytics.commodity_id('Onion'), "
         f"analytics.default_variety(analytics.commodity_id('Onion'), {home}), {home}, 150)")
    assert sample_db.execute(q).fetchone()[0] >= 1
