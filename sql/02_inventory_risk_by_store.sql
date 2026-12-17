-- Current inventory position and recent demand at product/store grain.
WITH latest_inventory AS (
    SELECT
        snapshot_date,
        store_id,
        product_id,
        on_hand_units,
        lead_time_days,
        ROW_NUMBER() OVER (
            PARTITION BY store_id, product_id
            ORDER BY snapshot_date DESC
        ) AS snapshot_rank
    FROM inventory_snapshots
),
recent_demand AS (
    SELECT
        store_id,
        product_id,
        SUM(CASE
            WHEN sales_date >= date('now', '-6 days')
            THEN units_sold ELSE 0
        END) AS units_last_7_days,
        SUM(CASE
            WHEN sales_date >= date('now', '-27 days')
            THEN units_sold ELSE 0
        END) AS units_last_28_days
    FROM sales
    WHERE sales_date >= date('now', '-27 days')
    GROUP BY store_id, product_id
),
position AS (
    SELECT
        st.store_id,
        st.store_name,
        p.product_id,
        p.sku,
        p.product_name,
        p.category,
        COALESCE(i.on_hand_units, 0) AS on_hand_units,
        COALESCE(i.lead_time_days, 7) AS lead_time_days,
        COALESCE(d.units_last_7_days, 0) AS units_last_7_days,
        COALESCE(d.units_last_28_days, 0) AS units_last_28_days,
        0.6 * COALESCE(d.units_last_7_days, 0) / 7.0
            + 0.4 * COALESCE(d.units_last_28_days, 0) / 28.0
            AS average_daily_demand
    FROM products AS p
    CROSS JOIN stores AS st
    LEFT JOIN latest_inventory AS i
        ON i.product_id = p.product_id
       AND i.store_id = st.store_id
       AND i.snapshot_rank = 1
    LEFT JOIN recent_demand AS d
        ON d.product_id = p.product_id
       AND d.store_id = st.store_id
)
SELECT
    store_id,
    store_name,
    sku,
    product_name,
    category,
    on_hand_units,
    lead_time_days,
    units_last_28_days,
    ROUND(average_daily_demand, 2) AS average_daily_demand,
    CASE
        WHEN average_daily_demand = 0 THEN NULL
        ELSE ROUND(on_hand_units / average_daily_demand, 1)
    END AS days_of_cover,
    CASE
        WHEN average_daily_demand = 0 THEN 'no recent demand'
        WHEN on_hand_units / average_daily_demand <= lead_time_days
            THEN 'at risk'
        WHEN on_hand_units / average_daily_demand <= lead_time_days + 7
            THEN 'reorder soon'
        ELSE 'covered'
    END AS stock_status
FROM position
ORDER BY
    CASE stock_status
        WHEN 'at risk' THEN 1
        WHEN 'reorder soon' THEN 2
        WHEN 'covered' THEN 3
        ELSE 4
    END,
    days_of_cover;
