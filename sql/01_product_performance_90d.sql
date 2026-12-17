-- Product performance: compare the latest 90 days with the prior 90 days.
-- Grain: one row per product. Revenue is gross sales at listed unit price.
WITH product_periods AS (
    SELECT
        product_id,
        SUM(CASE
            WHEN sales_date >= date('now', '-89 days')
            THEN units_sold ELSE 0
        END) AS units_last_90_days,
        SUM(CASE
            WHEN sales_date >= date('now', '-89 days')
            THEN units_sold * (SELECT unit_price FROM products p
                               WHERE p.product_id = sales.product_id)
            ELSE 0
        END) AS revenue_last_90_days,
        SUM(CASE
            WHEN sales_date >= date('now', '-179 days')
             AND sales_date < date('now', '-89 days')
            THEN units_sold ELSE 0
        END) AS units_prior_90_days
    FROM sales
    WHERE sales_date >= date('now', '-179 days')
    GROUP BY product_id
)
SELECT
    p.sku,
    p.product_name,
    p.category,
    COALESCE(periods.units_last_90_days, 0) AS units_last_90_days,
    ROUND(COALESCE(periods.revenue_last_90_days, 0), 2)
        AS revenue_last_90_days,
    COALESCE(periods.units_prior_90_days, 0) AS units_prior_90_days,
    CASE
        WHEN COALESCE(periods.units_prior_90_days, 0) = 0 THEN NULL
        ELSE ROUND(
            (periods.units_last_90_days - periods.units_prior_90_days)
            * 100.0 / periods.units_prior_90_days,
            1
        )
    END AS unit_growth_percent
FROM products AS p
LEFT JOIN product_periods AS periods ON periods.product_id = p.product_id
ORDER BY revenue_last_90_days DESC;
