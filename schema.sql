PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS stores (
    store_id TEXT PRIMARY KEY,
    store_name TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS store_fulfillment_channels (
    store_id TEXT NOT NULL REFERENCES stores(store_id),
    channel TEXT NOT NULL CHECK (channel IN ('pickup', 'ship_from_store')),
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    PRIMARY KEY (store_id, channel)
);

CREATE TABLE IF NOT EXISTS products (
    product_id TEXT PRIMARY KEY,
    sku TEXT NOT NULL UNIQUE,
    product_name TEXT NOT NULL,
    category TEXT NOT NULL,
    unit_price REAL NOT NULL CHECK (unit_price >= 0)
);

CREATE TABLE IF NOT EXISTS suppliers (
    supplier_id TEXT PRIMARY KEY,
    supplier_name TEXT NOT NULL,
    region TEXT NOT NULL,
    product_focus TEXT NOT NULL,
    nominal_lead_time_days INTEGER NOT NULL CHECK (nominal_lead_time_days > 0)
);

CREATE TABLE IF NOT EXISTS product_suppliers (
    product_id TEXT PRIMARY KEY REFERENCES products(product_id),
    supplier_id TEXT NOT NULL REFERENCES suppliers(supplier_id),
    supplier_sku TEXT NOT NULL UNIQUE,
    standard_unit_cost REAL NOT NULL CHECK (standard_unit_cost >= 0)
);

CREATE TABLE IF NOT EXISTS sales (
    sales_date TEXT NOT NULL,
    store_id TEXT NOT NULL REFERENCES stores(store_id),
    product_id TEXT NOT NULL REFERENCES products(product_id),
    units_sold INTEGER NOT NULL CHECK (units_sold >= 0),
    PRIMARY KEY (sales_date, store_id, product_id)
);

CREATE TABLE IF NOT EXISTS inventory_snapshots (
    snapshot_date TEXT NOT NULL,
    store_id TEXT NOT NULL REFERENCES stores(store_id),
    product_id TEXT NOT NULL REFERENCES products(product_id),
    on_hand_units INTEGER NOT NULL CHECK (on_hand_units >= 0),
    lead_time_days INTEGER NOT NULL CHECK (lead_time_days > 0),
    PRIMARY KEY (snapshot_date, store_id, product_id)
);

CREATE TABLE IF NOT EXISTS inventory_reservations (
    reservation_id TEXT PRIMARY KEY,
    store_id TEXT NOT NULL REFERENCES stores(store_id),
    product_id TEXT NOT NULL REFERENCES products(product_id),
    channel TEXT NOT NULL CHECK (channel IN ('pickup', 'ship_from_store', 'web')),
    reserved_units INTEGER NOT NULL CHECK (reserved_units > 0),
    status TEXT NOT NULL CHECK (
        status IN ('held', 'confirmed', 'released', 'fulfilled', 'cancelled')
    ),
    created_at TEXT NOT NULL,
    expires_at TEXT
);

CREATE TABLE IF NOT EXISTS purchase_orders (
    purchase_order_id TEXT PRIMARY KEY,
    supplier_id TEXT NOT NULL REFERENCES suppliers(supplier_id),
    store_id TEXT NOT NULL REFERENCES stores(store_id),
    order_date TEXT NOT NULL,
    expected_delivery_date TEXT NOT NULL,
    received_date TEXT,
    status TEXT NOT NULL CHECK (status IN ('open', 'received', 'cancelled')),
    CHECK (expected_delivery_date >= order_date),
    CHECK (received_date IS NULL OR received_date >= order_date),
    CHECK ((status = 'received' AND received_date IS NOT NULL)
        OR (status != 'received' AND received_date IS NULL))
);

CREATE TABLE IF NOT EXISTS purchase_order_lines (
    purchase_order_id TEXT NOT NULL REFERENCES purchase_orders(purchase_order_id),
    product_id TEXT NOT NULL REFERENCES products(product_id),
    ordered_units INTEGER NOT NULL CHECK (ordered_units > 0),
    unit_cost REAL NOT NULL CHECK (unit_cost >= 0),
    PRIMARY KEY (purchase_order_id, product_id)
);

CREATE TABLE IF NOT EXISTS recommendation_actions (
    action_id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    store_id TEXT NOT NULL REFERENCES stores(store_id),
    product_id TEXT NOT NULL REFERENCES products(product_id),
    action TEXT NOT NULL CHECK (action IN ('ordered', 'dismissed')),
    recommended_units INTEGER NOT NULL CHECK (recommended_units >= 0),
    note TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS data_import_runs (
    import_id INTEGER PRIMARY KEY AUTOINCREMENT,
    imported_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    file_name TEXT NOT NULL,
    rows_imported INTEGER NOT NULL DEFAULT 0 CHECK (rows_imported >= 0),
    status TEXT NOT NULL CHECK (status IN ('succeeded', 'failed')),
    validation_errors TEXT NOT NULL DEFAULT '[]'
);

CREATE INDEX IF NOT EXISTS idx_sales_product_store_date
    ON sales(product_id, store_id, sales_date);

CREATE INDEX IF NOT EXISTS idx_purchase_orders_supplier_date
    ON purchase_orders(supplier_id, order_date);

CREATE INDEX IF NOT EXISTS idx_reservations_position_status
    ON inventory_reservations(product_id, store_id, status, expires_at);
