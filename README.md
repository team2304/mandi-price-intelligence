# Mandi Price Intelligence: where should a farmer sell today?

![Dashboard walkthrough](docs/screenshots/dashboard.gif)

A SQL-first project on real Indian wholesale market (APMC / mandi) prices. About 26.1 million
daily price reports from 2021-01-01 to 2026-05-31 are loaded into PostgreSQL 17 by a pure-SQL ELT
pipeline. Three analytics functions answer the questions a farmer or trader actually asks:

1. **Where to sell:** which mandis near me pay more than my own mandi for this crop today?
2. **Price alerts:** which prices have just spiked or crashed against their own recent history?
3. **Trends:** how do prices move year over year, through the seasons, and across states?

All business logic lives in `.sql` files under [`sql/`](sql/). Python only runs the SQL files, passes
parameters and displays results. A small Streamlit dashboard sits on top.

## What this shows

| SQL skill | Where to look |
|---|---|
| Set-based ELT: `COPY` into TEXT staging tables, safe casts, typed and unified in a few big statements | [`01_staging.sql`](sql/01_staging.sql), [`05_unify.sql`](sql/05_unify.sql), [`07_prices.sql`](sql/07_prices.sql) |
| Data-quality rules with an audit trail (`rejected_rows`, `load_report`, `mandi_match_report`) | [`05_unify.sql`](sql/05_unify.sql), [`07_prices.sql`](sql/07_prices.sql), [`99_finalize.sql`](sql/99_finalize.sql) |
| Entity matching across two sources (name normalisation, grouping, tie-breaking, manual overrides) | [`02_functions.sql`](sql/02_functions.sql), [`04_seed_maps.sql`](sql/04_seed_maps.sql), [`06_dimensions.sql`](sql/06_dimensions.sql) |
| Normalised schema with keys, `CHECK` constraints and foreign keys | [`03_core_tables.sql`](sql/03_core_tables.sql) |
| Declarative range partitioning by year, with partition pruning | [`03_core_tables.sql`](sql/03_core_tables.sql), [`docs/performance.md`](docs/performance.md) |
| Window functions: `row_number` (grade rule), `RANGE` frames (30-day stats), `lag` (year over year), `rank`, `ntile` | [`10_analytics_base.sql`](sql/10_analytics_base.sql), [`12_price_alerts.sql`](sql/12_price_alerts.sql), [`13_trends.sql`](sql/13_trends.sql) |
| CTE pipelines, `LATERAL`, `DISTINCT ON`, ordered-set aggregate `percentile_cont` | [`11_where_to_sell.sql`](sql/11_where_to_sell.sql) |
| Geospatial maths in plain SQL (haversine plus a bounding-box prefilter) | [`02_functions.sql`](sql/02_functions.sql), [`11_where_to_sell.sql`](sql/11_where_to_sell.sql) |
| Materialized views with indexes, refreshed at the end of the load | [`13_trends.sql`](sql/13_trends.sql), [`99_finalize.sql`](sql/99_finalize.sql) |
| Gap-safe time series (`generate_series` dense calendar, so year over year never compares the wrong month) | [`13_trends.sql`](sql/13_trends.sql) |
| SQL and PL/pgSQL functions: pure logic in `LANGUAGE sql`, a thin guard in `plpgsql` | [`11_where_to_sell.sql`](sql/11_where_to_sell.sql), [`14_dashboard_lookups.sql`](sql/14_dashboard_lookups.sql) |
| Indexing driven by `EXPLAIN (ANALYZE, BUFFERS)` evidence, measured before and after | [`08_indexes.sql`](sql/08_indexes.sql), [`scripts/benchmark.py`](scripts/benchmark.py), [`docs/performance.md`](docs/performance.md) |
| Tested SQL: edge-case fixtures (flat history, gaps, missing location, duplicates) | [`tests/`](tests/) |

## Architecture

