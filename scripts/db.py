"""Database connection helper. Import this instead of psycopg directly:

    from db import connect
    with connect() as conn:
        conn.execute("SELECT 1")

Smart App Control blocks psycopg-binary's bundled DLL on this machine, so psycopg
is forced to its pure-Python mode and uses the signed libpq.dll shipped with
the portable PostgreSQL install.
"""
import os

PG_BIN = r"C:\Users\you\tools\pgsql\bin"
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
