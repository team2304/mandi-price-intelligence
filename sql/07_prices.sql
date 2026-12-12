-- Load core.price_daily from staging.unified. Two late reject rules run here, in order:
--   1. implausible_price: modal < 0.1x or > 10x the commodity's median modal for the
--      same calendar month (all mandis, varieties, grades, both sources), computed
--      BEFORE de-duplication.
--   2. duplicate: more than one row for the natural key
--      (price_date, mandi_id, commodity_id, variety_id, grade); the 'new' source wins,
--      then the lowest source_row_id; the others are rejected.
-- Everything else is inserted into core.price_daily in one INSERT ... SELECT.
-- staging.unified commodity_name / variety hold lower-case keys; they are matched to the
-- core display names with core.name_key(), as documented in 05_unify.sql.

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

INSERT INTO core.price_daily (price_date, mandi_id, commodity_id, variety_id, grade,
                              arrival_tonnes, min_price, max_price, modal_price)
SELECT price_date, mandi_id, commodity_id, variety_id, grade,
       arrival_tonnes, min_price, max_price, modal_price
FROM ranked
WHERE rn = 1;