```mermaid
flowchart LR
    A[(Old source CSV<br/>22.6M rows)] --> S
    B[(New source CSV<br/>3.9M rows)] --> S
    S["staging.raw_old / raw_new<br/>(COPY, all TEXT)"] --> U["staging.unified<br/>typed, early rejects"]
    U --> D["core dimensions<br/>state, district, mandi,<br/>commodity, variety"]
    U --> P[("core.price_daily<br/>partitioned by year")]
    D --> P
    U -. rejects .-> R[staging.rejected_rows]
    P --> V["analytics.price_ref<br/>one row per day, mandi, crop, variety"]
    V --> F1["where_to_sell()"]
    V --> F2["price_alerts()"]
    V --> MV["materialized views<br/>monthly state / national"]
    MV --> F3["trend_yoy(), seasonality(),<br/>state_ranking()"]
    F1 --> UI[Streamlit dashboard]
    F2 --> UI
    F3 --> UI
```

`run_pipeline.py` executes the numbered files in order. Each file runs in its own transaction, and
every run rebuilds from scratch (`00_schemas.sql` drops and recreates the schemas), so re-running
gives identical counts and no leftover objects.

## Data model

```mermaid
erDiagram
    state ||--o{ district : has
    district ||--o{ mandi : has
    commodity ||--o{ variety : has
    mandi ||--o{ price_daily : reports
    commodity ||--o{ price_daily : "priced as"
    variety ||--o{ price_daily : "priced as"

    state { int state_id PK
            text state_name
            int lgd_code }
    district { int district_id PK
               int state_id FK
               text district_name }
    mandi { int mandi_id PK
            int district_id FK
            text mandi_name
            numeric latitude
            numeric longitude
            text old_code
            text new_code }
    commodity { int commodity_id PK
                text commodity_name }
    variety { int variety_id PK
              int commodity_id FK
              text variety_name }
    price_daily { date price_date PK
                  int mandi_id PK
                  int commodity_id PK
                  int variety_id PK
                  text grade PK
                  numeric arrival_tonnes
                  numeric min_price
                  numeric max_price
                  numeric modal_price }
```

The full dataset has 32 states, 642 districts, 4,464 mandis, 429 commodities and 1,868 varieties.
Prices are stored in Rs per quintal and arrivals in tonnes. `price_daily` has a primary key on
`(price_date, mandi_id, commodity_id, variety_id, grade)` and a `CHECK` that
`min <= modal <= max` and `modal > 0`.

## Questions, queries, results

The examples below were run on the full data (`as_of` = 2026-05-31, the latest loaded day). Crop:
Onion (variety "Other", the default variety: the one with the most arrivals at the home mandi in the last 90 days). Home mandi: Lasalgaon
Apmc in Nashik, Maharashtra, India's largest onion market.

### 1. Where should I sell? ([`sql/11_where_to_sell.sql`](sql/11_where_to_sell.sql))

Ranks mandis within a radius by how much more a farmer would net than at the home mandi, after an
optional transport cost per quintal-km. If the home mandi has no report in the last 7 days, the
baseline falls back to the median of the home district's latest prices.

```sql
with recent as (  -- every report of this crop in the last 30 days
    select p.mandi_id, p.price_date, p.modal_price
    from analytics.price_ref p
    where p.commodity_id = p_commodity_id and p.variety_id = p_variety_id
      and p.price_date between (select as_of from params) - 29 and (select as_of from params)
), latest as (  -- latest price per mandi within the last 7 days
    select distinct on (r.mandi_id) r.mandi_id, r.price_date, r.modal_price
    from recent r
    where r.price_date >= (select as_of from params) - 6
    order by r.mandi_id, r.price_date desc
), candidates as (  -- mandis in range: bounding box first, then exact haversine
    ...
    where core.haversine_km(h.lat, h.lon, m.latitude::float8, m.longitude::float8) <= p_radius_km::float8
)
```

