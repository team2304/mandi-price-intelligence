-- Load core.price_daily from staging.unified. Two late reject rules run here, in order:
--   1. implausible_price: modal < 0.1x or > 10x the commodity's median modal for the
--      same calendar month (all mandis, varieties, grades, both sources), computed
--      BEFORE de-duplication.
--   2. duplicate: more than one row for the natural key
--      (price_date, mandi_id, commodity_id, variety_id, grade); the 'new' source wins,
--      then the lowest source_row_id; the others are rejected.
-- Everything else is inserted into core.price_daily in one INSERT ... SELECT.
-- Implausible arrivals are NOT a reject: the price row is kept but arrival_tonnes is set to NULL
-- when arrival_tonnes > 20x a reference median (among the rows being loaded, positive arrivals only):
--   - the median of the same (mandi_id, commodity_id), if that pair has at least 10 positive arrivals;
--   - otherwise the commodity's national median (the pair is too small to judge itself).
-- Such outliers (e.g. 24,110 t at one mandi) would otherwise distort arrival-weighted averages.
-- The number of nulled arrivals is kept in staging.nulled_arrivals and shown in staging.load_report.

-- Fresh tables have no statistics; without them the planner picks nested loops on 26M rows.
ANALYZE staging.unified;
ANALYZE staging.mandi_lookup;

-- One median per (commodity key, calendar month), computed in a single GROUP BY.
CREATE TEMP TABLE medians ON COMMIT DROP AS
SELECT commodity_name, date_trunc('month', price_date)::date AS month_start,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY modal_price)::numeric AS median_modal
FROM staging.unified
GROUP BY 1, 2;
ANALYZE medians;

CREATE TEMP TABLE resolved ON COMMIT DROP AS
WITH keyed AS (
    -- Resolve ids for each row and attach its commodity-month median.
    SELECT u.source, u.source_row_id, u.price_date, ml.mandi_id, c.commodity_id, v.variety_id,
           u.grade, u.arrival_tonnes, u.min_price, u.max_price, u.modal_price, md.median_modal
    FROM staging.unified u
    JOIN staging.mandi_lookup ml
      ON ml.source = u.source AND ml.state_code = u.state_code AND ml.mandi_code = u.mandi_code
    JOIN core.commodity c ON core.name_key(c.commodity_name) = u.commodity_name
    JOIN core.variety v ON v.commodity_id = c.commodity_id AND core.name_key(v.variety_name) = u.variety
    JOIN medians md ON md.commodity_name = u.commodity_name
                   AND md.month_start = date_trunc('month', u.price_date)::date
)
SELECT *, (modal_price < 0.1 * median_modal OR modal_price > 10 * median_modal) AS implausible
FROM keyed;

INSERT INTO staging.rejected_rows (source, source_row_id, reason, detail)
SELECT source, source_row_id, 'implausible_price',
       format('modal %s vs median %s', modal_price, round(median_modal, 2))
FROM resolved
WHERE implausible;

CREATE TEMP TABLE ranked ON COMMIT DROP AS
SELECT r.*,
       -- Row 1 per natural key is kept: new source first, then lowest source row id.
       row_number() OVER (PARTITION BY price_date, mandi_id, commodity_id, variety_id, grade
                          ORDER BY (source = 'new') DESC, source_row_id) AS rn
FROM resolved r
WHERE NOT implausible;

INSERT INTO staging.rejected_rows (source, source_row_id, reason, detail)
SELECT source, source_row_id, 'duplicate',
       format('date=%s mandi_id=%s commodity_id=%s variety_id=%s grade=%s', price_date, mandi_id, commodity_id, variety_id, grade)
FROM ranked
WHERE rn > 1;

-- Arrival cap per (mandi, commodity): 20x the pair's own median when it has >= 10 positive arrivals,
-- else 20x the commodity's national median. Medians come from single GROUP BYs over the rows to be loaded.
CREATE TEMP TABLE arrival_caps ON COMMIT DROP AS
WITH pair AS (  -- positive-arrival count and median per (mandi, commodity)
    SELECT mandi_id, commodity_id, count(*) AS n,
           percentile_cont(0.5) WITHIN GROUP (ORDER BY arrival_tonnes)::numeric AS median_arrival
    FROM ranked
    WHERE rn = 1 AND arrival_tonnes > 0
    GROUP BY mandi_id, commodity_id
), national AS (  -- national median positive arrival per commodity
    SELECT commodity_id,
           percentile_cont(0.5) WITHIN GROUP (ORDER BY arrival_tonnes)::numeric AS median_arrival
    FROM ranked
    WHERE rn = 1 AND arrival_tonnes > 0
    GROUP BY commodity_id
)
SELECT p.mandi_id, p.commodity_id,
       20 * CASE WHEN p.n >= 10 THEN p.median_arrival ELSE nat.median_arrival END AS cap
FROM pair p
JOIN national nat USING (commodity_id);
ANALYZE arrival_caps;

INSERT INTO core.price_daily (price_date, mandi_id, commodity_id, variety_id, grade,
                              arrival_tonnes, min_price, max_price, modal_price)
SELECT r.price_date, r.mandi_id, r.commodity_id, r.variety_id, r.grade,
       -- arrival above the cap becomes NULL; the price row stays
       CASE WHEN r.arrival_tonnes > ac.cap THEN NULL ELSE r.arrival_tonnes END,
       r.min_price, r.max_price, r.modal_price
FROM ranked r
LEFT JOIN arrival_caps ac USING (mandi_id, commodity_id)
WHERE r.rn = 1;

-- Count of nulled arrivals, read by staging.load_report (99_finalize.sql).
CREATE TABLE staging.nulled_arrivals AS
SELECT count(*)::bigint AS n
FROM ranked r
JOIN arrival_caps ac USING (mandi_id, commodity_id)
WHERE r.rn = 1 AND r.arrival_tonnes > ac.cap;
