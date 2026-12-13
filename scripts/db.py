"""Database connection helper. Import this instead of psycopg directly:

    from db import connect
    with connect() as conn:
        conn.execute("SELECT 1")

Optional, Windows only: set MANDI_PG_BIN to the PostgreSQL bin directory (the one holding
libpq.dll). If it exists, psycopg is forced to its pure-Python mode and uses that signed
libpq.dll; this works around Smart App Control blocking psycopg-binary's bundled DLL.
On every other setup nothing is changed and psycopg picks its own implementation.
"""
import os

PG_BIN = os.environ.get("MANDI_PG_BIN")
if os.name == "nt" and PG_BIN and os.path.isdir(PG_BIN):
    os.environ.setdefault("PSYCOPG_IMPL", "python")
    os.add_dll_directory(PG_BIN)
    os.environ["PATH"] = PG_BIN + os.pathsep + os.environ.get("PATH", "")

import psycopg  # noqa: E402

DSN = os.environ.get("MANDI_DSN", "host=localhost port=5432 dbname=mandi user=postgres password=postgres")


def connect(dbname: str | None = None, **kwargs) -> psycopg.Connection:
    """Connect using MANDI_DSN; `dbname` overrides the DSN's database."""
    if dbname is not None:
        kwargs["dbname"] = dbname
    return psycopg.connect(DSN, **kwargs)


if __name__ == "__main__":
    with connect() as conn:
        print("Connected:", conn.execute("SELECT current_database(), version()").fetchone())
