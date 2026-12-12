-- Core model: the clean dimension tables and the partitioned fact table.
-- Dimensions are filled by 06_dimensions.sql, price_daily by 07_prices.sql.

CREATE TABLE core.state (
    state_id   serial PRIMARY KEY,
    state_name text NOT NULL,
    lgd_code   int UNIQUE
);

CREATE TABLE core.district (
    district_id   serial PRIMARY KEY,
    state_id      int NOT NULL REFERENCES core.state,
    district_name text NOT NULL,
    lgd_code      int,
    UNIQUE (state_id, lgd_code)
);

-- One row per real mandi; both sources' codes are kept (old_code / new_code).
CREATE TABLE core.mandi (
    mandi_id         serial PRIMARY KEY,
    district_id      int NOT NULL REFERENCES core.district,
    mandi_name       text NOT NULL,
    latitude         numeric(9,6) CHECK (latitude  IS NULL OR latitude  BETWEEN 6 AND 38),
    longitude        numeric(9,6) CHECK (longitude IS NULL OR longitude BETWEEN 68 AND 98),
    category         text,
    year_established int,
    old_code         text,
    new_code         text
);

CREATE TABLE core.commodity (
    commodity_id    serial PRIMARY KEY,
    commodity_name  text NOT NULL UNIQUE,
    commodity_group text
);

CREATE TABLE core.variety (
    variety_id   serial PRIMARY KEY,
    commodity_id int NOT NULL REFERENCES core.commodity,
    variety_name text NOT NULL,
    UNIQUE (commodity_id, variety_name)
);

-- Prices in Rs/quintal, arrivals in tonnes. Old-file rows have grade 'NA'.
-- Partitioned by year so date-range queries only touch the partitions they need.
CREATE TABLE core.price_daily (
    price_date     date    NOT NULL,
    mandi_id       int     NOT NULL REFERENCES core.mandi,
    commodity_id   int     NOT NULL REFERENCES core.commodity,
    variety_id     int     NOT NULL REFERENCES core.variety,
    grade          text    NOT NULL,
    arrival_tonnes numeric,
    min_price      numeric NOT NULL,
    max_price      numeric NOT NULL,
    modal_price    numeric NOT NULL,
    PRIMARY KEY (price_date, mandi_id, commodity_id, variety_id, grade),
    CHECK (modal_price > 0 AND min_price <= modal_price AND modal_price <= max_price)
) PARTITION BY RANGE (price_date);

CREATE TABLE core.price_daily_2021 PARTITION OF core.price_daily FOR VALUES FROM ('2021-01-01') TO ('2022-01-01');
CREATE TABLE core.price_daily_2022 PARTITION OF core.price_daily FOR VALUES FROM ('2022-01-01') TO ('2023-01-01');
CREATE TABLE core.price_daily_2023 PARTITION OF core.price_daily FOR VALUES FROM ('2023-01-01') TO ('2024-01-01');
CREATE TABLE core.price_daily_2024 PARTITION OF core.price_daily FOR VALUES FROM ('2024-01-01') TO ('2025-01-01');
CREATE TABLE core.price_daily_2025 PARTITION OF core.price_daily FOR VALUES FROM ('2025-01-01') TO ('2026-01-01');
CREATE TABLE core.price_daily_2026 PARTITION OF core.price_daily FOR VALUES FROM ('2026-01-01') TO ('2027-01-01');
CREATE TABLE core.price_daily_default PARTITION OF core.price_daily DEFAULT;
