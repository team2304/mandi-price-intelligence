-- Lookups for the Mandi Khata web UI.
--   analytics.varieties_near(commodity_id, home_mandi_id, radius_km, as_of)    varieties reported in [as_of-6, as_of] within the radius, with market counts
--   analytics.smallest_radius_with_data(commodity_id, home_mandi_id, ladder, as_of)  first radius on the ladder where varieties_near is non-empty
--   analytics.mandi_location(mandi_id)                                         label and coordinates of one mandi

DROP FUNCTION IF EXISTS analytics.varieties_near(int, int, numeric, date);
CREATE FUNCTION analytics.varieties_near(
    p_commodity_id int, p_home_mandi_id int, p_radius_km numeric, p_as_of date DEFAULT NULL)
RETURNS TABLE(variety_id int, variety_name text, markets bigint)
LANGUAGE sql STABLE AS $$
    WITH params AS (  -- resolve as_of once
        SELECT coalesce(p_as_of, analytics.data_max_date()) AS as_of
    ), home AS (  -- home mandi coordinates (no row if unknown or without location)
        SELECT m.latitude::float8 AS lat, m.longitude::float8 AS lon
        FROM core.mandi m
        WHERE m.mandi_id = p_home_mandi_id AND m.latitude IS NOT NULL AND m.longitude IS NOT NULL
    ), recent AS (  -- this crop's reports in the last 7 days (scalar-subquery bounds push below price_ref's window)
        SELECT r.variety_id, r.mandi_id
        FROM analytics.price_ref r
        WHERE r.commodity_id = p_commodity_id
          AND r.price_date BETWEEN (SELECT as_of FROM params) - 6 AND (SELECT as_of FROM params)
    ), in_range AS (  -- distinct mandis within the radius: bounding box first, then exact haversine
        SELECT DISTINCT rc.variety_id, rc.mandi_id
        FROM recent rc
        JOIN core.mandi m ON m.mandi_id = rc.mandi_id
        JOIN home h
          ON m.latitude  BETWEEN h.lat - p_radius_km::float8 / 111.2 AND h.lat + p_radius_km::float8 / 111.2
         AND m.longitude BETWEEN h.lon - p_radius_km::float8 / (111.2 * cos(radians(h.lat)))
                             AND h.lon + p_radius_km::float8 / (111.2 * cos(radians(h.lat)))
        WHERE core.haversine_km(h.lat, h.lon, m.latitude::float8, m.longitude::float8) <= p_radius_km::float8
    )
    SELECT v.variety_id, v.variety_name, count(*)::bigint AS markets
    FROM in_range ir
    JOIN core.variety v ON v.variety_id = ir.variety_id
    GROUP BY v.variety_id, v.variety_name
    ORDER BY markets DESC, v.variety_name
$$;

DROP FUNCTION IF EXISTS analytics.smallest_radius_with_data(int, int, int[], date);
CREATE FUNCTION analytics.smallest_radius_with_data(
    p_commodity_id int, p_home_mandi_id int,
    p_ladder int[] DEFAULT '{25,50,100,150,200,300}', p_as_of date DEFAULT NULL)
RETURNS int
LANGUAGE sql STABLE AS $$
    SELECT min(r)
    FROM unnest(p_ladder) AS r
    WHERE EXISTS (SELECT 1 FROM analytics.varieties_near(p_commodity_id, p_home_mandi_id, r::numeric, p_as_of))
$$;

DROP FUNCTION IF EXISTS analytics.mandi_location(int);
CREATE FUNCTION analytics.mandi_location(p_mandi_id int)
RETURNS TABLE(mandi_id int, label text, latitude numeric, longitude numeric)
LANGUAGE sql STABLE AS $$
    SELECT m.mandi_id,
           m.mandi_name || ', ' || d.district_name || ', ' || s.state_name,
           m.latitude, m.longitude
    FROM core.mandi m
    JOIN core.district d USING (district_id)
    JOIN core.state s USING (state_id)
    WHERE m.mandi_id = p_mandi_id
$$;
