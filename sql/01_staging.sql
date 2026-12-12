-- Raw landing tables: column names match the CSV headers exactly, all text.
CREATE UNLOGGED TABLE staging.raw_old (
    id text, report_date text, state_name text, state_code text,
    district_name text, district_code text, market_center text, market_code text,
    latitude text, longitude text, commodity_type text, commodity_name text,
    variety text, origin text, arrival_quantity text, arrivals_unit text,
    min_price text, max_price text, modal_price text, price_unit text
);

CREATE UNLOGGED TABLE staging.raw_new (
    id text, date text, state_name text, state_code text,
    district_name text, district_code text, market_center_name text, market_center_code text,
    category text, year_of_establishment text, latitude text, longitude text,
    commodity_name text, commodity_id text, variety text, grade text,
    arrival_quantity text, arrival_units text,
    min_price text, max_price text, modal_price text, price_unit text
);

-- Every row dropped by the pipeline is recorded here with a reason.
CREATE TABLE staging.rejected_rows (
    source text CHECK (source IN ('old', 'new')),
    source_row_id bigint,
    reason text,
    detail text
);
