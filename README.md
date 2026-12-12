# Mandi Price Intelligence — "Where should a farmer sell today?"

A SQL-first project on real Indian wholesale market (APMC / mandi) prices.
Given a crop and a location, it finds the best-paying mandis nearby, flags
abnormal price spikes and crashes, and tracks price trends over time.

## Data

| File | Source | Licence |
|------|--------|---------|
| `data/raw/apmc_prices_new_source.csv` (~0.8 GB) | India Data Portal — *APMC Arrivals and Prices (New Source)*, originally from Agmarknet (Ministry of Agriculture & Farmers Welfare) | Open Data Commons Attribution License (ODC-BY) |

Download page: https://ckandev.indiadataportal.com/dataset/agriculture-marketing

Columns: `id, date, state_name, state_code, district_name, district_code,
market_center_name, market_center_code, category, year_of_establishment,
latitude, longitude, commodity_name, commodity_id, variety, grade,
arrival_quantity, arrival_units, min_price, max_price, modal_price, price_unit`

Prices are in Rs./Quintal; `modal_price` is the most common traded price that day.

`data/raw/apmc_prices_old_source.csv` (~4.2 GB) is the larger historical file
(*APMC Arrivals and Prices (Old Source)*) from the same page and licence, used for multi-year trends.

**Attribution (required by ODC-BY):** Data from Agmarknet, Government of India, via India Data Portal.

## Tools

- PostgreSQL 17.12, portable (no admin): binaries in `C:\Users\you\tools\pgsql`, data in `C:\Users\you\tools\pgdata`.
  Database `mandi`, login `postgres` / `postgres`, port 5432. This is a local dev password: change it before sharing the machine or deploying.
  - Start after every reboot: `powershell scripts/db_start.ps1`; stop: `scripts/db_stop.ps1`
  - Command line: `C:\Users\you\tools\pgsql\bin\psql.exe -U postgres -d mandi`
  - GUI: `C:\Users\you\tools\pgsql\pgAdmin 4\runtime\pgAdmin4.exe`
- Python 3.12 with `psycopg`, `SQLAlchemy`, `pandas`, `duckdb`. Connect through `scripts/db.py`:
  Smart App Control blocks psycopg-binary's DLL, so the helper uses PostgreSQL's signed `libpq.dll` instead.
- DuckDB: quick exploration of the raw CSV without loading it anywhere

## Folder layout

```
data/raw/        raw downloaded CSVs (not committed to git)
sql/             schema, load, query and view scripts
scripts/         Python helpers (loading, checks)
docs/            report, ER diagram, screenshots
```
