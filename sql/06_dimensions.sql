-- Fill the dimension tables from staging.unified: states, districts, mandis
-- (matching the two sources), commodities and varieties. Prices are NOT loaded here.
--
-- Old-file grouping: the old file sometimes reports one physical mandi under 2+ mandi
-- codes inside the same state_code, district_code and non-empty core.norm_name. Those
-- codes are collapsed into one "old group" (= one old mandi entity). The group's
-- representative is the code with the most rows in staging.unified (tie: lowest code
-- compared as text); its name and coordinates stand for the group, and core.mandi.old_code
-- is that code. staging.mandi_lookup still maps EVERY old code of a group to the group's
-- mandi_id. Old mandis with an empty normalised name are never grouped (one per code).
--
-- Mandi matching: a new-file mandi matches an old group with the same state_code
-- and the same non-empty core.norm_name. With several old candidate groups, the same
-- district_code is also required; if it is still not exactly one, the mandi stays
-- unmatched. A group claimed by more than one new mandi matches none of them, unless exactly one
-- claimant has the same F&V flag as the old group (see "Final pairs" below).
-- core.mandi_map rows override the automatic match (an old code in the map stands for
-- its whole group). The new file's district and coordinates win; the old file fills in
-- missing coordinates.

-- Commodity display name = the most common original casing (or the mapped name).
CREATE TEMP TABLE commodity_display ON COMMIT DROP AS
WITH raw_names AS (
    -- Every commodity spelling in both raw files, remapped when a manual map exists.
    SELECT COALESCE(m.commodity_name, btrim(regexp_replace(r.n, '\s+', ' ', 'g'))) AS disp
    FROM (SELECT commodity_name AS n FROM staging.raw_old UNION ALL SELECT commodity_name FROM staging.raw_new) r
    LEFT JOIN core.commodity_name_map m ON core.name_key(m.raw_name) = core.name_key(r.n)
    WHERE core.name_key(r.n) IS NOT NULL
), counted AS (
    -- Count each spelling per key.
    SELECT core.name_key(disp) AS key, disp, count(*) AS n FROM raw_names GROUP BY 1, 2
)
SELECT DISTINCT ON (key) key, disp FROM counted ORDER BY key, n DESC, disp;

-- Commodity group = most common old-file commodity_type, aggregated in a single pass.
INSERT INTO core.commodity (commodity_name, commodity_group)
SELECT d.disp, g.grp
FROM commodity_display d
JOIN (SELECT commodity_name AS key, mode() WITHIN GROUP (ORDER BY commodity_group) AS grp
      FROM staging.unified GROUP BY commodity_name) g ON g.key = d.key
ORDER BY d.disp;

-- Variety display name = most common original casing within the commodity.
INSERT INTO core.variety (commodity_id, variety_name)
WITH raw_var AS (
    -- Original spellings of each variety, with the commodity key they belong to.
    SELECT COALESCE(core.name_key(m.commodity_name), core.name_key(r.c)) AS ckey,
           btrim(regexp_replace(r.v, '\s+', ' ', 'g')) AS disp
    FROM (SELECT commodity_name AS c, variety AS v FROM staging.raw_old
          UNION ALL SELECT commodity_name, variety FROM staging.raw_new) r
    LEFT JOIN core.commodity_name_map m ON core.name_key(m.raw_name) = core.name_key(r.c)
    WHERE core.name_key(r.v) IS NOT NULL
), counted AS (
    -- Count each spelling per (commodity, key).
    SELECT ckey, core.name_key(disp) AS vkey, disp, count(*) AS n FROM raw_var GROUP BY 1, 2, 3
), best AS (
    -- Keep the most common spelling.
    SELECT DISTINCT ON (ckey, vkey) ckey, vkey, disp FROM counted ORDER BY ckey, vkey, n DESC, disp
)
SELECT c.commodity_id, b.disp
FROM best b
JOIN core.commodity c ON core.name_key(c.commodity_name) = b.ckey
WHERE (b.ckey, b.vkey) IN (SELECT DISTINCT commodity_name, variety FROM staging.unified)
ORDER BY c.commodity_id, b.disp;

-- One row per (state, mandi code) per source with its most frequent attributes.
CREATE TEMP TABLE src_mandi ON COMMIT DROP AS
WITH combos AS (
    -- Count each distinct attribute combination of a mandi.
    SELECT source, state_code, mandi_code, mandi_name, state_name, district_code, district_name,
           latitude, longitude, category, year_established, count(*) AS n
    FROM staging.unified
    GROUP BY source, state_code, mandi_code, mandi_name, state_name, district_code, district_name,
             latitude, longitude, category, year_established
)
SELECT source, state_code, mandi_code,
       (array_agg(mandi_name ORDER BY n DESC, mandi_name))[1] AS mandi_name,
       (array_agg(district_code ORDER BY n DESC, district_code))[1] AS district_code,
       (array_agg(district_name ORDER BY n DESC, district_name) FILTER (WHERE district_name IS NOT NULL))[1] AS district_name,
       -- most frequent non-null coordinate pair
       (array_agg(latitude ORDER BY n DESC, latitude) FILTER (WHERE latitude IS NOT NULL))[1] AS latitude,
       (array_agg(longitude ORDER BY n DESC, latitude, longitude) FILTER (WHERE latitude IS NOT NULL))[1] AS longitude,
       (array_agg(category ORDER BY n DESC, category) FILTER (WHERE category IS NOT NULL))[1] AS category,
       (array_agg(year_established ORDER BY n DESC, year_established) FILTER (WHERE year_established IS NOT NULL))[1] AS year_established,
       core.norm_name((array_agg(mandi_name ORDER BY n DESC, mandi_name))[1]) AS nname
