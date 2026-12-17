"""Validated CSV ingestion for the retail sales fact table."""

from __future__ import annotations

import csv
import io
from datetime import date
from typing import Any


SALES_COLUMNS = ["sales_date", "store_id", "product_id", "units_sold"]
MAX_IMPORT_ROWS = 100_000


def validate_sales_csv(
    connection: Any, csv_text: str
) -> tuple[list[tuple[str, str, str, int]], list[dict[str, Any]]]:
    """Validate all records before any writes; return accepted rows and errors."""
    errors: list[dict[str, Any]] = []
    rows: list[tuple[str, str, str, int]] = []
    seen: set[tuple[str, str, str]] = set()

    try:
        reader = csv.DictReader(io.StringIO(csv_text, newline=""))
        if reader.fieldnames is None:
            return [], [{"row": 1, "message": "CSV header row is required."}]
        reader.fieldnames[0] = reader.fieldnames[0].lstrip("\ufeff")
        if reader.fieldnames != SALES_COLUMNS:
            return [], [
                {
                    "row": 1,
                    "message": "Expected columns in this order: "
                    + ", ".join(SALES_COLUMNS),
                }
            ]

        valid_stores = {
            row["store_id"]
            for row in connection.execute("SELECT store_id FROM stores")
        }
        valid_products = {
            row["product_id"]
            for row in connection.execute("SELECT product_id FROM products")
        }
        for line_number, record in enumerate(reader, start=2):
            if line_number - 1 > MAX_IMPORT_ROWS:
                errors.append(
                    {
                        "row": line_number,
                        "message": f"Import exceeds the {MAX_IMPORT_ROWS:,}-row limit.",
                    }
                )
                break
            if None in record or any(value is None for value in record.values()):
                errors.append({"row": line_number, "message": "Malformed CSV row."})
                continue

            sales_date = record["sales_date"].strip()
            store_id = record["store_id"].strip()
            product_id = record["product_id"].strip()
            units_text = record["units_sold"].strip()
            try:
                parsed_date = date.fromisoformat(sales_date)
                if parsed_date.isoformat() != sales_date:
                    raise ValueError
                if parsed_date > date.today():
                    raise ValueError
            except ValueError:
                errors.append(
                    {
                        "row": line_number,
                        "message": "sales_date must be a valid YYYY-MM-DD date "
                        "that is not in the future.",
                    }
                )
                continue

            if store_id not in valid_stores:
                errors.append(
                    {"row": line_number, "message": f"Unknown store_id: {store_id}."}
                )
                continue
            if product_id not in valid_products:
                errors.append(
                    {
                        "row": line_number,
                        "message": f"Unknown product_id: {product_id}.",
                    }
                )
                continue

            try:
                units_sold = int(units_text)
                if units_sold < 0 or str(units_sold) != units_text:
                    raise ValueError
            except ValueError:
                errors.append(
                    {
                        "row": line_number,
                        "message": "units_sold must be a non-negative integer.",
                    }
                )
                continue

            key = (sales_date, store_id, product_id)
            if key in seen:
                errors.append(
                    {
                        "row": line_number,
                        "message": "Duplicate date/store/product row in this file.",
                    }
                )
                continue
            seen.add(key)
            rows.append((sales_date, store_id, product_id, units_sold))
    except csv.Error as error:
        errors.append({"row": 1, "message": f"Could not parse CSV: {error}."})

    return rows, errors
