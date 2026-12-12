-- Unify the two raw sources into staging.unified with typed columns, applying the
-- early reject rules. Rows failing a rule go to staging.rejected_rows (first match
-- wins: missing_key, non_quintal_unit, bad_price, min_gt_max); the rest go to
-- staging.unified. Later tasks load core.price_daily from staging.unified.
--
-- In staging.unified, commodity_name and variety hold a normalised KEY
-- (lower-case, whitespace collapsed, commodity remapped via core.commodity_name_map);
-- core.commodity / core.variety store the display name, whose lower() equals the key.

-- Safe casts: return NULL instead of failing on empty or malformed text.
CREATE FUNCTION core.to_num(t text) RETURNS numeric
LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
  SELECT CASE WHEN btrim($1) ~ '^[-+]?([0-9]+\.?[0-9]*|\.[0-9]+)$' THEN btrim($1)::numeric END
$$;

CREATE FUNCTION core.to_int(t text) RETURNS int
LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
  SELECT CASE WHEN core.to_num($1) BETWEEN -2147483648 AND 2147483647 THEN round(core.to_num($1))::int END
$$;

-- ISO dates only (YYYY-MM-DD), years 2000-2100; impossible dates such as 2025-02-30
-- and malformed text return NULL instead of raising (the row then becomes missing_key).
-- Plain SQL with no EXCEPTION block: a plpgsql handler opens a subtransaction, which
-- fails inside parallel workers and silently turned valid dates into NULL.
CREATE FUNCTION core.to_date_safe(t text) RETURNS date
LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
  -- Nested CASEs guarantee evaluation order, so no cast or make_date sees an invalid value.
  SELECT CASE WHEN btrim($1) ~ '^\d{4}-\d{2}-\d{2}$' THEN
    (SELECT CASE WHEN p.y BETWEEN 2000 AND 2100 AND p.m BETWEEN 1 AND 12 THEN
              (SELECT CASE WHEN p.d BETWEEN 1 AND extract(day FROM make_date(p.y, p.m, 1) + interval '1 month - 1 day')::int
                           THEN make_date(p.y, p.m, p.d) END)
            END
     FROM (SELECT substr(btrim($1), 1, 4)::int AS y, substr(btrim($1), 6, 2)::int AS m,
                  substr(btrim($1), 9, 2)::int AS d) p)
  END
$$;

-- Normalised matching key for commodity and variety names.
CREATE FUNCTION core.name_key(t text) RETURNS text
LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
  SELECT NULLIF(lower(btrim(regexp_replace($1, '\s+', ' ', 'g'))), '')
$$;

CREATE TEMP TABLE typed ON COMMIT DROP AS
WITH old_rows AS (
    -- Old file: typed, empty strings become NULL, grade fixed to 'NA'.
    SELECT 'old'::text AS source, core.to_int(id)::bigint AS source_row_id,
           core.to_date_safe(report_date) AS price_date,
           NULLIF(btrim(state_name), '') AS state_name, core.to_int(state_code) AS state_code,
           NULLIF(btrim(district_name), '') AS district_name, core.to_int(district_code) AS district_code,
           NULLIF(btrim(market_center), '') AS mandi_name, NULLIF(btrim(market_code), '') AS mandi_code,
           core.to_num(latitude) AS lat, core.to_num(longitude) AS lon,
           NULL::text AS category, NULL::int AS year_established,
           NULLIF(btrim(commodity_name), '') AS commodity_raw, NULLIF(btrim(commodity_type), '') AS commodity_group,
           NULLIF(btrim(variety), '') AS variety_raw, 'NA'::text AS grade,
           core.to_num(arrival_quantity) AS arrival_qty, lower(btrim(arrivals_unit)) AS arrival_unit,
           core.to_num(min_price) AS min_price, core.to_num(max_price) AS max_price,
           core.to_num(modal_price) AS modal_price, lower(btrim(price_unit)) AS price_unit
    FROM staging.raw_old
), new_rows AS (
    -- New file: same shape; it has a real grade, a category and a year of establishment.
    SELECT 'new', core.to_int(id)::bigint,
           core.to_date_safe(date),
           NULLIF(btrim(state_name), ''), core.to_int(state_code),
           NULLIF(btrim(district_name), ''), core.to_int(district_code),
           NULLIF(btrim(market_center_name), ''), NULLIF(btrim(market_center_code), ''),
           core.to_num(latitude), core.to_num(longitude),
           NULLIF(btrim(category), ''), core.to_int(year_of_establishment),
           NULLIF(btrim(commodity_name), ''), NULL,
           NULLIF(btrim(variety), ''), COALESCE(NULLIF(btrim(grade), ''), 'NA'),
           core.to_num(arrival_quantity), lower(btrim(arrival_units)),
           core.to_num(min_price), core.to_num(max_price),
           core.to_num(modal_price), lower(btrim(price_unit))
    FROM staging.raw_new
)
SELECT * FROM old_rows UNION ALL SELECT * FROM new_rows;

-- Early rejects: classify every row, the first failing rule wins.
CREATE TEMP TABLE classified ON COMMIT DROP AS
SELECT t.*,
       CASE
         WHEN price_date IS NULL OR state_code IS NULL OR state_name IS NULL OR district_code IS NULL OR district_name IS NULL
              OR mandi_code IS NULL OR mandi_name IS NULL OR commodity_raw IS NULL OR variety_raw IS NULL
              THEN 'missing_key'
         WHEN price_unit IS NULL OR price_unit NOT IN ('rs./quintal', 'rs/quintal') THEN 'non_quintal_unit'
         WHEN modal_price IS NULL OR min_price IS NULL OR max_price IS NULL
              OR modal_price <= 0 OR min_price <= 0 OR max_price <= 0 THEN 'bad_price'
         WHEN min_price > max_price OR modal_price < min_price OR modal_price > max_price THEN 'min_gt_max'
       END AS reason
FROM typed t;

INSERT INTO staging.rejected_rows (source, source_row_id, reason, detail)
SELECT source, source_row_id, reason,
       format('date=%s mandi=%s commodity=%s variety=%s price_unit=%s min=%s modal=%s max=%s',
              price_date, mandi_code, commodity_raw, variety_raw, price_unit, min_price, modal_price, max_price)
FROM classified
WHERE reason IS NOT NULL;

-- Surviving rows, typed. Coordinates outside India's range are treated as missing.
CREATE UNLOGGED TABLE staging.unified AS
SELECT c.source, c.source_row_id, c.price_date, c.state_name, c.state_code,
       c.district_name, c.district_code, c.mandi_name, c.mandi_code,
       CASE WHEN c.lat BETWEEN 6 AND 38 AND c.lon BETWEEN 68 AND 98 THEN round(c.lat, 6)::numeric(9,6) END AS latitude,
       CASE WHEN c.lat BETWEEN 6 AND 38 AND c.lon BETWEEN 68 AND 98 THEN round(c.lon, 6)::numeric(9,6) END AS longitude,
       c.category, c.year_established,
       -- canonical commodity key: remap through the manual map when a mapping exists
       COALESCE(core.name_key(m.commodity_name), core.name_key(c.commodity_raw)) AS commodity_name,
       c.commodity_group,
       core.name_key(c.variety_raw) AS variety,
       c.grade,
       CASE WHEN c.arrival_unit IN ('tonnes', 'metric tonnes') THEN c.arrival_qty END AS arrival_tonnes,
       c.min_price, c.max_price, c.modal_price
FROM classified c
LEFT JOIN core.commodity_name_map m ON core.name_key(m.raw_name) = core.name_key(c.commodity_raw)
WHERE c.reason IS NULL;
