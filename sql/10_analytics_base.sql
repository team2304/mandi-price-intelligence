-- Analytics base: shared building blocks for the F1/F2/F3 features.
--   analytics.data_max_date()      latest price_date loaded (default "as_of")
--   analytics.price_ref            one row per (date, mandi, commodity, variety), grade rule applied
--   analytics.commodity_id/variety_id   case-insensitive name lookups (NULL when not found)
--   analytics.default_variety()    top variety by arrivals over the 90 days ending at as_of

CREATE FUNCTION analytics.data_max_date() RETURNS date
LANGUAGE sql STABLE AS $$
    select max(price_date) from core.price_daily
$$;

-- Grade rule: prefer grade FAQ or NA (case-insensitive), else the largest
-- arrival_tonnes, then grade name ascending.
-- Predicate pushdown: price_date, mandi_id, commodity_id and variety_id are all
-- PARTITION BY columns of the window, so PostgreSQL pushes filters on them down
-- into the subquery (and on to partition pruning / index scans on price_daily).
CREATE VIEW analytics.price_ref AS
select price_date, mandi_id, commodity_id, variety_id, grade,
       modal_price, min_price, max_price, arrival_tonnes
from (
    select p.*,
           row_number() over (
               partition by price_date, mandi_id, commodity_id, variety_id
               order by (upper(grade) in ('FAQ', 'NA')) desc,
                        arrival_tonnes desc nulls last,
                        grade
           ) as rn
    from core.price_daily p
) ranked
where rn = 1;

CREATE FUNCTION analytics.commodity_id(p_name text) RETURNS int
LANGUAGE sql STABLE AS $$
    select commodity_id from core.commodity where lower(commodity_name) = lower(p_name) limit 1
$$;

CREATE FUNCTION analytics.variety_id(p_commodity text, p_variety text) RETURNS int
LANGUAGE sql STABLE AS $$
    select v.variety_id
    from core.variety v
    join core.commodity c using (commodity_id)
    where lower(c.commodity_name) = lower(p_commodity)
      and lower(v.variety_name) = lower(p_variety)
    limit 1
$$;

-- Window is [as_of - 89, as_of] inclusive; ties broken by variety_name ascending.
CREATE FUNCTION analytics.default_variety(p_commodity_id int, p_home_mandi_id int, p_as_of date DEFAULT NULL)
RETURNS int
LANGUAGE sql STABLE AS $$
    with params as (
        -- resolve the as_of default once
        select coalesce(p_as_of, analytics.data_max_date()) as as_of
    ),
    win as (
        -- arrivals per variety in the 90-day window, with a flag for the home mandi
        select p.variety_id, v.variety_name, p.arrival_tonnes, (p.mandi_id = p_home_mandi_id) as is_home
        from core.price_daily p
        join core.variety v using (variety_id)
        cross join params
        where p.commodity_id = p_commodity_id
          and p.price_date between params.as_of - 89 and params.as_of
    ),
    home as (
        -- ranked varieties at the home mandi
        select variety_id, variety_name, sum(arrival_tonnes) as tot
        from win where is_home group by variety_id, variety_name
    ),
    nat as (
        -- ranked varieties nationally (fallback)
        select variety_id, variety_name, sum(arrival_tonnes) as tot
        from win group by variety_id, variety_name
    )
    select coalesce(
        (select variety_id from home order by tot desc nulls last, variety_name limit 1),
        (select variety_id from nat  order by tot desc nulls last, variety_name limit 1)
    )
$$;
