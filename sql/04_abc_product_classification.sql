-- Pareto/ABC segmentation by trailing 90-day gross sales revenue.
-- A products that contribute through the first 80% of cumulative revenue,
-- B through 95%, C the remaining tail. Thresholds are business assumptions.
WITH product_revenue AS (
    SELECT
        p.product_id,
        p.sku,
        p.product_name,
        p.category,
        SUM(s.units_sold * p.unit_price) AS revenue_90_days
    FROM products AS p
    LEFT JOIN sales AS s
        ON s.product_id = p.product_id
       AND s.sales_date >= date('now', '-89 days')
    GROUP BY p.product_id, p.sku, p.product_name, p.category
),
ranked_products AS (
    SELECT
        product_id,
        sku,
        product_name,
        category,
        revenue_90_days,
        SUM(revenue_90_days) OVER (
            ORDER BY revenue_90_days DESC, sku
            ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
        ) AS cumulative_revenue,
        SUM(revenue_90_days) OVER () AS total_revenue
    FROM product_revenue
)
SELECT
    sku,
    product_name,
    category,
    ROUND(revenue_90_days, 2) AS revenue_90_days,
    ROUND(
        100.0 * cumulative_revenue / NULLIF(total_revenue, 0),
        1
    ) AS cumulative_revenue_percent,
    CASE
        WHEN cumulative_revenue / NULLIF(total_revenue, 0) <= 0.80 THEN 'A'
        WHEN cumulative_revenue / NULLIF(total_revenue, 0) <= 0.95 THEN 'B'
        ELSE 'C'
    END AS abc_class
FROM ranked_products
ORDER BY revenue_90_days DESC, sku;
