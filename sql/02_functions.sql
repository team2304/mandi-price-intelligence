-- Normalise a mandi/market name for matching across files.
-- Steps (in order): lowercase; drop the whole words apmc, market yard, market,
-- mandi, yard and f&v (f&v is handled first because '&' is not a word character);
-- turn every non [a-z0-9] character into a space; collapse runs of spaces; trim.
CREATE OR REPLACE FUNCTION core.norm_name(text) RETURNS text
LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
  SELECT btrim(
           regexp_replace(
             regexp_replace(
               regexp_replace(
                 regexp_replace(lower($1), '\mf&v\M', ' ', 'g'),
                 '\m(market yard|apmc|market|mandi|yard)\M', ' ', 'g'),
               '[^a-z0-9]', ' ', 'g'),
             ' +', ' ', 'g'))
$$;

-- Great-circle distance in kilometres between two lat/lon points (haversine formula).
-- Earth radius R = 6371.0088 km. STRICT: returns NULL if any argument is NULL.
CREATE OR REPLACE FUNCTION core.haversine_km(lat1 float8, lon1 float8, lat2 float8, lon2 float8) RETURNS float8
LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE AS $$
  SELECT 2 * 6371.0088 * asin(sqrt(
           power(sin(radians(lat2 - lat1) / 2), 2)
           + cos(radians(lat1)) * cos(radians(lat2)) * power(sin(radians(lon2 - lon1) / 2), 2)))
$$;
