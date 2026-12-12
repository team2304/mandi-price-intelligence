from build_fixtures import FIXTURE_NEW_ROWS, FIXTURE_OLD_ROWS


def test_raw_row_counts(db):
    assert db.execute("select count(*) from staging.raw_old").fetchone()[0] == FIXTURE_OLD_ROWS
    assert db.execute("select count(*) from staging.raw_new").fetchone()[0] == FIXTURE_NEW_ROWS


def test_raw_columns_are_text_and_match_header(db):
    cols = db.execute("""select column_name, data_type from information_schema.columns
                         where table_schema='staging' and table_name='raw_new' order by ordinal_position""").fetchall()
    assert [c for c, _ in cols][:3] == ["id", "date", "state_name"]
    assert {t for _, t in cols} == {"text"}
