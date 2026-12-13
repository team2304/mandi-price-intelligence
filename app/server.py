"""Mandi Khata web server. All logic lives in SQL (analytics.*); each route passes its
parameters to a function in queries.py and returns the rows as JSON."""
import math
import sys
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
sys.path.insert(0, str(HERE))

import pandas as pd  # noqa: E402
import psycopg  # noqa: E402
import queries as q  # noqa: E402
from db import connect  # noqa: E402
from typing import Annotated  # noqa: E402

from fastapi import Depends, FastAPI, HTTPException, Path as PathParam, Query, Request  # noqa: E402
from fastapi.responses import JSONResponse  # noqa: E402
from fastapi.responses import FileResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402

app = FastAPI(title="Mandi Khata")

Id = Annotated[int, Query(ge=1, le=2147483647)]  # int4 range, as the SQL functions expect


@app.exception_handler(psycopg.errors.DataError)
def data_error(request: Request, exc: psycopg.errors.DataError):
    """Any SQL data error (out-of-range value, bad cast) is a client error, never a 500."""
    return JSONResponse({"detail": (str(exc).splitlines() or ["invalid parameter"])[0]}, status_code=400)


def get_conn():
    conn = connect(autocommit=True)
    try:
        yield conn
    finally:
        conn.close()


def _safe(v):
    if v is None:
        return None
    if isinstance(v, Decimal):
        v = float(v)
    if isinstance(v, float):
        return None if math.isnan(v) or math.isinf(v) else v
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    if hasattr(v, "item"):  # numpy scalar
        return _safe(v.item())
    if v is pd.NaT:
        return None
    return v


def rows(df):
    """DataFrame -> JSON-safe list of records (Decimal -> float, date -> ISO, NaN/None -> null)."""
    cols = list(df.columns)
    return [{c: _safe(v) for c, v in zip(cols, rec)} for rec in df.itertuples(index=False, name=None)]


@app.get("/api/meta")
def meta(conn=Depends(get_conn)):
    return {"as_of": _safe(q.data_max_date(conn))}


@app.get("/api/commodities")
def commodities(conn=Depends(get_conn)):
    return rows(q.commodities(conn))


@app.get("/api/markets")
def markets(commodity_id: Id, conn=Depends(get_conn)):
    return rows(q.mandis_with_location(conn, commodity_id))


@app.get("/api/markets/{mandi_id}")
def market(mandi_id: Annotated[int, PathParam(ge=1, le=2147483647)], conn=Depends(get_conn)):
    out = rows(q.mandi_location(conn, mandi_id))
    if not out:
        raise HTTPException(404, "unknown market")
    return out[0]


@app.get("/api/varieties-near")
def varieties_near(commodity_id: Id, mandi_id: Id, radius_km: int = Query(ge=25, le=300), conn=Depends(get_conn)):
    return rows(q.varieties_near(conn, commodity_id, mandi_id, radius_km))


@app.get("/api/wider-radius")
def wider_radius(commodity_id: Id, mandi_id: Id, conn=Depends(get_conn)):
    return {"radius_km": q.smallest_radius_with_data(conn, commodity_id, mandi_id)}


@app.get("/api/where-to-sell")
def where_to_sell(commodity_id: Id, variety_id: Id, mandi_id: Id,
                  radius_km: int = Query(ge=25, le=300), cost: float = Query(ge=0, le=10),
                  conn=Depends(get_conn)):
    try:
        return rows(q.where_to_sell(conn, commodity_id, variety_id, mandi_id, radius_km, cost))
    except psycopg.errors.RaiseException as e:
        raise HTTPException(400, str(e).splitlines()[0])


@app.get("/api/states")
def states(conn=Depends(get_conn)):
    return rows(q.states(conn))


_alerts_cache = {}


def clear_cache():
    _alerts_cache.clear()


@app.get("/api/alerts")
def alerts(state_id: Id | None = None, commodity_id: Id | None = None, conn=Depends(get_conn)):
    key = (state_id, commodity_id)
    if key not in _alerts_cache:
        _alerts_cache[key] = rows(q.price_alerts(conn, state_id, commodity_id))
    return _alerts_cache[key]


@app.get("/api/varieties")
def varieties(commodity_id: Id, conn=Depends(get_conn)):
    return rows(q.varieties_by_activity(conn, commodity_id))


@app.get("/api/trends/yoy")
def trends_yoy(commodity_id: Id, variety_id: Id, conn=Depends(get_conn)):
    return rows(q.trend_yoy(conn, commodity_id, variety_id))


@app.get("/api/trends/seasonality")
def trends_seasonality(commodity_id: Id, variety_id: Id, conn=Depends(get_conn)):
    return rows(q.seasonality(conn, commodity_id, variety_id))


@app.get("/api/trends/state-ranking")
def trends_state_ranking(commodity_id: Id, variety_id: Id, date_from: date, date_to: date,
                         conn=Depends(get_conn)):
    return rows(q.state_ranking(conn, commodity_id, variety_id, date_from, date_to))


@app.get("/")
def index():
    return FileResponse(HERE / "static" / "index.html")


app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="localhost", port=8000)
