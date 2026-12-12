-- Dashboard lookups: ordering helpers so the dashboard's default selections show data.
--   analytics.commodities_by_activity(as_of)          crops ordered by price reports in [as_of-6, as_of]
--   analytics.home_mandis_for(commodity_id, as_of)    mandis with coordinates, ordered by that crop's reports

CREATE FUNCTION analytics.commodities_by_activity(p_as_of date DEFAULT NULL)
RETURNS TABLE(commodity_id int, commodity_name text, recent_reports bigint)
LANGUAGE sql STABLE AS $$
    WITH params AS (  -- resolve as_of once
        SELECT coalesce(p_as_of, analytics.data_max_date()) AS as_of
    ), recent AS (  -- report count per crop over the last 7 days (scalar-subquery bounds push below price_ref's window)
        SELECT r.commodity_id, count(*) AS n
        FROM analytics.price_ref r
        WHERE r.price_date BETWEEN (SELECT as_of FROM params) - 6 AND (SELECT as_of FROM params)
        GROUP BY r.commodity_id
    )
    SELECT c.commodity_id, c.commodity_name, coalesce(rc.n, 0)::bigint
    FROM core.commodity c
    LEFT JOIN recent rc USING (commodity_id)
    ORDER BY coalesce(rc.n, 0) DESC, c.commodity_name
$$;

CREATE FUNCTION analytics.home_mandis_for(p_commodity_id int, p_as_of date DEFAULT NULL)
RETURNS TABLE(mandi_id int, label text, recent_reports bigint)
LANGUAGE sql STABLE AS $$
    WITH params AS (  -- resolve as_of once
        SELECT coalesce(p_as_of, analytics.data_max_date()) AS as_of
    ), recent AS (  -- this crop's report count per mandi over the last 7 days
        SELECT r.mandi_id, count(*) AS n
        FROM analytics.price_ref r
        WHERE r.commodity_id = p_commodity_id
          AND r.price_date BETWEEN (SELECT as_of FROM params) - 6 AND (SELECT as_of FROM params)
        GROUP BY r.mandi_id
    )
    SELECT m.mandi_id,
           m.mandi_name || ', ' || d.district_name || ', ' || s.state_name,
           coalesce(rc.n, 0)::bigint
    FROM core.mandi m
    JOIN core.district d USING (district_id)
    JOIN core.state s USING (state_id)
    LEFT JOIN recent rc USING (mandi_id)
    WHERE m.latitude IS NOT NULL AND m.longitude IS NOT NULL   -- no coordinates: cannot be a home mandi
    ORDER BY coalesce(rc.n, 0) DESC, 2
$$;
