import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent / "fixtures"))

from db import connect  # noqa: E402
from build_fixtures import write_fixtures  # noqa: E402
from run_pipeline import build  # noqa: E402


@pytest.fixture(scope="session")
def fixture_paths(tmp_path_factory):
    """The (old_csv, new_csv) fixture files the db fixture is built from."""
    return write_fixtures(tmp_path_factory.mktemp("fixtures"))


@pytest.fixture(scope="session")
def db(fixture_paths):
    """Autocommit connection to a freshly built fixture database."""
    name = os.environ.get("MANDI_TEST_DB", "mandi_test")
    with connect("postgres", autocommit=True) as admin:
        admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        admin.execute(f'CREATE DATABASE "{name}"')
    old_csv, new_csv = fixture_paths
    conn = connect(name, autocommit=True)
    build(conn, old_csv, new_csv)
    yield conn
    conn.close()


@pytest.fixture(scope="session")
def sample_db():
    """Autocommit connection to a database built from the committed data/sample CSVs."""
    name = os.environ.get("MANDI_TEST_DB", "mandi_test") + "_sample"
    root = Path(__file__).resolve().parent.parent
    with connect("postgres", autocommit=True) as admin:
        admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        admin.execute(f'CREATE DATABASE "{name}"')
    conn = connect(name, autocommit=True)
    build(conn, root / "data/sample/old_sample.csv", root / "data/sample/new_sample.csv")
    yield conn
    conn.close()


@pytest.fixture
def tx(db):
    """Non-autocommit connection to the test DB; everything a test inserts is rolled back."""
    conn = connect(db.info.dbname, autocommit=False)
    yield conn
    conn.rollback()
    conn.close()