```sql
select * from analytics.where_to_sell_core(270, 1065, 2773, 100);  -- Onion, Lasalgaon, 100 km
```

| rank | mandi | district | km | modal (Rs/qtl) | reported | vs own 30-day avg | gain vs baseline (Rs/qtl) |
|---|---|---|---|---|---|---|---|
| 1 | Rahata Apmc | Ahilyanagar | 64.1 | 1200 | 2026-05-31 | +46.9% | +3.5 |
| 2 | Rahuri Apmc | Ahilyanagar | 72.0 | 1000 | 2026-05-31 | +30.9% | -196.5 |
| 3 | Lasur Station Apmc | Chhatrapati Sambhajinagar | 83.6 | 800 | 2026-05-30 | +29.6% | -396.5 |

The baseline here is 1196.5 Rs/qtl (district median, because Lasalgaon itself had no report in the
7 days before `as_of`). The honest answer on this day is "stay local": only Rahata beats the
baseline, and by a few rupees. The `vs own 30-day avg` column shows all three are trading well
above their own recent average.

![Where to sell tab](docs/screenshots/where_to_sell.png)

### 2. What just spiked or crashed? ([`sql/12_price_alerts.sql`](sql/12_price_alerts.sql))

Flags a mandi/crop/variety series when today's modal price is at least 2 sample standard deviations
from the trailing 30 days. It needs 10 or more observations and a non-zero spread, so flat series
are never flagged and there is no division by zero.

```sql
stats as (  -- the RANGE frame excludes the current row, so for the as_of row it covers [as_of - 30, as_of - 1]
    select s.*,
           avg(s.modal_price)         over w as mean_30d,
           stddev_samp(s.modal_price) over w as sd_30d,
           count(*)                   over w as n_obs
    from scoped s
    window w as (partition by s.mandi_id, s.commodity_id, s.variety_id
                 order by s.price_date
                 range between interval '30 days' preceding and interval '1 day' preceding)
)
```

```sql
select * from analytics.price_alerts();  -- 1,270 alerts on 2026-05-31; top 5 by |z|
```

| mandi | state | crop | variety | modal | 30-day mean | z | direction |
|---|---|---|---|---|---|---|---|
| Dharmapuri (Uzhavar Sandhai) | Tamil Nadu | Elephant Yam | Elephant Yam (Suran) | 6550 | 3457 | 142.49 | spike |
| Sidhi Apmc | Madhya Pradesh | Wheat | Mill Quality | 2300 | 2627 | -101.47 | crash |
| Beohari Apmc | Madhya Pradesh | Wheat | Mill Quality | 2300 | 2594 | -53.54 | crash |
| Karimangalam (Uzhavar Sandhai) | Tamil Nadu | Beetroot | Beetroot | 2750 | 4733 | -28.89 | crash |
| Palari Apmc | Madhya Pradesh | Wheat | Local | 2310 | 2402 | -27.37 | crash |

Very large |z| values come from series with a tiny standard deviation (a mandi that quotes the
same price for weeks), so the list is ordered by |z| but is best read together with the 30-day mean
and the actual price move. The dashboard shows both.

![Price alerts tab](docs/screenshots/price_alerts.png)

### 3. How do prices move over time and across states? ([`sql/13_trends.sql`](sql/13_trends.sql))

Monthly arrival-weighted prices are precomputed into materialized views (state and national).
`trend_yoy` densifies the calendar with `generate_series` and then takes `lag(.., 12)`, so a missing
month yields NULL instead of a comparison with the wrong month.

```sql
dense as (  -- dense series with prior-year value (exactly 12 rows back)
    select m.month, n.wavg_modal,
           lag(n.wavg_modal, 12) over (order by m.month) as prev_year_modal
    from months m left join nat n using (month)
)
```

```sql
select * from analytics.state_ranking(270, 1065, date '2025-01-01', date '2025-12-31');
```

