"""Mandi Price Intelligence dashboard. All logic lives in SQL (analytics.*); this file only
collects parameters, calls app/queries.py and formats the results for display."""
import sys
from datetime import date
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pandas as pd  # noqa: E402
import psycopg  # noqa: E402
import queries as q  # noqa: E402
from db import connect  # noqa: E402

st.set_page_config(page_title="Mandi Price Intelligence", layout="wide")


@st.cache_resource
def get_conn():
    return connect(autocommit=True)


@st.cache_data(ttl=600, show_spinner=False)
def cached(fn_name, *args):
    """Cache read-only query results (the connection itself is not hashable, so look up by name)."""
    return getattr(q, fn_name)(get_conn(), *args)


def pick(label, df, id_col, name_col, key, default_id=None):
    """Selectbox over a lookup DataFrame; returns the chosen id (or None for an empty lookup)."""
    if df.empty:
        st.selectbox(label, [], key=key)
        return None
    ids = df[id_col].tolist()
    index = ids.index(default_id) if default_id in ids else 0
    names = dict(zip(df[id_col], df[name_col]))
    return st.selectbox(label, ids, index=index, format_func=names.get, key=key)


conn = get_conn()
as_of = q.data_max_date(conn)
st.title("Mandi Price Intelligence")
st.caption(f"Prices as of {as_of.day} {as_of.strftime('%B %Y')} (snapshot)")

cdf = cached("commodities")  # crops, most active first

tab_sell, tab_alerts, tab_trends = st.tabs(["Where to sell", "Price alerts", "Trends"])

# ---------------------------------------------------------------- Where to sell
with tab_sell:
    c1, c2, c3 = st.columns(3)
    with c1:
        crop_id = pick("Crop", cdf, "commodity_id", "commodity_name", "ws_crop")
    mandis = cached("mandis_with_location", crop_id) if crop_id is not None else cdf.iloc[0:0]
    with c3:
        home_id = pick("Home mandi", mandis, "mandi_id", "label", "ws_home")
    with c2:
        vdf = cached("varieties", crop_id) if crop_id is not None else cdf.iloc[0:0]
        dv = cached("default_variety", crop_id, home_id) if crop_id is not None and home_id is not None else None
        variety_id = pick("Variety", vdf, "variety_id", "variety_name", f"ws_var_{crop_id}_{home_id}", dv)
    r1, r2 = st.columns(2)
    radius = r1.slider("Radius (km)", 25, 300, 100, step=5, key="ws_radius")
    cost = r2.slider("Transport cost (Rs per quintal per km)", 0.0, 10.0, 0.0, step=0.25, key="ws_cost")
    st.caption("Mandis without coordinates cannot be a home mandi or a candidate, so they are not listed here.")

    if None in (crop_id, variety_id, home_id):
        st.info("Pick a crop, variety and home mandi.")
    else:
        try:
            res = q.where_to_sell(conn, crop_id, variety_id, home_id, radius, cost)
        except psycopg.errors.RaiseException as e:
            st.warning(str(e).splitlines()[0])
            res = None
        if res is not None:
            if res.empty:
                st.info(f"No reports in the last 7 days for this crop within {radius} km.")
            else:
                top = res.iloc[0]
                if pd.isna(top["baseline_source"]):
                    # no recent price at the home mandi or in its district: no gain can be computed
                    st.info("No recent price at your home mandi or in its district, "
                            "so gains cannot be computed; mandis are ranked by price.")
                else:
                    if pd.notna(top["net_gain"]) and top["net_gain"] > 0:
                        st.success(f"Selling at {top['mandi_name']} instead of your home mandi = "
                                   f"+\u20b9{float(top['net_gain']):,.0f}/quintal")
                    else:
                        st.success(f"Your home mandi is already the best option within {radius} km.")
                    base = {"home_mandi": "your home mandi's latest price",
                            "district_median": "the median latest price in your home district "
                                               "(home mandi has no recent price)"}[top["baseline_source"]]
                    st.caption(f"Baseline: {base} = \u20b9{float(top['baseline_price']):,.0f}/quintal.")
                st.dataframe(res, hide_index=True, width="stretch")

# ---------------------------------------------------------------- Price alerts
with tab_alerts:
    a1, a2 = st.columns(2)
    sdf = cached("states")
    with a1:
        state_id = st.selectbox("State", [None] + sdf["state_id"].tolist(),
                                format_func=lambda i: "All states" if i is None else dict(zip(sdf["state_id"], sdf["state_name"]))[i],
                                key="al_state")
    with a2:
        alert_crop = st.selectbox("Crop", [None] + cdf["commodity_id"].tolist(),
                                  format_func=lambda i: "All crops" if i is None else dict(zip(cdf["commodity_id"], cdf["commodity_name"]))[i],
                                  key="al_crop")
    alerts = cached("price_alerts", state_id, alert_crop)
    if alerts.empty:
        st.info("No unusual prices today for this selection.")
    else:
        def colour(row):
            bg = "#ffd6d6" if row["direction"] == "spike" else "#d6e4ff"
            return [f"background-color: {bg}; color: #1a1a1a"] * len(row)
        st.caption("Spikes (red) and crashes (blue): modal price at least 2 standard deviations from the 30-day mean.")
        # presentation only: prices, 30-day mean/sd and z-score shown with 2 decimals
        two_dp = ["modal_price", "mean_30d", "sd_30d", "z_score"]
        styled = alerts.style.apply(colour, axis=1).format({c: "{:.2f}" for c in two_dp})
        st.dataframe(styled, hide_index=True, width="stretch")

# ---------------------------------------------------------------- Trends
with tab_trends:
    t1, t2 = st.columns(2)
    with t1:
        t_crop = pick("Crop", cdf, "commodity_id", "commodity_name", "tr_crop")
    with t2:
        tvdf = cached("varieties_by_activity", t_crop) if t_crop is not None else cdf.iloc[0:0]
        t_var = pick("Variety", tvdf, "variety_id", "variety_name", f"tr_var_{t_crop}")
    if t_crop is None or t_var is None:
        st.info("Pick a crop and variety.")
    else:
        yoy = cached("trend_yoy", t_crop, t_var)
        st.subheader("Monthly national price vs previous year")
        if yoy.empty:
            st.info("No price history for this crop and variety.")
        else:
            chart = yoy.set_index("month")[["wavg_modal", "prev_year_modal"]].astype(float)
            chart.columns = ["Monthly price", "Previous year"]
            st.line_chart(chart)
        st.subheader("Seasonality (average modal price by calendar month)")
        seas = cached("seasonality", t_crop, t_var)
        if seas.empty:
            st.info("No seasonality data.")
        else:
            st.bar_chart(seas.set_index("calendar_month")[["avg_modal"]].astype(float))
        st.subheader("State ranking")
        d1, d2 = st.columns(2)
        dfrom = d1.date_input("From", date(as_of.year - 1, as_of.month, 1), key="tr_from")
        dto = d2.date_input("To", as_of, key="tr_to")
        rank = cached("state_ranking", t_crop, t_var, dfrom, dto)
        if rank.empty:
            st.info("No prices in this date range.")
        else:
            st.dataframe(rank, hide_index=True, width="stretch")