FROM combos
GROUP BY source, state_code, mandi_code;

-- Old code -> old group (identified by its representative code), see the header.
CREATE TEMP TABLE old_member ON COMMIT DROP AS
WITH code_rows AS (
    -- Rows each old mandi code has in staging.unified.
    SELECT state_code, mandi_code, count(*) AS n_rows
    FROM staging.unified WHERE source = 'old' GROUP BY 1, 2
), keyed AS (
    -- Group key: state, district, normalised name; an empty name keeps the code on its own.
    SELECT o.state_code, o.mandi_code, c.n_rows,
           CASE WHEN o.nname <> '' THEN o.district_code::text || '|' || o.nname
                ELSE 'code|' || o.mandi_code END AS grp
    FROM src_mandi o JOIN code_rows c USING (state_code, mandi_code)
    WHERE o.source = 'old'
)
SELECT state_code, mandi_code,
       -- representative = most rows, then lowest code (text order) as a deterministic tie-break
       first_value(mandi_code) OVER (PARTITION BY state_code, grp ORDER BY n_rows DESC, mandi_code) AS rep_code
FROM keyed;

-- Source mandis the matching works on: every new mandi, but only the representative of each old group.
CREATE TEMP TABLE match_mandi ON COMMIT DROP AS
SELECT s.* FROM src_mandi s
WHERE s.source = 'new'
   OR EXISTS (SELECT 1 FROM old_member g WHERE g.state_code = s.state_code
                                           AND g.mandi_code = s.mandi_code AND g.rep_code = s.mandi_code);

-- Candidate new->old-group pairs (old_code = group representative): manual overrides, else same state and same normalised name.
CREATE TEMP TABLE pair_candidates ON COMMIT DROP AS
WITH overrides AS (
    -- Manual mapping rows that point at a mandi actually present in both files; an old code means its group.
    SELECT n.state_code, n.mandi_code AS new_code, g.rep_code AS old_code
    FROM core.mandi_map mm
    JOIN src_mandi n ON n.source = 'new' AND n.state_code = mm.state_code AND n.mandi_code = mm.new_code
    JOIN old_member g ON g.state_code = mm.state_code AND g.mandi_code = mm.old_code
), by_name AS (
    -- Automatic candidates (empty normalised names never match); skip overridden mandis.
    SELECT n.state_code, n.mandi_code AS new_code, o.mandi_code AS old_code,   -- o is a group representative
           (n.district_code = o.district_code) AS same_district,
           count(*) OVER (PARTITION BY n.state_code, n.mandi_code) AS n_cand
    FROM match_mandi n
    JOIN match_mandi o ON o.source = 'old' AND o.state_code = n.state_code
                    AND o.nname <> '' AND o.nname = n.nname
    WHERE n.source = 'new'
      AND NOT EXISTS (SELECT 1 FROM overrides x WHERE x.state_code = n.state_code AND x.new_code = n.mandi_code)
      AND NOT EXISTS (SELECT 1 FROM overrides x WHERE x.state_code = o.state_code AND x.old_code = o.mandi_code)
), auto AS (
    -- One candidate is enough; several need the same district, and must then be unique.
    SELECT state_code, new_code, old_code, count(*) OVER (PARTITION BY state_code, new_code) AS k
    FROM by_name WHERE n_cand = 1 OR same_district
)
SELECT state_code, new_code, old_code FROM overrides
UNION ALL
SELECT state_code, new_code, old_code FROM auto WHERE k = 1;

-- Final pairs. An old group claimed by exactly one new mandi matches it. When several new mandis claim
-- the same old group (typically "X Apmc" and "X(F&V) Apmc" against an old "X (F&V)", because norm_name drops
-- f&v), the F&V flag breaks the tie: a mandi "is F&V" when its raw name contains the word f&v
-- (case-insensitive). If exactly one claimant has the same flag as the old group's representative it
-- matches; otherwise no claimant matches.
CREATE TEMP TABLE pairs ON COMMIT DROP AS
WITH claims AS (
    -- Each candidate pair with its claim count and whether the F&V flags agree.
    SELECT p.state_code, p.new_code, p.old_code,
           count(*) OVER (PARTITION BY p.state_code, p.old_code) AS old_claims,
           ((n.mandi_name ~* '\mf&v\M') = (o.mandi_name ~* '\mf&v\M')) AS same_fv
    FROM pair_candidates p
    JOIN src_mandi n ON n.source = 'new' AND n.state_code = p.state_code AND n.mandi_code = p.new_code
    JOIN src_mandi o ON o.source = 'old' AND o.state_code = p.state_code AND o.mandi_code = p.old_code
), ranked AS (
    -- How many claimants of the same old group agree on the F&V flag.
    SELECT c.*, count(*) FILTER (WHERE same_fv) OVER (PARTITION BY state_code, old_code) AS n_same_fv
    FROM claims c
)
SELECT state_code, new_code, old_code FROM ranked
WHERE old_claims = 1 OR (same_fv AND n_same_fv = 1);