Onion, 2025: highest-priced states (20 states ranked in total)

| rank | state | weighted modal (Rs/qtl) | quartile |
|---|---|---|---|
| 1 | Nagaland | 5108.53 | 1 |
| 2 | Manipur | 3742.98 | 1 |
| 3 | Tripura | 3197.91 | 1 |
| 4 | Assam | 2778.11 | 1 |
| 5 | Kerala | 2463.37 | 1 |

The three lowest are Uttar Pradesh (1225.71), Madhya Pradesh (1225.86) and Maharashtra (1284.86).

```sql
select * from analytics.trend_yoy(270, 1065);  -- national monthly Onion price vs the same month a year earlier
```

| month | weighted modal (Rs/qtl) | same month last year | year over year |
|---|---|---|---|
| 2025-06 | 1381.16 | 2388.72 | -42.2% |
| 2025-08 | 1303.03 | 3101.08 | -58.0% |
| 2025-10 | 1150.97 | 3828.18 | -69.9% |
| 2025-12 | 1462.95 | 2865.76 | -49.0% |

![Trends tab](docs/screenshots/trends.png)

## Data quality

The two source files overlap in time, differ in format and disagree on mandi identity, so the
pipeline never trusts a row until it has been checked. Every dropped row is kept in
`staging.rejected_rows` with a reason, and `staging.load_report` reconciles the totals
(26,504,208 raw rows in, 26,108,956 out, 395,252 rejected):

| step | rows |
|---|---|
| raw_old | 22,642,741 |
| raw_new | 3,861,467 |
| rejected: non_quintal_unit | 166,777 |
| rejected: implausible_price | 157,370 |
| rejected: missing_key | 27,245 |
| rejected: duplicate | 18,123 |
| rejected: bad_price | 17,159 |
| rejected: min_gt_max | 8,578 |
| **loaded: price_daily** | **26,108,956** |
| nulled: implausible_arrival (price row kept) | 173,237 |

What each rule does:

- **non_quintal_unit**: prices quoted per bundle, unit or number cannot be compared with Rs per
  quintal, so they are rejected rather than converted. Accepted price units are `Rs./Quintal` and
  `Rs/Quintal`.
- **missing_key**: no usable date, mandi, crop or variety.
- **bad_price / min_gt_max**: a modal price of zero or less, or a minimum above the maximum.
- **implausible_price**: modal price below 0.1x or above 10x the crop's median for the same
  calendar month (typos such as an extra zero).
