"""Thin query layer for the dashboard: one SELECT per function, no business logic.

Every function takes an open psycopg connection and returns a DataFrame (or a scalar
where noted). All ranking, baselines, z-scores and trends are computed in SQL
(analytics.* functions); this module only passes parameters through.
"""
import pandas as pd


def _df(conn, sql, params=()):
    cur = conn.execute(sql, params)
    return pd.DataFrame(cur.fetchall(), columns=[c.name for c in cur.description])


def data_max_date(conn):
    return conn.execute("SELECT analytics.data_max_date()").fetchone()[0]


def commodities(conn):
    return _df(conn, "SELECT commodity_id, commodity_name FROM core.commodity ORDER BY commodity_name")


def varieties(conn, commodity_id):
    return _df(conn, "SELECT variety_id, variety_name FROM core.variety WHERE commodity_id = %s ORDER BY variety_name",
               [commodity_id])


def mandis_with_location(conn):
    """Mandis usable as a home mandi (those with coordinates), labelled 'Mandi, District, State'."""
    return _df(conn, """
        SELECT m.mandi_id, m.mandi_name || ', ' || d.district_name || ', ' || s.state_name AS label
        FROM core.mandi m
        JOIN core.district d USING (district_id)
        JOIN core.state s USING (state_id)
        WHERE m.latitude IS NOT NULL AND m.longitude IS NOT NULL
        ORDER BY label""")


def states(conn):
    return _df(conn, "SELECT state_id, state_name FROM core.state ORDER BY state_name")


def default_variety(conn, commodity_id, mandi_id):
    return conn.execute("SELECT analytics.default_variety(%s::int, %s::int)", [commodity_id, mandi_id]).fetchone()[0]


def where_to_sell(conn, commodity_id, variety_id, mandi_id, radius_km, cost):
    return _df(conn, "SELECT * FROM analytics.where_to_sell(%s::int, %s::int, %s::int, %s::numeric, %s::numeric)",
               [commodity_id, variety_id, mandi_id, radius_km, cost])


def price_alerts(conn, state_id=None, commodity_id=None):
    return _df(conn, "SELECT * FROM analytics.price_alerts(NULL, %s::int, %s::int)", [state_id, commodity_id])


def trend_yoy(conn, commodity_id, variety_id):
    return _df(conn, "SELECT * FROM analytics.trend_yoy(%s::int, %s::int)", [commodity_id, variety_id])


def seasonality(conn, commodity_id, variety_id):
    return _df(conn, "SELECT * FROM analytics.seasonality(%s::int, %s::int)", [commodity_id, variety_id])


def state_ranking(conn, commodity_id, variety_id, date_from, date_to):
    return _df(conn, "SELECT * FROM analytics.state_ranking(%s::int, %s::int, %s::date, %s::date)",
               [commodity_id, variety_id, date_from, date_to])