-- Every mandi entity: matched pair, new only, or old only.
CREATE TEMP TABLE mandi_entity ON COMMIT DROP AS
SELECT row_number() OVER (ORDER BY state_code, nname, old_code, new_code) AS mandi_id, e.*
FROM (
    -- matched: the new file's name, district, category; coordinates new-first then old
    SELECT n.state_code, n.nname, n.mandi_name, n.district_code, n.district_name,
           COALESCE(n.latitude, o.latitude) AS latitude,
           CASE WHEN n.latitude IS NOT NULL THEN n.longitude ELSE o.longitude END AS longitude,
           n.category, n.year_established, o.mandi_code AS old_code, n.mandi_code AS new_code
    FROM pairs p
    JOIN src_mandi n ON n.source = 'new' AND n.state_code = p.state_code AND n.mandi_code = p.new_code
    JOIN src_mandi o ON o.source = 'old' AND o.state_code = p.state_code AND o.mandi_code = p.old_code   -- representative
    UNION ALL
    -- new only
    SELECT n.state_code, n.nname, n.mandi_name, n.district_code, n.district_name,
           n.latitude, n.longitude, n.category, n.year_established, NULL, n.mandi_code
    FROM src_mandi n
    WHERE n.source = 'new'
      AND NOT EXISTS (SELECT 1 FROM pairs p WHERE p.state_code = n.state_code AND p.new_code = n.mandi_code)
    UNION ALL
    -- old only (one row per old group, from its representative)
    SELECT o.state_code, o.nname, o.mandi_name, o.district_code, o.district_name,
           o.latitude, o.longitude, NULL, NULL, o.mandi_code, NULL
    FROM match_mandi o
    WHERE o.source = 'old'
      AND NOT EXISTS (SELECT 1 FROM pairs p WHERE p.state_code = o.state_code AND p.old_code = o.mandi_code)
) e;

-- States: most common spelling of each code.
INSERT INTO core.state (state_name, lgd_code)
SELECT DISTINCT ON (state_code) state_name, state_code
FROM (SELECT state_code, state_name, count(*) AS n FROM staging.unified GROUP BY 1, 2) s
ORDER BY state_code, n DESC, state_name;

-- Districts: those used by the final mandis, named after the mandis' own district name.
INSERT INTO core.district (state_id, district_name, lgd_code)
SELECT DISTINCT ON (e.state_code, e.district_code) s.state_id, e.district_name, e.district_code
FROM (SELECT state_code, district_code, district_name, count(*) AS n
      FROM mandi_entity GROUP BY 1, 2, 3) e
JOIN core.state s ON s.lgd_code = e.state_code
ORDER BY e.state_code, e.district_code, e.n DESC, e.district_name;

INSERT INTO core.mandi (mandi_id, district_id, mandi_name, latitude, longitude, category,
                        year_established, old_code, new_code)
SELECT e.mandi_id, d.district_id, e.mandi_name, e.latitude, e.longitude, e.category,
       e.year_established, e.old_code, e.new_code
FROM mandi_entity e
JOIN core.state s ON s.lgd_code = e.state_code
JOIN core.district d ON d.state_id = s.state_id AND d.lgd_code = e.district_code
ORDER BY e.mandi_id;

-- Explicit ids were inserted, so move the sequence past them.
SELECT setval(pg_get_serial_sequence('core.mandi', 'mandi_id'), (SELECT max(mandi_id) FROM core.mandi));

-- Lookup used by the price load: which mandi a (source, state, mandi code) belongs to.
CREATE TABLE staging.mandi_lookup AS
SELECT 'old'::text AS source, g.state_code, g.mandi_code, e.mandi_id
FROM old_member g JOIN mandi_entity e ON e.state_code = g.state_code AND e.old_code = g.rep_code   -- every code of the group
UNION ALL
SELECT 'new', state_code, new_code, mandi_id FROM mandi_entity WHERE new_code IS NOT NULL;
ALTER TABLE staging.mandi_lookup ADD PRIMARY KEY (source, state_code, mandi_code);

-- Match report: how many mandis are in both files, only new, only old.
CREATE VIEW staging.mandi_match_report AS
SELECT (count(*) FILTER (WHERE old_code IS NOT NULL AND new_code IS NOT NULL))::int AS matched,
       (count(*) FILTER (WHERE old_code IS NULL))::int AS new_only,
       (count(*) FILTER (WHERE new_code IS NULL))::int AS old_only
FROM core.mandi;
