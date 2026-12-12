-- Indexes chosen from the "before" EXPLAIN ANALYZE plans (docs/perf/before_*.txt, docs/performance.md).
-- Runs after the bulk load (07_prices.sql) so the data is loaded without index maintenance.
-- On the partitioned parent, CREATE INDEX creates one index per yearly partition.

-- Fixes F3 (analytics.state_ranking) and F1 (analytics.where_to_sell_core):
--   F3 plan node "Seq Scan on price_daily_2025 p" filtered commodity_id/variety_id and read the whole
--   year partition for ~63k matching rows; F1 "Index Scan using price_daily_2026_pkey" had to filter
--   commodity_id/variety_id as non-index-range conditions on the (price_date, ...) primary key.
--   Leading with (commodity_id, variety_id) then range on price_date matches both predicates.
CREATE INDEX price_daily_commodity_variety_date_idx
    ON core.price_daily (commodity_id, variety_id, price_date);
