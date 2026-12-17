"""Local web server for the retail inventory analytics demo."""

from __future__ import annotations

import argparse
import csv
import io
import json
import logging
import os
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from inventory import InventoryService
from seed_data import DEFAULT_DATABASE


ROOT = Path(__file__).resolve().parent
STATIC_FILES = {
    "/": ("data/static/index.html", "text/html; charset=utf-8"),
    "/app.js": ("data/static/app.js", "text/javascript; charset=utf-8"),
    "/styles.css": ("data/static/styles.css", "text/css; charset=utf-8"),
}
LOGGER = logging.getLogger("retail_inventory")


def make_handler(database_path: Path) -> type[BaseHTTPRequestHandler]:
    service = InventoryService(database_path)

    class RequestHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path in STATIC_FILES:
                self._send_static(*STATIC_FILES[parsed.path])
                return

            try:
                if parsed.path == "/api/health":
                    self._send_json({"status": "ok"})
                elif parsed.path == "/api/summary":
                    self._send_json(service.get_summary())
                elif parsed.path == "/api/recommendations":
                    self._send_json(service.get_recommendations())
                elif parsed.path == "/api/availability":
                    query = parse_qs(parsed.query)
                    product_id = query.get("product_id", [""])[0]
                    channel = query.get("channel", ["pickup"])[0]
                    try:
                        requested_units = int(query.get("units", ["1"])[0])
                        if not product_id:
                            raise ValueError("product_id is required.")
                        availability = service.get_store_availability(
                            product_id=product_id,
                            channel=channel,
                            requested_units=requested_units,
                        )
                        if availability is None:
                            self._send_json({"error": "Product not found."}, 404)
                        else:
                            self._send_json(availability)
                    except ValueError as error:
                        self._send_json({"error": str(error)}, 400)
                elif parsed.path == "/api/analytics/trends":
                    query = parse_qs(parsed.query)
                    try:
                        days = int(query.get("days", ["30"])[0])
                    except ValueError:
                        self._send_json({"error": "days must be an integer."}, 400)
                        return
                    try:
                        self._send_json(service.get_trends(days))
                    except ValueError as error:
                        self._send_json({"error": str(error)}, 400)
                elif parsed.path == "/api/analytics/categories":
                    query = parse_qs(parsed.query)
                    try:
                        days = int(query.get("days", ["30"])[0])
                        self._send_json(service.get_category_breakdown(days))
                    except ValueError as error:
                        self._send_json({"error": str(error)}, 400)
                elif parsed.path == "/api/analytics/backtest":
                    self._send_json(service.get_forecast_backtest())
                elif parsed.path == "/api/suppliers/scorecards":
                    self._send_json(service.get_supplier_scorecards())
                elif parsed.path == "/api/data/quality":
                    self._send_json(service.get_data_quality())
                elif parsed.path == "/api/actions":
                    query = parse_qs(parsed.query)
                    try:
                        limit = int(query.get("limit", ["20"])[0])
                        self._send_json(service.get_recent_actions(limit))
                    except ValueError as error:
                        self._send_json({"error": str(error)}, 400)
                elif parsed.path == "/api/template/sales.csv":
                    self._send_csv([], "sales_template.csv", ["sales_date", "store_id", "product_id", "units_sold"])
                elif parsed.path == "/api/export/trends.csv":
                    query = parse_qs(parsed.query)
                    try:
                        days = int(query.get("days", ["30"])[0])
                        self._send_csv(
                            service.export_trends_csv_rows(days),
                            "daily_sales_trend.csv",
                        )
                    except ValueError as error:
                        self._send_json({"error": str(error)}, 400)
                elif parsed.path == "/api/export/backtest.csv":
                    self._send_csv(
                        service.export_backtest_csv_rows(),
                        "forecast_backtest.csv",
                    )
                elif parsed.path == "/api/export/sales.csv":
                    self._send_csv(service.export_sales_csv_rows(), "sales.csv")
                elif parsed.path == "/api/export/recommendations.csv":
                    self._send_csv(
                        service.export_recommendations_csv_rows(),
                        "recommendations.csv",
                    )
                elif parsed.path.startswith("/api/products/"):
                    parts = parsed.path.strip("/").split("/")
                    query = parse_qs(parsed.query)
                    store_id = query.get("store_id", [""])[0]
                    if len(parts) != 3 or not store_id:
                        self._send_json(
                            {"error": "Provide a product ID and store_id."}, 400
                        )
                        return
                    detail = service.get_product_detail(parts[2], store_id)
                    if detail is None:
                        self._send_json({"error": "Product/store not found."}, 404)
                    else:
                        self._send_json(detail)
                else:
                    self._send_json({"error": "Not found."}, 404)
            except sqlite3.Error:
                LOGGER.exception("Database request failed")
                self._send_json({"error": "Database request failed."}, 500)

        def do_POST(self) -> None:
            parts = urlparse(self.path).path.strip("/").split("/")
            if parts == ["api", "scenarios", "replenishment"]:
                self._run_replenishment_scenario()
                return
            if parts == ["api", "data", "import"]:
                self._import_sales()
                return
            if len(parts) != 4 or parts[0:2] != ["api", "products"] or parts[3] != "actions":
                self._send_json({"error": "Not found."}, 404)
                return
            try:
                content_length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self._send_json({"error": "Invalid Content-Length."}, 400)
                return
            if content_length <= 0 or content_length > 10_000:
                self._send_json({"error": "Request body must be 1-10000 bytes."}, 400)
                return
            try:
                payload = json.loads(self.rfile.read(content_length))
                if not isinstance(payload, dict):
                    raise ValueError("Request body must be a JSON object.")
                product_id = parts[2]
                store_id = payload.get("store_id")
                action = payload.get("action")
                note = payload.get("note", "")
                recommended_units = payload.get("recommended_units")
                if not isinstance(store_id, str) or not store_id:
                    raise ValueError("store_id is required.")
                if not isinstance(note, str):
                    raise ValueError("note must be text.")
                if not isinstance(recommended_units, int) or isinstance(
                    recommended_units, bool
                ):
                    raise ValueError("recommended_units must be an integer.")
                action_id = service.record_action(
                    product_id=product_id,
                    store_id=store_id,
                    action=action,
                    recommended_units=recommended_units,
                    note=note,
                )
                self._send_json({"action_id": action_id}, 201)
            except (json.JSONDecodeError, UnicodeDecodeError, ValueError) as error:
                self._send_json({"error": str(error)}, 400)
            except sqlite3.IntegrityError:
                self._send_json({"error": "Unknown product or store."}, 404)
            except sqlite3.Error:
                LOGGER.exception("Could not save recommendation action")
                self._send_json({"error": "Could not save recommendation action."}, 500)

        def _run_replenishment_scenario(self) -> None:
            try:
                content_length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self._send_json({"error": "Invalid Content-Length."}, 400)
                return
            if content_length <= 0 or content_length > 10_000:
                self._send_json({"error": "Request body must be 1-10000 bytes."}, 400)
                return
            try:
                payload = json.loads(self.rfile.read(content_length))
                if not isinstance(payload, dict):
                    raise ValueError("Request body must be a JSON object.")
                product_id = payload.get("product_id")
                store_id = payload.get("store_id")
                if not isinstance(product_id, str) or not product_id:
                    raise ValueError("product_id is required.")
                if not isinstance(store_id, str) or not store_id:
                    raise ValueError("store_id is required.")
                scenario = service.get_replenishment_scenario(
                    product_id=product_id,
                    store_id=store_id,
                    lead_time_days=payload.get("lead_time_days"),
                    coverage_days=payload.get("coverage_days"),
                )
                if scenario is None:
                    self._send_json({"error": "Product/store not found."}, 404)
                else:
                    self._send_json(scenario)
            except (json.JSONDecodeError, UnicodeDecodeError, ValueError) as error:
                self._send_json({"error": str(error)}, 400)
            except sqlite3.Error:
                LOGGER.exception("Replenishment scenario failed")
                self._send_json({"error": "Replenishment scenario failed."}, 500)

        def _import_sales(self) -> None:
            try:
                content_length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self._send_json({"error": "Invalid Content-Length."}, 400)
                return
            if content_length <= 0 or content_length > 5_100_000:
                self._send_json({"error": "Request body must be 1-5100000 bytes."}, 400)
                return
            try:
                payload = json.loads(self.rfile.read(content_length).decode("utf-8"))
                if not isinstance(payload, dict) or not isinstance(
                    payload.get("csv_text"), str
                ):
                    raise ValueError("Request JSON must contain a csv_text string.")
                result = service.import_sales_csv(payload["csv_text"])
                self._send_json(result, 200 if not result["errors"] else 422)
            except (json.JSONDecodeError, UnicodeDecodeError, ValueError) as error:
                self._send_json({"error": str(error)}, 400)
            except sqlite3.Error:
                LOGGER.exception("Sales CSV import failed")
                self._send_json({"error": "Sales CSV import failed."}, 500)

        def _send_static(self, relative_path: str, content_type: str) -> None:
            content = (ROOT / relative_path).read_bytes()
            self._send_bytes(content, content_type)

        def _send_json(self, payload: object, status: int = 200) -> None:
            content = json.dumps(payload).encode("utf-8")
            self._send_bytes(
                content, "application/json; charset=utf-8", status=status
            )

        def _send_csv(
            self,
            rows: list[dict[str, object]],
            filename: str,
            fieldnames: list[str] | None = None,
        ) -> None:
            output = io.StringIO(newline="")
            if rows:
                writer = csv.DictWriter(output, fieldnames=list(rows[0].keys()))
                writer.writeheader()
                writer.writerows(rows)
            elif fieldnames:
                writer = csv.writer(output)
                writer.writerow(fieldnames)
            content = output.getvalue().encode("utf-8-sig")
            self._send_bytes(
                content,
                "text/csv; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="{filename}"'},
            )

        def _send_bytes(
            self,
            content: bytes,
            content_type: str,
            status: int = 200,
            headers: dict[str, str] | None = None,
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(content)))
            self.send_header("X-Content-Type-Options", "nosniff")
            for name, value in (headers or {}).items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(content)

        def log_message(self, format_string: str, *args: object) -> None:
            LOGGER.info("%s - %s", self.address_string(), format_string % args)

    return RequestHandler


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DEFAULT_DATABASE)
    parser.add_argument("--host", default=os.getenv("HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.getenv("PORT", "8000")))
    args = parser.parse_args()

    if not args.database.is_file():
        parser.error(
            f"Database not found: {args.database}. Run `python seed_data.py` first."
        )
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    server = ThreadingHTTPServer(
        (args.host, args.port), make_handler(args.database)
    )
    print(f"Retail Inventory Intelligence running at http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping server.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
