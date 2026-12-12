-- Manual override tables, shipped empty. Add rows here for known leftovers that
-- automatic name matching cannot resolve; they are read by 05_unify and 06_dimensions.

-- Maps a raw commodity spelling (either file) to the canonical commodity name.
-- Matching is case/whitespace-insensitive. Example: ('Bhindi', 'Ladies Finger').
CREATE TABLE core.commodity_name_map (
    raw_name       text PRIMARY KEY,
    commodity_name text NOT NULL
);

-- Forces a new-file mandi (state_code + new_code) to be the same mandi as an
-- old-file code, bypassing name matching. Example: (27, '1001', '10001').
CREATE TABLE core.mandi_map (
    state_code int  NOT NULL,
    new_code   text NOT NULL,
    old_code   text NOT NULL,
    PRIMARY KEY (state_code, new_code)
);
