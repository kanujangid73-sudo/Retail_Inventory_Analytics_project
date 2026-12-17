"""Create a deterministic, explicitly synthetic retail demonstration database."""

from __future__ import annotations

import argparse
import random
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path

from inventory import connect_database


ROOT = Path(__file__).resolve().parent
DEFAULT_DATABASE = ROOT / "data" / "stockwise_omnichannel.db"
HISTORY_DAYS = 365

CATALOG = [
    ("Ground Coffee", "Grocery", 9.49, 18),
    ("Green Tea", "Grocery", 6.25, 12),
    ("Olive Oil", "Grocery", 14.99, 8),
    ("Brown Rice", "Grocery", 4.75, 22),
    ("Pasta", "Grocery", 2.49, 26),
    ("Cereal", "Grocery", 5.99, 14),
    ("Peanut Butter", "Grocery", 4.29, 11),
    ("Tomato Sauce", "Grocery", 3.49, 17),
    ("Dish Soap", "Household", 3.59, 15),
    ("Paper Towels", "Household", 7.99, 20),
    ("Laundry Detergent", "Household", 11.49, 9),
    ("Trash Bags", "Household", 8.25, 10),
    ("Shampoo", "Personal Care", 8.49, 11),
    ("Toothpaste", "Personal Care", 2.99, 16),
    ("Body Wash", "Personal Care", 6.79, 10),
    ("Hand Soap", "Personal Care", 2.49, 19),
]
PACK_SIZES = [
    ("compact", 0.72, 1.35),
    ("standard", 1.0, 1.0),
    ("value", 1.42, 0.76),
]
PRODUCTS = [
    (
        f"P{index:03d}",
        f"SKU-{10000 + index}",
        f"{name} ({pack_size})",
        category,
        round(price * price_factor, 2),
        max(1, round(daily_demand * demand_factor)),
    )
    for index, (
        (name, category, price, daily_demand),
        (pack_size, price_factor, demand_factor),
    ) in enumerate(
        (
            (catalog_item, pack)
            for catalog_item in CATALOG
            for pack in PACK_SIZES
        ),
        start=1,
    )
]

STORES = [
    ("S001", "Central"),
    ("S002", "North"),
    ("S003", "West"),
    ("S004", "Riverside"),
    ("S005", "Lakeside"),
    ("S006", "Midtown"),
    ("S007", "Harbor"),
    ("S008", "East Market"),
    ("S009", "Southgate"),
    ("S010", "Hillcrest"),
    ("S011", "Old Town"),
    ("S012", "Airport"),
]

SUPPLIERS = [
    ("V001", "Northstar Provisions", "Pacific", "Grocery", 5),
    ("V002", "Evergreen Wholesale", "Northwest", "Grocery", 7),
    ("V003", "Summit Pantry Group", "Mountain", "Grocery", 9),
    ("V004", "Harborline Distribution", "Coastal", "Grocery", 6),
    ("V005", "Brightway Home Supply", "Central", "Household", 8),
    ("V006", "Clearwater Consumer Goods", "Northeast", "Household", 10),
    ("V007", "Meridian Personal Care", "Southeast", "Personal Care", 7),
    ("V008", "Pioneer Essentials", "Southwest", "Personal Care", 12),
]
SUPPLIER_DELAY_BIAS = (-1, 0, 2, 4, 0, -2, 1, 3)
SHIP_FROM_STORE_INDEXES = {1, 2, 4, 5, 7, 8, 10, 11}


