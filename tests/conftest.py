import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent / "fixtures"))

from db import connect  # noqa: E402
from build_fixtures import write_fixtures  # noqa: E402
from run_pipeline import build  # noqa: E402


@pytest.fixture(scope="session")
def db(tmp_path_factory):
    """Autocommit connection to a freshly built fixture database."""
    name = os.environ.get("MANDI_TEST_DB", "mandi_test")
    with connect("postgres", autocommit=True) as admin:
        admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        admin.execute(f'CREATE DATABASE "{name}"')
    old_csv, new_csv = write_fixtures(tmp_path_factory.mktemp("fixtures"))
    conn = connect(name, autocommit=True)
    build(conn, old_csv, new_csv)
    yield conn
    conn.close()
