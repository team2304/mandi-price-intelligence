-- F3 Trends: monthly price aggregates (state and national materialized views, built once
-- from analytics.price_ref) and the functions on top of them: year-over-year change,
-- seasonality and state ranking. Averages are weighted by arrival_tonnes; when a group's
-- arrivals are all 0/NULL the plain average of modal prices is used instead.
-- The MVs are created WITH NO DATA (00_schemas drops the schema on rebuild); 99_finalize populates them
-- once, after ANALYZE of the core tables, so they are built a single time with fresh statistics.

-- state-level monthly aggregate (spec F3's monthly per-state aggregates). Kept as the per-state monthly series (README, dashboard per-state view);
-- state_ranking below deliberately reads price_ref instead, because it accepts arbitrary day-level
-- date ranges that a monthly MV cannot answer.
CREATE MATERIALIZED VIEW analytics.mv_monthly_state AS
SELECT date_trunc('month', p.price_date)::date AS month,
       p.commodity_id, p.variety_id, d.state_id,
       round(coalesce(sum(p.modal_price * p.arrival_tonnes) FILTER (WHERE p.arrival_tonnes > 0)
                      / nullif(sum(p.arrival_tonnes) FILTER (WHERE p.arrival_tonnes > 0), 0),
                      avg(p.modal_price)), 2) AS wavg_modal,
       coalesce(sum(p.arrival_tonnes), 0) AS total_arrival_tonnes,
       count(*)::int AS n_reports
FROM analytics.price_ref p
JOIN core.mandi m USING (mandi_id)
JOIN core.district d USING (district_id)
GROUP BY 1, 2, 3, 4
WITH NO DATA;

-- national monthly aggregate, computed from price_ref rows (not from state averages)
CREATE MATERIALIZED VIEW analytics.mv_monthly_national AS
SELECT date_trunc('month', p.price_date)::date AS month,
       p.commodity_id, p.variety_id,
       round(coalesce(sum(p.modal_price * p.arrival_tonnes) FILTER (WHERE p.arrival_tonnes > 0)
                      / nullif(sum(p.arrival_tonnes) FILTER (WHERE p.arrival_tonnes > 0), 0),
                      avg(p.modal_price)), 2) AS wavg_modal,
       coalesce(sum(p.arrival_tonnes), 0) AS total_arrival_tonnes,
       count(*)::int AS n_reports
FROM analytics.price_ref p
GROUP BY 1, 2, 3
WITH NO DATA;

CREATE INDEX ON analytics.mv_monthly_state (commodity_id, variety_id, month);
CREATE INDEX ON analytics.mv_monthly_national (commodity_id, variety_id, month);

CREATE FUNCTION analytics.trend_yoy(p_commodity_id int, p_variety_id int)
RETURNS TABLE(month date, wavg_modal numeric, prev_year_modal numeric, yoy_pct numeric)
LANGUAGE sql STABLE AS $$
  WITH nat AS (
    -- this commodity/variety's national monthly series
    SELECT n.month, n.wavg_modal FROM analytics.mv_monthly_national n
    WHERE n.commodity_id = p_commodity_id AND n.variety_id = p_variety_id
  ), months AS (
    -- every month between first and last, so gaps become NULL rows; without this,
    -- LAG(12) over gapped rows would compare against the wrong month
    SELECT g::date AS month
    FROM (SELECT min(month) AS lo, max(month) AS hi FROM nat) b,
         generate_series(b.lo, b.hi, interval '1 month') g
  ), dense AS (
    -- dense series with prior-year value (exactly 12 rows back)
    SELECT m.month, n.wavg_modal,
           lag(n.wavg_modal, 12) OVER (ORDER BY m.month) AS prev_year_modal
    FROM months m LEFT JOIN nat n USING (month)
  )
  SELECT d.month, d.wavg_modal, d.prev_year_modal,
         round((d.wavg_modal - d.prev_year_modal) / nullif(d.prev_year_modal, 0) * 100, 1)
  FROM dense d
  ORDER BY d.month
$$;

CREATE FUNCTION analytics.seasonality(p_commodity_id int, p_variety_id int)
RETURNS TABLE(calendar_month int, avg_modal numeric, n_years int)
LANGUAGE sql STABLE AS $$
  SELECT extract(month FROM n.month)::int,
         round(avg(n.wavg_modal), 2),
         count(DISTINCT extract(year FROM n.month))::int
  FROM analytics.mv_monthly_national n
  WHERE n.commodity_id = p_commodity_id AND n.variety_id = p_variety_id
    AND n.wavg_modal IS NOT NULL
  GROUP BY 1
  ORDER BY 1
$$;

CREATE FUNCTION analytics.state_ranking(p_commodity_id int, p_variety_id int, p_from date, p_to date)
RETURNS TABLE(state_name text, wavg_modal numeric, rank int, quartile int)
LANGUAGE sql STABLE AS $$
  WITH per_state AS (
    -- volume-weighted modal price per state over the date range
    SELECT s.state_name,
           round(coalesce(sum(p.modal_price * p.arrival_tonnes) FILTER (WHERE p.arrival_tonnes > 0)
                          / nullif(sum(p.arrival_tonnes) FILTER (WHERE p.arrival_tonnes > 0), 0),
                          avg(p.modal_price)), 2) AS wavg_modal
    FROM analytics.price_ref p
    JOIN core.mandi m USING (mandi_id)
    JOIN core.district d USING (district_id)
    JOIN core.state s USING (state_id)
    WHERE p.commodity_id = p_commodity_id AND p.variety_id = p_variety_id
      AND p.price_date BETWEEN p_from AND p_to
    GROUP BY s.state_name
  )
  SELECT ps.state_name, ps.wavg_modal,
         -- state_name is in the ORDER BY, so ties never occur and rank() behaves like row_number()
         (rank() OVER (ORDER BY ps.wavg_modal DESC, ps.state_name))::int,
         (ntile(4) OVER (ORDER BY ps.wavg_modal DESC, ps.state_name))::int
  FROM per_state ps
  ORDER BY 3, 1
$$;
