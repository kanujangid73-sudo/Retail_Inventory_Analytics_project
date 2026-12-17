-- Supplier delivery performance. Only received orders enter the on-time rate.
-- Open orders are reported separately, not misclassified as late deliveries.
WITH order_performance AS (
    SELECT
        supplier_id,
        COUNT(*) AS all_orders,
        SUM(CASE WHEN status = 'received' THEN 1 ELSE 0 END)
            AS received_orders,
        SUM(CASE WHEN status = 'open' THEN 1 ELSE 0 END) AS open_orders,
        SUM(CASE
            WHEN status = 'received'
             AND received_date <= expected_delivery_date
            THEN 1 ELSE 0
        END) AS on_time_received_orders,
        AVG(CASE WHEN status = 'received'
            THEN julianday(received_date) - julianday(order_date)
        END) AS average_actual_lead_time_days,
        AVG(CASE WHEN status = 'received'
            THEN julianday(received_date) - julianday(expected_delivery_date)
        END) AS average_delay_days
    FROM purchase_orders
    GROUP BY supplier_id
),
supplier_spend AS (
    SELECT
        po.supplier_id,
        SUM(line.ordered_units * line.unit_cost) AS estimated_order_value
    FROM purchase_orders AS po
    JOIN purchase_order_lines AS line
        ON line.purchase_order_id = po.purchase_order_id
    WHERE po.status != 'cancelled'
    GROUP BY po.supplier_id
)
SELECT
    supplier.supplier_id,
    supplier.supplier_name,
    supplier.region,
    supplier.product_focus,
    COALESCE(performance.received_orders, 0) AS received_orders,
    COALESCE(performance.open_orders, 0) AS open_orders,
    CASE
        WHEN COALESCE(performance.received_orders, 0) = 0 THEN NULL
        ELSE ROUND(
            performance.on_time_received_orders * 100.0
            / performance.received_orders,
            1
        )
    END AS on_time_delivery_percent,
    ROUND(performance.average_actual_lead_time_days, 1)
        AS average_actual_lead_time_days,
    ROUND(performance.average_delay_days, 1) AS average_delay_days,
    ROUND(COALESCE(spend.estimated_order_value, 0), 2)
        AS estimated_order_value
FROM suppliers AS supplier
LEFT JOIN order_performance AS performance
    ON performance.supplier_id = supplier.supplier_id
LEFT JOIN supplier_spend AS spend
    ON spend.supplier_id = supplier.supplier_id
ORDER BY on_time_delivery_percent, estimated_order_value DESC;
