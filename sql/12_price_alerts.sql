-- F2 price alerts: flag mandi/commodity/variety series whose as_of modal price
-- deviates >= 2 sample standard deviations from the trailing 30-day history.
--   analytics.price_alerts(as_of, state_id, commodity_id)

DROP FUNCTION IF EXISTS analytics.price_alerts(date, int, int);   -- return type changed

CREATE FUNCTION analytics.price_alerts(p_as_of date DEFAULT NULL, p_state_id int DEFAULT NULL, p_commodity_id int DEFAULT NULL)
RETURNS TABLE(mandi_id int, mandi_name text, state_name text, commodity_name text, variety_name text,
              modal_price numeric, mean_30d numeric, sd_30d numeric, z_score numeric, direction text, n_obs int,
              pct_vs_mean numeric)
LANGUAGE sql STABLE AS $$
    with params as (
        -- resolve the as_of default once
        select coalesce(p_as_of, analytics.data_max_date()) as as_of
    ),
    scoped as (
        -- only [as_of - 30, as_of] is read, so the window below scans 31 days of data, not the whole table;
        -- the bounds are scalar subqueries (not a cross join) so the planner can push them below price_ref's window
        select r.*
        from analytics.price_ref r
        where r.price_date between (select as_of from params) - 30 and (select as_of from params)
          and (p_commodity_id is null or r.commodity_id = p_commodity_id)
    ),
    stats as (
        -- the RANGE frame excludes the current row, so for the as_of row it covers exactly [as_of - 30, as_of - 1]
        select s.*,
               avg(s.modal_price)         over w as mean_30d,
               stddev_samp(s.modal_price) over w as sd_30d,
               count(*)                   over w as n_obs
        from scoped s
        window w as (partition by s.mandi_id, s.commodity_id, s.variety_id
                     order by s.price_date
                     range between interval '30 days' preceding and interval '1 day' preceding)
    ),
    scored as (
        -- as_of rows only, with enough history and non-zero spread (no division by zero)
        select st.*, (st.modal_price - st.mean_30d) / st.sd_30d as z
        from stats st
        cross join params
        where st.price_date = params.as_of and st.n_obs >= 10 and st.sd_30d > 0
    )
    select m.mandi_id, m.mandi_name, s.state_name, c.commodity_name, v.variety_name,
           sc.modal_price, sc.mean_30d, sc.sd_30d,
           round(sc.z, 2) as z_score,
           case when sc.z > 0 then 'spike' else 'crash' end as direction,
           sc.n_obs::int,
           round((sc.modal_price - sc.mean_30d) / nullif(sc.mean_30d, 0) * 100, 1) as pct_vs_mean
    from scored sc
    join core.mandi m     on m.mandi_id = sc.mandi_id
    join core.district d  on d.district_id = m.district_id
    join core.state s     on s.state_id = d.state_id
    join core.commodity c on c.commodity_id = sc.commodity_id
    join core.variety v   on v.variety_id = sc.variety_id
    where abs(sc.z) >= 2
      and (p_state_id is null or s.state_id = p_state_id)
    order by abs(sc.z) desc, m.mandi_name, c.commodity_name, v.variety_name
$$;
