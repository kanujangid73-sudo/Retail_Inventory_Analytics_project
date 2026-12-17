-- Open and overdue purchase-order commitments for procurement follow-up.
SELECT
    po.purchase_order_id,
    supplier.supplier_name,
    store.store_name,
    product.sku,
    product.product_name,
    po.order_date,
    po.expected_delivery_date,
    line.ordered_units,
    ROUND(line.ordered_units * line.unit_cost, 2) AS committed_value,
    CAST(julianday('now') - julianday(po.expected_delivery_date) AS INTEGER)
        AS days_past_promise,
    CASE
        WHEN po.expected_delivery_date < date('now') THEN 'overdue'
        ELSE 'open'
    END AS delivery_status
FROM purchase_orders AS po
JOIN suppliers AS supplier ON supplier.supplier_id = po.supplier_id
JOIN stores AS store ON store.store_id = po.store_id
JOIN purchase_order_lines AS line
    ON line.purchase_order_id = po.purchase_order_id
JOIN products AS product ON product.product_id = line.product_id
WHERE po.status = 'open'
ORDER BY po.expected_delivery_date, supplier.supplier_name, product.sku;
