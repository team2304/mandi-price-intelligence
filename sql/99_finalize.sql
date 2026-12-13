-- Final step: ANALYZE the core tables, then populate every materialized view in the analytics
-- schema (they are created WITH NO DATA; none may exist yet), and expose staging.load_report with the row accounting
-- (raw rows, rejects by reason, rows loaded). Step names are stable for ordering.

ANALYZE core.price_daily;
ANALYZE core.mandi;
ANALYZE core.commodity;
ANALYZE core.variety;
ANALYZE core.district;
ANALYZE core.state;

DO $$
DECLARE mv record;
BEGIN
  FOR mv IN SELECT schemaname, matviewname FROM pg_matviews WHERE schemaname = 'analytics' LOOP
    EXECUTE format('REFRESH MATERIALIZED VIEW %I.%I', mv.schemaname, mv.matviewname);
  END LOOP;
END
$$;

CREATE VIEW staging.load_report AS
SELECT 'raw_old'::text AS step, count(*)::bigint AS n FROM staging.raw_old
UNION ALL
SELECT 'raw_new', count(*) FROM staging.raw_new
UNION ALL
-- one row per reject reason
SELECT 'rejected:' || reason, count(*) FROM staging.rejected_rows GROUP BY reason
UNION ALL
SELECT 'loaded:price_daily', count(*) FROM core.price_daily
UNION ALL
-- arrivals set to NULL by the implausible-arrival rule in 07_prices.sql (price rows are kept)
SELECT 'nulled:implausible_arrival', n FROM staging.nulled_arrivals;
