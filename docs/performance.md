# Performance evidence (full data, 26.1M rows)

All numbers below come from the files in `docs/perf/` (`full_load.txt`, `before_*.txt`, `after_*.txt`),
produced on the author's Windows laptop with PostgreSQL 17.12 (portable install, default server settings).
The load was run with `python scripts/run_pipeline.py --source full --db mandi`; the benchmark with
`python scripts/benchmark.py --phase {before,after}`.

## 1. Bulk load (`docs/perf/full_load.txt`)

Strategy: `COPY` into staging tables (TEXT columns), clean and type with set-based SQL, load the yearly
partitions of `core.price_daily`, build indexes **after** the load (`08_indexes.sql` sorts after `07_prices.sql`),
then `ANALYZE`. The pipeline sets `work_mem = 256MB` and `maintenance_work_mem = 1GB` for its own session only;
`postgresql.conf` is untouched.

| Step | Seconds |
|---|---|
| COPY both raw CSVs into staging (`load_raw`) | 58.33 |
| 05_unify.sql (both sources typed and unified, early rejects) | 461.27 |
| 06_dimensions.sql (states, districts, mandi matching, commodities, varieties) | 178.67 |
| 07_prices.sql (implausible and duplicate rejects, load `price_daily`) | 519.49 |
| 13_trends.sql (materialized views) | 104.33 |
| 99_finalize.sql (ANALYZE, MV refresh, load report) | 135.59 |
| All other files (00-04, 10-12) | under 0.1 each |
| **Whole `run_pipeline.py` run (wall clock)** | **24m18s** |
| 08_indexes.sql, applied afterwards (see section 3) | 11.33 |

Row accounting (`staging.load_report`):

| step | rows |
|---|---|
| raw_old | 22,642,741 |
| raw_new | 3,861,467 |
| rejected: bad_price | 17,159 |
| rejected: duplicate | 1,400 |
| rejected: implausible_price | 157,370 |
| rejected: min_gt_max | 8,578 |
| rejected: missing_key | 27,245 |
| rejected: non_quintal_unit | 166,777 |
| **loaded: price_daily** | **26,125,679** |

Mandi match report (`staging.mandi_match_report`): matched 1,084; new-file only 2,128; old-file only 4,978.

Partitions (rows are `reltuples` estimates, sizes include indexes at that time): 2021 3,562,136 (379 MB), 2022 4,165,530 (443 MB),
2023 4,109,514 (438 MB), 2024 5,184,644 (552 MB), 2025 6,452,697 (690 MB), 2026 2,652,596 (294 MB), default 0.

## 2. Before / after

Method: each query runs 5 times in one session; `auto_explain` (`log_analyze`, `log_buffers`,
`log_nested_statements`, `log_level = notice`) captures the plans, including those inside the SQL functions.
F1 = `analytics.where_to_sell_core` for Onion at Lasalgaon (mandi_id 5498, Nashik), radius 100 km, default as_of.
F2 = `analytics.price_alerts()` at the default as_of (national). F3 = `analytics.state_ranking` for Onion, 2025-01-01 to 2025-12-31.
"Before" = full load with no extra indexes (only the primary key `(price_date, mandi_id, commodity_id, variety_id, grade)` per partition).

| Query | Before median (ms) | After median (ms) | Key plan change |
|---|---|---|---|
| F1 where_to_sell (3 rows) | 30.2 | 12.7 | `Index Scan using price_daily_2026_pkey` (commodity/variety only as per-row filter after a date-range scan) -> `Index Scan using price_daily_2026_commodity_id_variety_id_price_date_idx` (all three predicates are index conditions; older partitions use Bitmap Index Scan) |
| F2 price_alerts (1,270 rows) | 1896.7 | 1891.7 | none: still `Index Scan using price_daily_2026_pkey` (593,570 rows, 145 ms) feeding a window sort (`external merge`, 17,944 kB on disk) |
| F3 state_ranking (20 rows) | 689.1 | 308.8 | `Seq Scan on price_daily_2025 p` (517 ms, 6,388,316 rows removed by filter, `read=56185` buffers) -> `Bitmap Index Scan on price_daily_2025_commodity_id_variety_id_price_date_idx` + `Bitmap Heap Scan` (99.8 ms for the same 63,084 rows) |

Raw timings (ms): F1 before 37.2, 32.9, 27.8, 28.2, 30.2, after 16.3, 12.7, 11.5, 16.3, 11.9. F2 before 1931.8, 1862.8, 1896.7, 1901.5, 1872.8,
after 1901.7, 1874.8, 1893.2, 1891.7, 1861.8. F3 before 691.3, 692.2, 689.1, 673.9, 681.6, after 324.0, 320.4, 308.8, 306.2, 304.6.

Note: the brief expected sequential scans on `price_daily` partitions in the "before" plans. Only F3 shows one;
the primary key already leads with `price_date`, so F1 and F2 date-range scans used it before any extra index existed.

## 3. Partition pruning

`core.price_daily` is partitioned by year. F3 asks for 2025 only, and its plans (`before_f3_state_ranking.txt`,
`after_f3_state_ranking.txt`) touch only `price_daily_2025`, never the other five partitions or the default partition:

```
->  Bitmap Heap Scan on price_daily_2025 p  (actual time=4.978..99.840 rows=63084 loops=1)
      ->  Bitmap Index Scan on price_daily_2025_commodity_id_variety_id_price_date_idx  (rows=63084)
```

F1's plans show the other side: partitions outside the 30-day window appear as `(never executed)` (the date bounds come from an
InitPlan, so pruning happens at run time) and only `price_daily_2026` is actually read:
`Index Scan using price_daily_2026_commodity_id_variety_id_price_date_idx ... rows=5014`.

## 4. Indexes (`sql/08_indexes.sql`)

**`price_daily_commodity_variety_date_idx` on `core.price_daily (commodity_id, variety_id, price_date)`** (one index per partition).
Every analytics query compares one commodity and variety over a date range. The primary key leads with `price_date`, so it can only
use the date range and has to check commodity and variety row by row, or the planner gives up and scans the whole partition. With
the new index all three predicates become index conditions. F3 stopped reading the 2025 partition sequentially (517 ms scan, 56,185
buffers read from disk) and fetches just its 63,084 rows through a bitmap scan (99.8 ms), which brought the query from 689.1 ms to 308.8 ms.
F1 went from 30.2 ms to 12.7 ms by the same mechanism, because its recent-window scan on `price_daily_2026` no longer filters commodity and variety after the fact.

**Considered and not kept:** an index leading with `mandi_id` (for per-mandi history). No plan node in the three benchmarked queries looks
rows up by mandi on `price_daily`, so it would change no plan and only slow loads. F2 was not improved by any index: it reads the
whole 37-day national window for every commodity (593,570 rows from the 2026 partition via the primary key, about 145 ms),
and its remaining time (about 1.9 s) is the window sort/aggregate, which spills to disk (17,944 kB `external merge`). Reducing that would need a query rewrite or
more `work_mem`, which is out of scope for an indexing pass.

## 5. Reproduce

```
python scripts/run_pipeline.py --source full --db mandi   # ~24 min on the author's laptop (08_indexes.sql runs after 07_prices.sql)
python scripts/benchmark.py --phase after
```