- **duplicate**: the same natural key twice; the new source wins, then the lowest source row id.
- **implausible arrivals**: an arrival more than 20x the median of its mandi and crop (or, for
  pairs with fewer than 10 reports, 20x the crop's national median) is set to NULL. The price is
  kept because it is still valid; only the unreliable quantity is dropped, so arrival-weighted
  averages are not distorted by a single 24,000-tonne typo.
- **Mandi matching across the two files.** The old file sometimes reports one physical mandi under
  several codes. Those codes are first collapsed into one entity by (state, district, normalised
  name), then matched to the new file by state and `core.norm_name`, with district as a tie-breaker.
  A new-file mandi without a match is kept, never rejected, and where both files know a mandi the
  new file's district wins. `staging.mandi_match_report` on the full data:

| matched | new file only | old file only |
|---|---|---|
| 2,766 | 446 | 1,252 |

## Performance

The headline numbers come from the before/after benchmark in [`docs/performance.md`](docs/performance.md)
(raw plans in [`docs/perf/`](docs/perf/)). Each query ran 5 times in one session with `auto_explain`
capturing the nested plans; medians:

| Query | Before indexing | After indexing | What changed |
|---|---|---|---|
| F1 where_to_sell | 30.2 ms | 12.7 ms | commodity/variety became index conditions instead of per-row filters |
| F2 price_alerts | 1896.7 ms | 1891.7 ms | unchanged: the time is the window sort over the 31-day national window, which spills to disk; no index helps |
| F3 state_ranking | 689.1 ms | 308.8 ms | sequential scan of the whole 2025 partition became a bitmap index scan |

One composite index on `(commodity_id, variety_id, price_date)` ([`08_indexes.sql`](sql/08_indexes.sql))
did the work, and an index that would have changed no plan was deliberately not added. Yearly
partitioning means queries over one year touch only that partition. The benchmark was run on an
earlier build of the data, so its row counts differ slightly from the quality numbers above.

The full load takes about 25 to 30 minutes on a laptop, almost all of it in the three big
set-based SQL steps (unify, dimensions, prices).

## How to run

Requirements: Python 3.12, PostgreSQL 17 running locally, and `psql`. The project was developed on
Windows with a portable PostgreSQL install.

```bash
git clone <this repository> mandi && cd mandi
python -m venv .venv && source .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

**Database connection.** `scripts/db.py` reads the DSN from the environment variable `MANDI_DSN`.
The default (`host=localhost port=5432 dbname=mandi user=postgres password=postgres`) is for local
development only; set `MANDI_DSN` for anything else and never commit real credentials. On Windows,
`db.py` also loads PostgreSQL's `libpq.dll` from `PG_BIN` (edit that constant at the top of the file
if your install is elsewhere) and runs psycopg in pure-Python mode, because the bundled
`psycopg-binary` DLL is blocked on some Windows setups.

### Quick start with the committed sample (a few seconds)

`data/sample/` holds a real subset (Maharashtra; Onion, Tomato, Potato, Wheat). The pipeline does
**not** create the database, so create it first:

```bash
psql -U postgres -c "CREATE DATABASE mandi_sample"
python scripts/run_pipeline.py --source sample --db mandi_sample
```

Then open the dashboard against it (PowerShell: `$env:MANDI_DSN = "..."`):

```bash
export MANDI_DSN="host=localhost port=5432 dbname=mandi_sample user=postgres password=postgres"
python -m streamlit run app/streamlit_app.py
```

### Full data (about 25 to 30 minutes, about 5 GB download)

```bash
psql -U postgres -c "CREATE DATABASE mandi"
python scripts/download_data.py            # resumable; verifies size and SHA-256
python scripts/run_pipeline.py --source full --db mandi
python -m streamlit run app/streamlit_app.py
```

Re-running the pipeline against an existing database rebuilds it from scratch.

## Tests

```bash
pytest                    # about 10 seconds: builds throwaway databases from fixtures and from the sample
pytest -m "not slow"      # skips the test that builds the sample database
```

The tests create and drop their own databases (`mandi_test` and `mandi_test_sample` by default), so the
PostgreSQL role needs `CREATEDB`. One test is skipped by design (a crash path the fixture cannot exercise).
Set `MANDI_TEST_DB` to use another name, for example when running two test sessions at once. The
fixtures encode the edge cases that matter: duplicates, non-quintal units, implausible prices,
gaps in monthly history, flat price series, mandis without a location, with every analytics function checked against hand-computed values.

## Roadmap

- **Daily refresh** from the data.gov.in Agmarknet API, so the dashboard answers "today" and not
  only "the latest day in the download". This needs its own incremental-load design (upserts into
  the partitioned table and a materialized view refresh), and is not built yet.

## Data source and attribution

Data: *APMC Arrivals and Prices* (old and new source), from Agmarknet, Ministry of Agriculture and
Farmers Welfare, Government of India, published on the India Data Portal
(<https://ckandev.indiadataportal.com/dataset/agriculture-marketing>) under the Open Data Commons
Attribution License (ODC-BY). The raw files are downloaded by `scripts/download_data.py` and are not
committed; `data/sample/` is a small derived subset.

**Attribution (required by ODC-BY):** Data from Agmarknet, Government of India, via India Data Portal.
