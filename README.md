# Mandi Price Intelligence: where should a farmer sell today?

![Dashboard walkthrough](docs/screenshots/dashboard.gif)

A SQL-first project on real Indian wholesale market (APMC / mandi) prices. About 26.1 million
daily price reports from 2021-01-01 to 2026-05-31 are loaded into PostgreSQL 17 by a pure-SQL ELT
pipeline. Three analytics functions answer the questions a farmer or trader actually asks:

1. **Where to sell:** which mandis near me pay more than my own mandi for this crop today?
2. **Price alerts:** which prices have just spiked or crashed against their own recent history?
3. **Trends:** how do prices move year over year, through the seasons, and across states?

All business logic lives in `.sql` files under [`sql/`](sql/). Python only runs the SQL files and
passes parameters through. On top sits **Mandi Khata** (मंडी भाव), a small web dashboard (see
[The dashboard](#the-dashboard-mandi-khata) below).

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
| Materialized views with indexes, populated once at the end of the load | [`13_trends.sql`](sql/13_trends.sql), [`99_finalize.sql`](sql/99_finalize.sql) |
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
    F1 --> API["FastAPI JSON API<br/>app/server.py"]
    F2 --> API
    F3 --> API
    API --> UI["Mandi Khata<br/>static page (app/static)"]
```

`run_pipeline.py` executes the numbered files in order. Each file runs in its own transaction, and
every run rebuilds from scratch (`00_schemas.sql` drops and recreates the schemas), so re-running
gives identical counts and no leftover objects.

## The dashboard: Mandi Khata

**Architecture:** SQL functions (`analytics.*`) → FastAPI JSON API ([`app/server.py`](app/server.py),
one route per function, parameters passed straight through) → a static page
([`app/static/`](app/static/), plain ES modules, no build step). Every number on screen, including
gains, percentage changes and the "try a wider radius" suggestion, is a column computed in SQL; the
JavaScript only fetches, formats and draws.

Three tabs: **Where to sell** (map, best-price card and ranked markets), **Price alerts** (one card per
unusual price on the latest day) and **Trends** (year-over-year line, best months to sell, state
ranking).

Two themes with the same layout, switched by the toggle at the top right. The first visit follows the
operating system's light/dark setting; an explicit choice is remembered in the browser.

- **Light, "ledger":** a cream account-book page with ruled lines, maroon and gold ink.
- **Dark, "soil":** dark earth with turmeric highlights and a leaf-green best-price card.

| Light (ledger) | Dark (soil) |
|---|---|
| ![Where to sell, light theme](docs/screenshots/where_to_sell_light.png) | ![Where to sell, dark theme](docs/screenshots/where_to_sell_dark.png) |

**Radius-aware variety list.** The variety menu only lists varieties reported within the chosen
radius in the last 7 days, with how many markets report each (`analytics.varieties_near`). For Onion
at Pimpalgaon Baswant(Saykheda) Apmc that is only Unhali (5 markets) within 25 km; 4 varieties within
100 km (Unhali 23 markets, Other 2, Chinchwad 1, Red 1); and 11 within 300 km. The chosen variety is
kept when the radius or market changes, if it is still reported there; if nothing is reported at all,
the page offers the smallest radius that has data (`analytics.smallest_radius_with_data`).

**Libraries and map data**, served from [`app/static/vendor/`](app/static/vendor/) (versions, sources and
checksums in [`VERSIONS.md`](app/static/vendor/VERSIONS.md)):

- [MapLibre GL JS](https://maplibre.org/) 5.24.1, BSD-3-Clause.
- [Apache ECharts](https://echarts.apache.org/) 6.1.0, Apache-2.0 (its `LICENSE` and `NOTICE` are
  kept next to it).
- Basemap tiles from [OpenFreeMap](https://openfreemap.org/) (no API key), shown with the credit the
  map displays: "OpenFreeMap © OpenMapTiles Data from OpenStreetMap". Map data © OpenStreetMap
  contributors, under the ODbL. If the tiles cannot load, the map falls back to a plain background
  in the theme's colour and keeps the markers and the OpenStreetMap credit.
- Fonts Fraunces, Anek Latin and Tiro Devanagari Hindi from Google Fonts (SIL Open Font Licence); the
  page stays readable with system fonts if they cannot load.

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

The full dataset has 32 states, 642 districts, 4,399 mandis, 429 commodities and 1,868 varieties.
Prices are stored in Rs per quintal and arrivals in tonnes. `price_daily` has a primary key on
`(price_date, mandi_id, commodity_id, variety_id, grade)` and a `CHECK` that
`min <= modal <= max` and `modal > 0`.

## Questions, queries, results

The examples below were run on the full data (`as_of` = 2026-05-31, the latest loaded day). The
numeric ids in the calls (crop 270, variety 1074, mandi 2830 and so on) are surrogate keys of this
particular build; look them up by name with `analytics.commodity_id('Onion')`,
`analytics.variety_id('Onion', 'Unhali')` or `core.mandi`, and expect different numbers after a
rebuild from different data.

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

Example: Onion, variety Unhali, home mandi Pimpalgaon Baswant(Saykheda) Apmc (Nashik), radius 100 km.
The home mandi has its own report (1100 Rs/qtl on 2026-05-30), so that is the baseline.

```sql
select * from analytics.where_to_sell(270, analytics.variety_id('Onion', 'Unhali'), 2830, 100);
```

23 mandis are in range; the top five (`price_gain` = modal price minus the baseline; with no transport
cost, `net_gain` equals `price_gain`):

| rank | mandi | district | km | modal (Rs/qtl) | reported | vs own 30-day avg | price_gain = net_gain |
|---|---|---|---|---|---|---|---|
| 1 | Dindori(Vani) Apmc | Nashik | 37.3 | 1470 | 2026-05-29 | +5.2% | 370 |
| 2 | Pimpalgaon Apmc | Nashik | 21.0 | 1400 | 2026-05-30 | +14.9% | 300 |
| 3 | Dindori Apmc | Nashik | 28.1 | 1400 | 2026-05-27 | +16.9% | 300 |
| 4 | Lasalgaon Apmc | Nashik | 26.9 | 1350 | 2026-05-29 | +14.0% | 250 |
| 5 | Lasalgaon(Vinchur) Apmc | Nashik | 24.3 | 1300 | 2026-05-30 | +14.0% | 200 |

Now charge 2 Rs per quintal per km for transport (fifth argument). The ranking is by `net_gain`, so
distance now costs money and the order changes:

```sql
select * from analytics.where_to_sell(270, analytics.variety_id('Onion', 'Unhali'), 2830, 100, 2);
```

| rank | mandi | km | modal (Rs/qtl) | price_gain | transport_cost | net_gain |
|---|---|---|---|---|---|---|
| 1 | Dindori(Vani) Apmc | 37.3 | 1470 | 370 | 74.61 | 295.39 |
| 2 | Pimpalgaon Apmc | 21.0 | 1400 | 300 | 41.98 | 258.02 |
| 3 | Dindori Apmc | 28.1 | 1400 | 300 | 56.11 | 243.89 |
| 4 | Lasalgaon Apmc | 26.9 | 1350 | 250 | 53.83 | 196.17 |
| 5 | Lasalgaon(Vinchur) Apmc | 24.3 | 1300 | 200 | 48.68 | 151.32 |

Further down the list distance matters more: Junnar(Otur) Apmc (83.5 km, +200) falls from rank 8 to
rank 10 (net_gain 32.96), and Devala Apmc (58.1 km, +100) turns negative (-16.19). If the home mandi
has no recent report, the baseline falls back to the median of the home district's latest prices
(`baseline_source` says which was used).

![Where to sell tab](docs/screenshots/where_to_sell_light.png)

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
select * from analytics.price_alerts();  -- 1,270 alerts on 2026-05-31; top 5 by |z|, names as stored
```

| mandi | state | crop | variety | modal | 30-day mean | z | direction |
|---|---|---|---|---|---|---|---|
| Dharmapuri(Uzhavar Sandhai ) | Tamil Nadu | Elephant Yam(Suran)/Amorphophallus | Elephant Yam (Suran) | 6550 | 3457 | 142.49 | spike |
| Sidhi Apmc | Madhya Pradesh | Wheat | Mill Quality | 2300 | 2627 | -101.47 | crash |
| Beohari Apmc | Madhya Pradesh | Wheat | Mill Quality | 2300 | 2594 | -53.54 | crash |
| Karimangalam(Uzhavar Sandhai) | Tamil Nadu | Beetroot | Beetroot | 2750 | 4733 | -28.89 | crash |
| Palari Apmc | Madhya Pradesh | Wheat | Local | 2310 | 2402 | -27.37 | crash |

Caveat: Tamil Nadu "Uzhavar Sandhai" markets are farmer-to-consumer retail markets, so their prices run
higher than wholesale APMC yards, and comparisons that mix them with APMC mandis can look inflated.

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
select * from analytics.state_ranking(270, 1065, date '2025-01-01', date '2025-12-31');  -- 1065 = Onion, variety 'Other'
```

Onion, variety `Other` (the most-reported Onion variety), 2025: highest-priced states (20 states ranked
in total; ties would be broken by state name, so `rank` never repeats)

| rank | state | weighted modal (Rs/qtl) | quartile |
|---|---|---|---|
| 1 | Nagaland | 5108.53 | 1 |
| 2 | Manipur | 3742.98 | 1 |
| 3 | Tripura | 3197.91 | 1 |
| 4 | Assam | 2778.11 | 1 |
| 5 | Kerala | 2463.37 | 1 |

The three lowest are Uttar Pradesh (1225.71), Madhya Pradesh (1225.86) and Maharashtra (1284.86).

```sql
select * from analytics.trend_yoy(270, 1065);  -- national monthly price of Onion/Other vs the same month a year earlier
```

| month | weighted modal (Rs/qtl) | same month last year | year over year |
|---|---|---|---|
| 2025-06 | 1381.16 | 2388.72 | -42.2% |
| 2025-08 | 1303.03 | 3101.08 | -58.0% |
| 2025-10 | 1150.97 | 3828.18 | -69.9% |
| 2025-12 | 1462.95 | 2865.76 | -49.0% |

![Trends tab](docs/screenshots/trends.png)

## Data quality

The two source files are consecutive in time (the old one ends on 2025-10-26, the new one starts on
2025-10-27), differ in format and disagree on mandi identity, so the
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
| nulled: implausible_arrival (price row kept) | 173,119 |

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
  `norm_name` drops the word `f&v`, so an old "Kota (F&V)" can be claimed by both "Kota Apmc" and
  "Kota(F&V) Apmc" in the new file; when that happens the F&V flag breaks the tie and only the new
  mandi with the same flag matches. A new-file mandi without a match is kept, never rejected, and
  where both files know a mandi the new file's district wins. `staging.mandi_match_report` on the full data (190 of the 381 new-file-only mandis have no
  coordinates in the new file and so cannot be a home mandi or a candidate in the dashboard):

| matched | new file only | old file only |
|---|---|---|
| 2,831 | 381 | 1,187 |

## Performance

The headline numbers come from the before/after benchmark in [`docs/performance.md`](docs/performance.md)
(raw plans in [`docs/perf/`](docs/perf/)). Each query ran 5 times in one session with `auto_explain`
capturing the nested plans; medians (the "before" plans were captured on an earlier build of the data,
the "after" timings on the current one):

| Query | Before indexing | After indexing | What changed |
|---|---|---|---|
| F1 where_to_sell | 30.2 ms | 12.1 ms | commodity/variety became index conditions instead of non-leading index conditions checked row by row |
| F2 price_alerts | 1896.7 ms | 1850.0 ms | unchanged: the time is the window sort over the 31-day national window, which spills to disk; no index helps |
| F3 state_ranking | 689.1 ms | 298.5 ms | sequential scan of the whole 2025 partition became a bitmap index scan |

One composite index on `(commodity_id, variety_id, price_date)` ([`08_indexes.sql`](sql/08_indexes.sql))
did the work, and an index that would have changed no plan was deliberately not added. Yearly
partitioning means queries over one year touch only that partition.

The full load took 20 minutes 48 seconds on the author's laptop (rebuild of the current code),
almost all of it in three set-based SQL steps: unify 360 s, dimensions 178 s and prices 545 s
(with the indexes built afterwards in 12 s and the final ANALYZE plus materialized views in 100 s).

## How to run

Requirements: Python 3.12, PostgreSQL 17 running locally, and `psql`. The project was developed on
Windows with a portable PostgreSQL install (`scripts/db_start.ps1` and `db_stop.ps1` start and stop
one; set `MANDI_PG_HOME` to the folder that contains `bin\`).

```bash
git clone <this repository> mandi && cd mandi
python -m venv .venv && source .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

**Database connection.** `scripts/db.py` reads the DSN from the environment variable `MANDI_DSN`.
The default (`host=localhost port=5432 dbname=mandi user=postgres password=postgres`) is for local
development only; set `MANDI_DSN` for anything else and never commit real credentials. Optional and
Windows only: if `MANDI_PG_BIN` points to your PostgreSQL `bin` directory (the one with `libpq.dll`),
`db.py` loads that signed `libpq.dll` and runs psycopg in pure-Python mode, which works around
`psycopg-binary`'s DLL being blocked on some Windows setups (Smart App Control). If the variable is
unset, or on Linux and macOS, nothing is changed and psycopg uses its own implementation.

**`psql` authentication.** The `psql` commands below prompt for the password. To run them
non-interactively, set `PGPASSWORD` (for example `export PGPASSWORD=postgres`) or create a `.pgpass`
file. The `postgres`/`postgres` pair is for a local development server only; use your own
credentials anywhere else.

### Quick start with the committed sample (a few seconds)

`data/sample/` holds a real subset (Maharashtra; Onion, Tomato, Potato, Wheat). The pipeline does
**not** create the database, so create it first:

```bash
psql -U postgres -c "CREATE DATABASE mandi_sample"
python scripts/run_pipeline.py --source sample --db mandi_sample
```

Then start the dashboard against it (PowerShell: `$env:MANDI_DSN = "..."`) and open
<http://localhost:8000>:

```bash
export MANDI_DSN="host=localhost port=5432 dbname=mandi_sample user=postgres password=postgres"
python app/server.py
```

### Full data (about 20 to 30 minutes, about 5 GB download)

```bash
psql -U postgres -c "CREATE DATABASE mandi"
python scripts/download_data.py            # resumable; verifies size and SHA-256
python scripts/run_pipeline.py --source full --db mandi
python app/server.py                       # then open http://localhost:8000
```

The server binds to `localhost:8000` only. There is no Node or npm step: the page and its libraries
are static files served by the same process.

Re-running the pipeline against an existing database rebuilds it from scratch.

## Tests

```bash
pytest                    # about 20 seconds: builds throwaway databases from fixtures and from the sample
pytest -m "not slow"      # skips the test that builds the sample database
```

The tests create and drop their own databases, so the PostgreSQL role needs `CREATEDB`:
`mandi_test` (fixtures) and `mandi_test_sample` (built from `data/sample`) by default. Set
`MANDI_TEST_DB` to use another base name, for example `mandi_test_a`, which gives `mandi_test_a` and
`mandi_test_a_sample`; this matters when running two test sessions at once.

With the server running, two scripts drive headless Chrome over the DevTools Protocol
([`scripts/cdp.py`](scripts/cdp.py); set `CHROME` if Chrome is not in its default Windows location):

```bash
python scripts/smoke_ui.py                 # every tab in both themes, fast radius changes, tiles and fonts blocked, theme persistence
python scripts/capture_screenshots.py      # regenerates docs/screenshots/ (run against the full data)
```

The fixtures encode the edge cases that matter: duplicates, non-quintal units, implausible prices,
gaps in monthly history, flat price series and mandis without a location. The analytics functions
are checked against hand-computed values.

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

## Team

- **Harshith Sakhamuri** ([@harshithsakhamuri](https://github.com/harshithsakhamuri))
- **Basha sk** ([@Basha495](https://github.com/Basha495))

## Licence

Code: MIT, see [LICENSE](LICENSE). The data keeps its own ODC-BY licence (see above).
