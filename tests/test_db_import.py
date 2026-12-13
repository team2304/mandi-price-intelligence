import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"


def _import_db(env_extra):
    """Import scripts/db.py in a clean interpreter with MANDI_PG_BIN set as given (absent = unset)."""
    import os
    env = {k: v for k, v in os.environ.items() if k != "MANDI_PG_BIN"}
    env.update(env_extra)
    return subprocess.run([sys.executable, "-c", f"import sys; sys.path.insert(0, r'{SCRIPTS}'); import db; print('ok')"],
                          env=env, capture_output=True, text=True)


def test_db_imports_without_pg_bin():
    r = _import_db({})
    assert r.returncode == 0, r.stderr
    assert "ok" in r.stdout


def test_db_imports_with_nonexistent_pg_bin():
    r = _import_db({"MANDI_PG_BIN": "Z:/definitely/not/here"})
    assert r.returncode == 0, r.stderr