def create_seed_database(database_path: str | Path) -> int:
    path = Path(database_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    schema = (ROOT / "schema.sql").read_text(encoding="utf-8")
    with connect_database(path) as connection:
        connection.executescript(schema)
        existing_sales = connection.execute("SELECT COUNT(*) FROM sales").fetchone()[0]
        if existing_sales:
            raise FileExistsError(
                f"{path} already contains sales. Move or remove that database "
                "before creating a fresh demo."
            )

        connection.executemany(
            "INSERT INTO stores (store_id, store_name) VALUES (?, ?)", STORES
        )
        fulfillment_rows = [
            (store_id, "pickup", 1) for store_id, _ in STORES
        ] + [
            (store_id, "ship_from_store", 1)
            for index, (store_id, _) in enumerate(STORES)
            if index in SHIP_FROM_STORE_INDEXES
        ]
        connection.executemany(
            """
            INSERT INTO store_fulfillment_channels (store_id, channel, active)
            VALUES (?, ?, ?)
            """,
            fulfillment_rows,
        )
        connection.executemany(
            """
            INSERT INTO suppliers
                (supplier_id, supplier_name, region, product_focus,
                 nominal_lead_time_days)
            VALUES (?, ?, ?, ?, ?)
            """,
            SUPPLIERS,
        )
        connection.executemany(
            """
            INSERT INTO products
                (product_id, sku, product_name, category, unit_price)
            VALUES (?, ?, ?, ?, ?)
            """,
            [product[:5] for product in PRODUCTS],
        )
        supplier_rows = []
        supplier_by_product: dict[str, tuple[str, str, str, str, int]] = {}
        category_supplier_indexes = {
            "Grocery": (0, 1, 2, 3),
            "Household": (4, 5),
            "Personal Care": (6, 7),
        }
        category_counts: dict[str, int] = {}
        for product_index, product in enumerate(PRODUCTS):
            category = product[3]
            suppliers_for_category = category_supplier_indexes[category]
            category_offset = category_counts.get(category, 0)
            supplier = SUPPLIERS[
                suppliers_for_category[category_offset % len(suppliers_for_category)]
            ]
            category_counts[category] = category_offset + 1
            supplier_by_product[product[0]] = supplier
            supplier_rows.append(
                (
                    product[0],
                    supplier[0],
                    f"SUP-{10000 + product_index}",
                    round(product[4] * 0.58, 2),
                )
            )
        connection.executemany(
            """
            INSERT INTO product_suppliers
                (product_id, supplier_id, supplier_sku, standard_unit_cost)
            VALUES (?, ?, ?, ?)
            """,
            supplier_rows,
        )

        rng = random.Random(2026)
        today = date.today()
        sales_rows: list[tuple[str, str, str, int]] = []
        inventory_rows: list[tuple[str, str, str, int, int]] = []
        purchase_order_rows: list[
            tuple[str, str, str, str, str, str | None, str]
        ] = []
        purchase_order_line_rows: list[tuple[str, str, int, float]] = []
        reservation_rows: list[
            tuple[str, str, str, str, int, str, str, str | None]
        ] = []
        now = datetime.now().replace(microsecond=0)
        store_factors = (1.0, 0.78, 0.62, 0.92, 0.55, 0.84, 0.70, 0.95, 0.60, 0.76, 0.88, 0.66)
        for product_index, product in enumerate(PRODUCTS):
            product_id = product[0]
            base_daily_demand = product[5]
            supplier = supplier_by_product[product_id]
            lead_time = supplier[4]
            for store_index, (store_id, _) in enumerate(STORES):
                store_factor = store_factors[store_index]
                daily_values: list[int] = []
                for day_offset in range(HISTORY_DAYS - 1, -1, -1):
                    sales_date = today - timedelta(days=day_offset)
                    weekday_factor = 1.18 if sales_date.weekday() in (4, 5) else 1.0
                    trend_factor = 1 + (
                        (HISTORY_DAYS - day_offset) / HISTORY_DAYS
                    ) * 0.08
                    noise = rng.uniform(0.82, 1.18)
                    units = max(
                        0,
                        round(
                            base_daily_demand
                            * store_factor
                            * weekday_factor
                            * trend_factor
                            * noise
                        ),
                    )
                    daily_values.append(units)
                    sales_rows.append(
                        (sales_date.isoformat(), store_id, product_id, units)
                    )

                average_demand = sum(daily_values[-28:]) / 28
                scenario = (product_index + 2 * store_index) % 5
                if scenario == 0:
                    on_hand = max(0, round(average_demand * lead_time * 0.55))
                elif scenario == 1:
                    on_hand = round(average_demand * 55)
                else:
                    on_hand = round(average_demand * (lead_time + 13))
                inventory_rows.append(
                    (today.isoformat(), store_id, product_id, on_hand, lead_time)
                )
                if on_hand > 0 and (product_index + store_index) % 4 != 0:
                    reserved_units = min(
                        on_hand,
                        max(1, round(on_hand * (0.08 + 0.04 * ((product_index + store_index) % 3)))),
                    )
                    reservation_status = (
                        "held" if (product_index + store_index) % 3 == 0 else "confirmed"
                    )
                    expires_at = (
                        (now + timedelta(minutes=45)).isoformat()
                        if reservation_status == "held"
                        else None
                    )
                    reservation_rows.append(
                        (
                            f"RES-{product_id}-{store_id}",
                            store_id,
                            product_id,
                            ("pickup", "ship_from_store", "web")[
                                (product_index + store_index) % 3
                            ],
                            reserved_units,
                            reservation_status,
                            now.isoformat(),
                            expires_at,
                        )
                    )
                if on_hand > 0 and (product_index + store_index) % 17 == 0:
                    reservation_rows.append(
                        (
                            f"RES-EXPIRED-{product_id}-{store_id}",
                            store_id,
                            product_id,
                            "web",
                            1,
                            "held",
                            (now - timedelta(hours=2)).isoformat(),
                            (now - timedelta(hours=1)).isoformat(),
                        )
                    )
                for cycle, day_offset in enumerate(
                    range(HISTORY_DAYS - 30, 0, -30), start=1
                ):
                    order_date = today - timedelta(days=day_offset)
                    expected_date = order_date + timedelta(days=lead_time)
                    delay = max(
                        -2,
                        rng.choice((-2, -1, 0, 0, 1, 2))
                        + SUPPLIER_DELAY_BIAS[product_index % len(SUPPLIERS)],
                    )
                    projected_receipt = expected_date + timedelta(days=delay)
                    is_received = projected_receipt <= today
                    purchase_order_id = (
                        f"PO-{product_id}-{store_id}-{cycle:02d}"
                    )
                    ordered_units = max(1, round(average_demand * 30 * 1.12))
                    unit_cost = round(
                        supplier_rows[product_index][3]
                        * rng.uniform(0.96, 1.04),
                        2,
                    )
                    purchase_order_rows.append(
                        (
                            purchase_order_id,
                            supplier[0],
                            store_id,
                            order_date.isoformat(),
                            expected_date.isoformat(),
                            projected_receipt.isoformat()
                            if is_received
                            else None,
                            "received" if is_received else "open",
                        )
                    )
                    purchase_order_line_rows.append(
                        (purchase_order_id, product_id, ordered_units, unit_cost)
                    )

        connection.executemany(
            """
            INSERT INTO sales (sales_date, store_id, product_id, units_sold)
            VALUES (?, ?, ?, ?)
            """,
            sales_rows,
        )
        connection.executemany(
            """
            INSERT INTO inventory_snapshots
                (snapshot_date, store_id, product_id, on_hand_units, lead_time_days)
            VALUES (?, ?, ?, ?, ?)
            """,
            inventory_rows,
        )
        connection.executemany(
            """
            INSERT INTO inventory_reservations
                (reservation_id, store_id, product_id, channel, reserved_units,
                 status, created_at, expires_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            reservation_rows,
        )
        connection.executemany(
            """
            INSERT INTO purchase_orders
                (purchase_order_id, supplier_id, store_id, order_date,
                 expected_delivery_date, received_date, status)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            purchase_order_rows,
        )
        connection.executemany(
            """
            INSERT INTO purchase_order_lines
                (purchase_order_id, product_id, ordered_units, unit_cost)
            VALUES (?, ?, ?, ?)
            """,
            purchase_order_line_rows,
        )

        expected_sales_rows = len(PRODUCTS) * len(STORES) * HISTORY_DAYS
        actual_sales_rows = connection.execute(
            "SELECT COUNT(*) FROM sales"
        ).fetchone()[0]
        if actual_sales_rows != expected_sales_rows:
            raise RuntimeError(
                f"Expected {expected_sales_rows} sales rows, got {actual_sales_rows}."
            )
    return expected_sales_rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--database",
        type=Path,
        default=DEFAULT_DATABASE,
        help=f"Database path (default: {DEFAULT_DATABASE})",
    )
    args = parser.parse_args()
    row_count = create_seed_database(args.database)
    print(
        f"Created {args.database} with {row_count:,} synthetic sales rows "
        f"across {len(PRODUCTS)} products and {len(STORES)} stores, with "
        "synthetic channel reservations and purchase orders."
    )


if __name__ == "__main__":
    main()
