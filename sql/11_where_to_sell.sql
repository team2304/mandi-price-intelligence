-- F1 "Where to sell": ranks nearby mandis by how much more a farmer would net for a
-- crop/variety than at the home mandi (or, failing that, the home district's median).
--   analytics.where_to_sell_core : all logic, plain LANGUAGE sql so EXPLAIN/auto_explain can see inside.
--   analytics.where_to_sell      : thin plpgsql guard (NULL ids -> empty, home without location -> error).

drop function if exists analytics.where_to_sell(int, int, int, numeric, numeric, date);   -- return type changed: CREATE OR REPLACE cannot alter it
drop function if exists analytics.where_to_sell_core(int, int, int, numeric, numeric, date);

create function analytics.where_to_sell_core(
    p_commodity_id int, p_variety_id int, p_home_mandi_id int,
    p_radius_km numeric default 100, p_cost_per_qtl_km numeric default 0, p_as_of date default null)
returns table(rank int, mandi_id int, mandi_name text, district_name text, distance_km numeric,
              modal_price numeric, report_date date, vs_30d_avg_pct numeric, price_gain numeric,
              transport_cost numeric, net_gain numeric, baseline_price numeric, baseline_source text,
              latitude numeric, longitude numeric)
language sql stable as $$
with params as (  -- resolve as_of once
    select coalesce(p_as_of, analytics.data_max_date()) as as_of
), home as (  -- the home mandi and its coordinates
    select m.mandi_id, m.district_id, m.latitude::float8 as lat, m.longitude::float8 as lon
    from core.mandi m where m.mandi_id = p_home_mandi_id
), recent as (  -- every report of this crop in the last 30 days (as_of-29 .. as_of)
    -- date bounds are scalar subqueries, not a join to params: a join condition would be applied
    -- above price_ref's window function and force a full scan of price_daily
    select p.mandi_id, p.price_date, p.modal_price
    from analytics.price_ref p
    where p.commodity_id = p_commodity_id and p.variety_id = p_variety_id
      and p.price_date between (select as_of from params) - 29 and (select as_of from params)
), latest as (  -- latest price per mandi within the last 7 days (as_of-6 .. as_of)
    select distinct on (r.mandi_id) r.mandi_id, r.price_date, r.modal_price
    from recent r
    where r.price_date >= (select as_of from params) - 6
    order by r.mandi_id, r.price_date desc
), avg30 as (  -- 30-day mean modal price per mandi
    select r.mandi_id, avg(r.modal_price) as avg_modal from recent r group by r.mandi_id
), baseline as (  -- home mandi's own latest price, else median of the home district's latest prices
    select case when hl.modal_price is not null then hl.modal_price else dm.med end as price,
           case when hl.modal_price is not null then 'home_mandi'
                when dm.med is not null then 'district_median' end as source
    from home h
    left join latest hl on hl.mandi_id = h.mandi_id
    left join lateral (
        select percentile_cont(0.5) within group (order by l.modal_price) as med
        from latest l join core.mandi dmm on dmm.mandi_id = l.mandi_id
        where dmm.district_id = h.district_id
    ) dm on true
), candidates as (  -- mandis in range with a recent price; bounding box first, then exact haversine
    select m.mandi_id, m.mandi_name, d.district_name, l.modal_price, l.price_date,
           m.latitude, m.longitude,
           core.haversine_km(h.lat, h.lon, m.latitude::float8, m.longitude::float8) as dist
    from home h
    join core.mandi m
      -- Bounding box prefilter (1 degree lat ~ 111.2 km; lon shrinks by cos(lat)): cheap range
      -- predicate on latitude/longitude so an index on (latitude, longitude) can be used later.
      on m.latitude  between h.lat - p_radius_km::float8 / 111.2 and h.lat + p_radius_km::float8 / 111.2
     and m.longitude between h.lon - p_radius_km::float8 / (111.2 * cos(radians(h.lat)))
                         and h.lon + p_radius_km::float8 / (111.2 * cos(radians(h.lat)))
    join latest l on l.mandi_id = m.mandi_id
    join core.district d on d.district_id = m.district_id
    where core.haversine_km(h.lat, h.lon, m.latitude::float8, m.longitude::float8) <= p_radius_km::float8
), scored as (  -- gain, transport cost and trend versus each candidate's own 30-day mean
    select c.mandi_id, c.mandi_name, c.district_name, c.latitude, c.longitude,
           round(c.dist::numeric, 1) as distance_km,
           c.modal_price, c.price_date as report_date,
           round((c.modal_price - a.avg_modal) / nullif(a.avg_modal, 0) * 100, 1) as vs_30d_avg_pct,
           c.modal_price - b.price as price_gain,
           round(p_cost_per_qtl_km * c.dist::numeric, 2) as transport_cost,
           b.price as baseline_price, b.source as baseline_source
    from candidates c
    join avg30 a on a.mandi_id = c.mandi_id
    cross join baseline b
)
select (row_number() over (order by (s.price_gain - s.transport_cost) desc nulls last,
                                    case when s.price_gain is null then s.modal_price end desc nulls last,
                                    s.distance_km, s.mandi_name))::int as rank,
       s.mandi_id, s.mandi_name, s.district_name, s.distance_km, s.modal_price, s.report_date,
       s.vs_30d_avg_pct, s.price_gain, s.transport_cost,
       s.price_gain - s.transport_cost as net_gain,
       s.baseline_price, s.baseline_source, s.latitude, s.longitude
from scored s
order by rank
$$;

create function analytics.where_to_sell(
    p_commodity_id int, p_variety_id int, p_home_mandi_id int,
    p_radius_km numeric default 100, p_cost_per_qtl_km numeric default 0, p_as_of date default null)
returns table(rank int, mandi_id int, mandi_name text, district_name text, distance_km numeric,
              modal_price numeric, report_date date, vs_30d_avg_pct numeric, price_gain numeric,
              transport_cost numeric, net_gain numeric, baseline_price numeric, baseline_source text,
              latitude numeric, longitude numeric)
language plpgsql stable as $$
declare
    v_name text; v_lat numeric; v_lon numeric;
begin
    -- unknown crop or variety (NULL ids): nothing to report, not an error
    if p_commodity_id is null or p_variety_id is null then
        return;
    end if;
    select m.mandi_name, m.latitude, m.longitude into v_name, v_lat, v_lon
    from core.mandi m where m.mandi_id = p_home_mandi_id;
    if found and (v_lat is null or v_lon is null) then
        raise exception 'home mandi % has no location', v_name;
    end if;
    return query select * from analytics.where_to_sell_core(
        p_commodity_id, p_variety_id, p_home_mandi_id, p_radius_km, p_cost_per_qtl_km, p_as_of);
end
$$;
