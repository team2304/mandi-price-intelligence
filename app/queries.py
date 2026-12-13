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
    """Crops, most recently reported first (so the default selection has data)."""
    return _df(conn, "SELECT commodity_id, commodity_name FROM analytics.commodities_by_activity()")


def varieties(conn, commodity_id):
    return _df(conn, "SELECT variety_id, variety_name FROM core.variety WHERE commodity_id = %s ORDER BY variety_name",
               [commodity_id])


def varieties_by_activity(conn, commodity_id):
    """Varieties of a crop, most price reports first (Trends default is the first row)."""
    return _df(conn, "SELECT variety_id, variety_name FROM analytics.varieties_by_activity(%s::int)", [commodity_id])


def mandis_with_location(conn, commodity_id):
    """Mandis usable as a home mandi (with coordinates), labelled 'Mandi, District, State',
    most active for this crop first."""
    return _df(conn, "SELECT mandi_id, label FROM analytics.home_mandis_for(%s::int)", [commodity_id])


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


def varieties_near(conn, commodity_id, mandi_id, radius_km):
    """Varieties reported recently within the radius of the home mandi, with market counts."""
    return _df(conn, "SELECT * FROM analytics.varieties_near(%s::int, %s::int, %s::numeric)",
               [commodity_id, mandi_id, radius_km])


def smallest_radius_with_data(conn, commodity_id, mandi_id):
    """First radius on the SQL ladder with any variety reported, or None."""
    return conn.execute("SELECT analytics.smallest_radius_with_data(%s::int, %s::int)",
                        [commodity_id, mandi_id]).fetchone()[0]


def mandi_location(conn, mandi_id):
    return _df(conn, "SELECT * FROM analytics.mandi_location(%s::int)", [mandi_id])
