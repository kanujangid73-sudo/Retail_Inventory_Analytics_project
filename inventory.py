"""Queries and business calculations for the retail inventory demo."""

from __future__ import annotations

import math
import json
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterator

from data_pipeline import validate_sales_csv

ROOT = Path(__file__).resolve().parent


@contextmanager
def connect_database(database_path: str | Path) -> Iterator[sqlite3.Connection]:
    connection = sqlite3.connect(database_path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def calculate_recommendation(
    *,
    units_last_7_days: int,
    units_last_28_days: int,
    on_hand_units: int,
    lead_time_days: int,
) -> dict[str, Any]:
    """Return a simple, explainable demand and replenishment estimate."""
    average_7_day = units_last_7_days / 7
    average_28_day = units_last_28_days / 28
    forecast_daily_units = (0.6 * average_7_day) + (0.4 * average_28_day)
    forecast_7_day_units = round(forecast_daily_units * 7, 1)

    daily_error_proxy = abs(average_7_day - average_28_day)
    variability_buffer = math.ceil(
        daily_error_proxy * math.sqrt(lead_time_days)
    )
    target_units = math.ceil(
        forecast_daily_units * (lead_time_days + 7) + variability_buffer
    )
    recommended_units = max(0, target_units - on_hand_units)
    days_of_cover = (
        on_hand_units / forecast_daily_units if forecast_daily_units > 0 else None
    )

    if days_of_cover is None:
        status = "no recent demand"
    elif days_of_cover <= lead_time_days:
        status = "at risk"
    elif days_of_cover <= lead_time_days + 7:
        status = "reorder soon"
    elif days_of_cover > 45:
        status = "overstocked"
    else:
        status = "healthy"

    return {
        "average_daily_units": round(forecast_daily_units, 2),
        "forecast_7_day_units": forecast_7_day_units,
        "days_of_cover": round(days_of_cover, 1) if days_of_cover is not None else None,
        "status": status,
        "target_stock_units": target_units,
        "recommended_units": recommended_units,
        "variability_buffer_units": variability_buffer,
    }


def calculate_availability(
    *,
    on_hand_units: int | None,
    active_reserved_units: int,
    average_daily_demand: float,
    snapshot_age_days: int | None,
    requested_units: int,
    inbound_units_30_days: int,
    earliest_inbound_date: str | None,
) -> dict[str, Any]:
    """Calculate conservative available-to-promise units for one location."""
    if on_hand_units is None or snapshot_age_days is None:
        return {
            "available_to_promise_units": 0,
            "theoretical_available_units": 0,
            "safety_buffer_units": 0,
            "reservation_overage_units": 0,
            "inventory_confidence": "unknown",
            "availability_status": "unknown",
            "promiseable": False,
            "earliest_inbound_date": earliest_inbound_date,
        }

    active_reserved_units = max(0, active_reserved_units)
    safety_buffer_units = (
        math.ceil(max(0.0, average_daily_demand) * 0.5)
        if average_daily_demand > 0
        else 0
    )
    theoretical_available_units = max(
        0, on_hand_units - active_reserved_units - safety_buffer_units
    )
    reservation_overage_units = max(0, active_reserved_units - on_hand_units)
    if snapshot_age_days > 1:
        return {
            "available_to_promise_units": 0,
            "theoretical_available_units": theoretical_available_units,
            "safety_buffer_units": safety_buffer_units,
            "reservation_overage_units": reservation_overage_units,
            "inventory_confidence": "stale",
            "availability_status": "verify_stock",
            "promiseable": False,
            "earliest_inbound_date": earliest_inbound_date,
        }

    if theoretical_available_units == 0:
        status = (
            "replenishment_expected"
            if inbound_units_30_days > 0
            else "out_of_stock"
        )
    elif theoretical_available_units < requested_units:
        status = "insufficient_quantity"
    elif theoretical_available_units <= 5:
        status = "low_stock"
    else:
        status = "available"
    return {
        "available_to_promise_units": theoretical_available_units,
        "theoretical_available_units": theoretical_available_units,
        "safety_buffer_units": safety_buffer_units,
        "reservation_overage_units": reservation_overage_units,
        "inventory_confidence": "fresh",
        "availability_status": status,
        "promiseable": theoretical_available_units >= requested_units,
        "earliest_inbound_date": earliest_inbound_date,
    }


class InventoryService:
    def __init__(self, database_path: str | Path):
        self.database_path = Path(database_path)
        if not self.database_path.is_file():
            raise FileNotFoundError(f"Database not found: {self.database_path}")
        with connect_database(self.database_path) as connection:
            connection.executescript(
                (ROOT / "schema.sql").read_text(encoding="utf-8")
            )

    def get_recommendations(self) -> list[dict[str, Any]]:
        today = date.today()
        start_28_days = (today - timedelta(days=27)).isoformat()
        start_7_days = (today - timedelta(days=6)).isoformat()
        with connect_database(self.database_path) as connection:
            rows = connection.execute(
                """
                SELECT
                    p.product_id,
                    p.sku,
                    p.product_name,
                    p.category,
                    p.unit_price,
                    st.store_id,
                    st.store_name,
                    COALESCE(i.on_hand_units, 0) AS on_hand_units,
                    COALESCE(i.lead_time_days, 7) AS lead_time_days,
                    COALESCE(SUM(
                        CASE WHEN sa.sales_date >= ? THEN sa.units_sold ELSE 0 END
                    ), 0) AS units_last_28_days,
                    COALESCE(SUM(
                        CASE WHEN sa.sales_date >= ? THEN sa.units_sold ELSE 0 END
                    ), 0) AS units_last_7_days
                FROM products AS p
                CROSS JOIN stores AS st
                LEFT JOIN sales AS sa
                    ON sa.product_id = p.product_id
                    AND sa.store_id = st.store_id
                    AND sa.sales_date >= ?
                LEFT JOIN inventory_snapshots AS i
                    ON i.product_id = p.product_id
                    AND i.store_id = st.store_id
                    AND i.snapshot_date = (
                        SELECT MAX(i_latest.snapshot_date)
                        FROM inventory_snapshots AS i_latest
                        WHERE i_latest.product_id = p.product_id
                          AND i_latest.store_id = st.store_id
                    )
                GROUP BY p.product_id, st.store_id
                ORDER BY st.store_name, p.product_name
                """,
                (start_7_days, start_28_days, start_28_days),
            ).fetchall()

        recommendations: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item.update(
                calculate_recommendation(
                    units_last_7_days=item["units_last_7_days"],
                    units_last_28_days=item["units_last_28_days"],
                    on_hand_units=item["on_hand_units"],
                    lead_time_days=item["lead_time_days"],
                )
            )
            recommendations.append(item)
        return recommendations

    def get_store_availability(
        self,
        *,
        product_id: str,
        channel: str,
        requested_units: int = 1,
    ) -> dict[str, Any] | None:
        if channel not in {"pickup", "ship_from_store"}:
            raise ValueError("channel must be 'pickup' or 'ship_from_store'.")
        if (
            not isinstance(requested_units, int)
            or isinstance(requested_units, bool)
            or not 1 <= requested_units <= 50
        ):
            raise ValueError("requested_units must be an integer from 1 to 50.")

        now = datetime.now().replace(microsecond=0)
        today = date.today()
        demand_start = (today - timedelta(days=27)).isoformat()
        inbound_end = (today + timedelta(days=30)).isoformat()
        with connect_database(self.database_path) as connection:
            product = connection.execute(
                """
                SELECT product_id, sku, product_name, category, unit_price
                FROM products WHERE product_id = ?
                """,
                (product_id,),
            ).fetchone()
            if product is None:
                return None

            rows = connection.execute(
                """
                SELECT
                    st.store_id,
                    st.store_name,
                    i.snapshot_date,
                    i.on_hand_units,
                    COALESCE((
                        SELECT SUM(r.reserved_units)
                        FROM inventory_reservations AS r
                        WHERE r.product_id = p.product_id
                          AND r.store_id = st.store_id
                          AND r.status IN ('held', 'confirmed')
                          AND (r.expires_at IS NULL OR r.expires_at > ?)
                    ), 0) AS active_reserved_units,
                    COALESCE((
                        SELECT AVG(s.units_sold)
                        FROM sales AS s
                        WHERE s.product_id = p.product_id
                          AND s.store_id = st.store_id
                          AND s.sales_date >= ?
                    ), 0) AS average_daily_demand,
                    COALESCE((
                        SELECT SUM(line.ordered_units)
                        FROM purchase_orders AS po
                        JOIN purchase_order_lines AS line
                            ON line.purchase_order_id = po.purchase_order_id
                        WHERE po.store_id = st.store_id
                          AND line.product_id = p.product_id
                          AND po.status = 'open'
                          AND po.expected_delivery_date >= ?
                          AND po.expected_delivery_date <= ?
                    ), 0) AS inbound_units_30_days,
                    COALESCE((
                        SELECT SUM(line.ordered_units)
                        FROM purchase_orders AS po
                        JOIN purchase_order_lines AS line
                            ON line.purchase_order_id = po.purchase_order_id
                        WHERE po.store_id = st.store_id
                          AND line.product_id = p.product_id
                          AND po.status = 'open'
                          AND po.expected_delivery_date >= ?
                          AND po.expected_delivery_date <= ?
                    ), 0) AS inbound_units_7_days,
                    (
                        SELECT MIN(po.expected_delivery_date)
                        FROM purchase_orders AS po
                        JOIN purchase_order_lines AS line
                            ON line.purchase_order_id = po.purchase_order_id
                        WHERE po.store_id = st.store_id
                          AND line.product_id = p.product_id
                          AND po.status = 'open'
                          AND po.expected_delivery_date >= ?
                          AND po.expected_delivery_date <= ?
                    ) AS earliest_inbound_date
                FROM products AS p
                CROSS JOIN stores AS st
                JOIN store_fulfillment_channels AS fc
                    ON fc.store_id = st.store_id
                   AND fc.channel = ?
                   AND fc.active = 1
                LEFT JOIN inventory_snapshots AS i
                    ON i.product_id = p.product_id
                   AND i.store_id = st.store_id
                   AND i.snapshot_date = (
                       SELECT MAX(i_latest.snapshot_date)
                       FROM inventory_snapshots AS i_latest
                       WHERE i_latest.product_id = p.product_id
                         AND i_latest.store_id = st.store_id
                   )
                WHERE p.product_id = ?
                ORDER BY st.store_name
                """,
                (
                    now.isoformat(),
                    demand_start,
                    today.isoformat(),
                    inbound_end,
                    today.isoformat(),
                    (today + timedelta(days=7)).isoformat(),
                    today.isoformat(),
                    inbound_end,
                    channel,
                    product_id,
                ),
            ).fetchall()

        offers: list[dict[str, Any]] = []
        for row in rows:
            offer = dict(row)
            snapshot_age = (
                (today - date.fromisoformat(offer["snapshot_date"])).days
                if offer["snapshot_date"]
                else None
            )
            calculated = calculate_availability(
                on_hand_units=offer["on_hand_units"],
                active_reserved_units=offer["active_reserved_units"],
                average_daily_demand=offer["average_daily_demand"],
                snapshot_age_days=snapshot_age,
                requested_units=requested_units,
                inbound_units_30_days=offer["inbound_units_30_days"],
                earliest_inbound_date=offer["earliest_inbound_date"],
            )
            offer.update(calculated)
            offer["snapshot_age_days"] = snapshot_age
            offer["inbound_units_7_days"] = offer.pop("inbound_units_7_days")
            offers.append(offer)

        priority = {
            "available": 0,
            "low_stock": 1,
            "insufficient_quantity": 2,
            "replenishment_expected": 3,
            "out_of_stock": 4,
            "verify_stock": 5,
            "unknown": 6,
        }
        offers.sort(
            key=lambda offer: (
                priority[offer["availability_status"]],
                -offer["available_to_promise_units"],
                offer["store_name"],
            )
        )
        return {
            "product": dict(product),
            "channel": channel,
            "requested_units": requested_units,
            "store_count": len(offers),
            "promiseable_store_count": sum(offer["promiseable"] for offer in offers),
            "offers": offers,
            "policy": (
                "Available-to-promise = on-hand minus active cross-channel "
                "reservations and a half-day demand safety buffer. Stock more "
                "than one day old is suppressed from promiseable inventory."
            ),
        }

    def get_replenishment_scenario(
        self,
        *,
        product_id: str,
        store_id: str,
        lead_time_days: int,
        coverage_days: int,
    ) -> dict[str, Any] | None:
        if (
            not isinstance(lead_time_days, int)
            or isinstance(lead_time_days, bool)
            or not 1 <= lead_time_days <= 60
        ):
            raise ValueError("lead_time_days must be an integer from 1 to 60.")
        if (
            not isinstance(coverage_days, int)
            or isinstance(coverage_days, bool)
            or not 0 <= coverage_days <= 60
        ):
            raise ValueError("coverage_days must be an integer from 0 to 60.")

        item = next(
            (
                recommendation
                for recommendation in self.get_recommendations()
                if recommendation["product_id"] == product_id
                and recommendation["store_id"] == store_id
            ),
            None,
        )
        if item is None:
            return None

        average_7_day = item["units_last_7_days"] / 7
        average_28_day = item["units_last_28_days"] / 28
        variability_buffer = math.ceil(
            abs(average_7_day - average_28_day) * math.sqrt(lead_time_days)
        )
        scenario_daily_demand = (0.6 * average_7_day) + (0.4 * average_28_day)
        scenario_target = math.ceil(
            scenario_daily_demand * (lead_time_days + coverage_days)
            + variability_buffer
        )
        scenario_reorder = max(0, scenario_target - item["on_hand_units"])
        return {
            "product_id": product_id,
            "store_id": store_id,
            "product_name": item["product_name"],
            "store_name": item["store_name"],
            "average_daily_units": item["average_daily_units"],
            "on_hand_units": item["on_hand_units"],
            "baseline": {
                "lead_time_days": item["lead_time_days"],
                "coverage_days": 7,
                "target_stock_units": item["target_stock_units"],
                "recommended_units": item["recommended_units"],
            },
            "scenario": {
                "lead_time_days": lead_time_days,
                "coverage_days": coverage_days,
                "variability_buffer_units": variability_buffer,
                "target_stock_units": scenario_target,
                "recommended_units": scenario_reorder,
            },
            "change_units": scenario_reorder - item["recommended_units"],
            "assumption": (
                "Demand remains at the current weighted 7/28-day average; only "
                "supplier lead time and coverage days change."
            ),
        }

    def get_summary(self) -> dict[str, Any]:
        recommendations = self.get_recommendations()
        today = date.today()
        start_30_days = (today - timedelta(days=29)).isoformat()
        with connect_database(self.database_path) as connection:
            sales = connection.execute(
                """
                SELECT COALESCE(SUM(sa.units_sold * p.unit_price), 0) AS revenue,
                       COALESCE(SUM(sa.units_sold), 0) AS units_sold
                FROM sales AS sa
                JOIN products AS p ON p.product_id = sa.product_id
                WHERE sa.sales_date >= ?
                """,
                (start_30_days,),
            ).fetchone()
        at_risk = sum(item["status"] == "at risk" for item in recommendations)
        return {
            "revenue_last_30_days": round(sales["revenue"], 2),
            "units_sold_last_30_days": sales["units_sold"],
            "product_store_count": len(recommendations),
            "at_risk_count": at_risk,
            "recommended_units_total": sum(
                item["recommended_units"] for item in recommendations
            ),
            "inventory_retail_value": round(
                sum(item["on_hand_units"] * item["unit_price"] for item in recommendations),
                2,
            ),
        }

    def get_category_breakdown(self, days: int = 30) -> list[dict[str, Any]]:
        if not 7 <= days <= 90:
            raise ValueError("days must be between 7 and 90")
        start_date = (date.today() - timedelta(days=days - 1)).isoformat()
        with connect_database(self.database_path) as connection:
            rows = connection.execute(
                """
                SELECT p.category,
                       SUM(sa.units_sold) AS units_sold,
                       ROUND(SUM(sa.units_sold * p.unit_price), 2) AS revenue
                FROM sales AS sa
                JOIN products AS p ON p.product_id = sa.product_id
                WHERE sa.sales_date >= ?
                GROUP BY p.category
                ORDER BY revenue DESC
                """,
                (start_date,),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_supplier_scorecards(self) -> list[dict[str, Any]]:
        with connect_database(self.database_path) as connection:
            rows = connection.execute(
                """
                WITH order_metrics AS (
                    SELECT supplier_id,
                           COUNT(*) AS total_orders,
                           SUM(CASE WHEN status = 'received' THEN 1 ELSE 0 END)
                               AS received_orders,
                           SUM(CASE WHEN status = 'open' THEN 1 ELSE 0 END)
                               AS open_orders,
                           SUM(CASE
                               WHEN received_date <= expected_delivery_date
                               THEN 1 ELSE 0
                           END) AS on_time_orders,
                           AVG(CASE WHEN received_date IS NOT NULL
                               THEN julianday(received_date) - julianday(order_date)
                           END) AS average_actual_lead_time,
                           AVG(CASE WHEN received_date IS NOT NULL
                               THEN julianday(received_date)
                                   - julianday(expected_delivery_date)
                           END) AS average_delay_days
                    FROM purchase_orders
                    GROUP BY supplier_id
                ),
                spend_metrics AS (
                    SELECT po.supplier_id,
                           SUM(line.ordered_units * line.unit_cost) AS total_spend
                    FROM purchase_orders AS po
                    JOIN purchase_order_lines AS line
                        ON line.purchase_order_id = po.purchase_order_id
                    WHERE po.status != 'cancelled'
                    GROUP BY po.supplier_id
                ),
                product_metrics AS (
                    SELECT supplier_id, COUNT(*) AS product_count
                    FROM product_suppliers
                    GROUP BY supplier_id
                )
                SELECT s.supplier_id, s.supplier_name, s.region, s.product_focus,
                       s.nominal_lead_time_days,
                       COALESCE(o.total_orders, 0) AS total_orders,
                       COALESCE(o.received_orders, 0) AS received_orders,
                       COALESCE(o.open_orders, 0) AS open_orders,
                       COALESCE(o.on_time_orders, 0) AS on_time_orders,
                       CASE WHEN COALESCE(o.received_orders, 0) > 0
                           THEN ROUND(
                               o.on_time_orders * 100.0 / o.received_orders, 1
                           )
                           ELSE NULL
                       END AS on_time_rate_percent,
                       ROUND(o.average_actual_lead_time, 1)
                           AS average_actual_lead_time_days,
                       ROUND(o.average_delay_days, 1) AS average_delay_days,
                       ROUND(COALESCE(sp.total_spend, 0), 2) AS procurement_spend,
                       COALESCE(pm.product_count, 0) AS products_supported
                FROM suppliers AS s
                LEFT JOIN order_metrics AS o ON o.supplier_id = s.supplier_id
                LEFT JOIN spend_metrics AS sp ON sp.supplier_id = s.supplier_id
                LEFT JOIN product_metrics AS pm ON pm.supplier_id = s.supplier_id
                ORDER BY on_time_rate_percent ASC, procurement_spend DESC
                """
            ).fetchall()
        scorecards = [dict(row) for row in rows]
        for scorecard in scorecards:
            reliability = scorecard["on_time_rate_percent"]
            if reliability is None:
                scorecard["performance_status"] = "no delivery history"
            elif reliability < 85:
                scorecard["performance_status"] = "needs attention"
            elif reliability < 95:
                scorecard["performance_status"] = "monitor"
            else:
                scorecard["performance_status"] = "on target"
        return scorecards

    def get_trends(self, days: int = 30) -> list[dict[str, Any]]:
        if not 7 <= days <= 90:
            raise ValueError("days must be between 7 and 90")
        start_date = (date.today() - timedelta(days=days - 1)).isoformat()
        with connect_database(self.database_path) as connection:
            rows = connection.execute(
                """
                SELECT sa.sales_date,
                       SUM(sa.units_sold) AS units_sold,
                       ROUND(SUM(sa.units_sold * p.unit_price), 2) AS revenue
                FROM sales AS sa
                JOIN products AS p ON p.product_id = sa.product_id
                WHERE sa.sales_date >= ?
                GROUP BY sa.sales_date
                ORDER BY sa.sales_date
                """,
                (start_date,),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_recent_actions(self, limit: int = 20) -> list[dict[str, Any]]:
        if not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")
        with connect_database(self.database_path) as connection:
            rows = connection.execute(
                """
                SELECT a.action_id, a.created_at, a.action, a.recommended_units,
                       a.note, p.product_name, p.sku, st.store_name
                FROM recommendation_actions AS a
                JOIN products AS p ON p.product_id = a.product_id
                JOIN stores AS st ON st.store_id = a.store_id
                ORDER BY a.action_id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_forecast_backtest(self) -> dict[str, Any]:
        """Compare two daily forecasts on a rolling, strictly chronological holdout."""
        with connect_database(self.database_path) as connection:
            rows = connection.execute(
                """
                SELECT sales_date, store_id, product_id, units_sold
                FROM sales
                ORDER BY store_id, product_id, sales_date
                """
            ).fetchall()

        series: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for row in rows:
            key = (row["store_id"], row["product_id"])
            series.setdefault(key, []).append(
                {"date": date.fromisoformat(row["sales_date"]), "units": row["units_sold"]}
            )

        results: dict[str, dict[str, float]] = {
            "weighted_moving_average": {"absolute_error": 0.0, "signed_error": 0.0},
            "same_weekday_last_week": {"absolute_error": 0.0, "signed_error": 0.0},
        }
        actual_total = 0
        evaluated_points = 0
        evaluation_dates: set[date] = set()
        skipped_points = 0

        for observations in series.values():
            units_by_date = {point["date"]: point["units"] for point in observations}
            candidates = observations[-28:]
            for target in candidates:
                target_date = target["date"]
                prior_28_dates = [
                    target_date - timedelta(days=offset)
                    for offset in range(1, 29)
                ]
                prior_7_date = target_date - timedelta(days=7)
                if any(day not in units_by_date for day in prior_28_dates):
                    skipped_points += 1
                    continue
                recent_7 = [
                    units_by_date[target_date - timedelta(days=offset)]
                    for offset in range(1, 8)
                ]
                recent_28 = [units_by_date[day] for day in prior_28_dates]
                if prior_7_date not in units_by_date:
                    skipped_points += 1
                    continue

                weighted_forecast = (
                    0.6 * (sum(recent_7) / 7)
                    + 0.4 * (sum(recent_28) / 28)
                )
                seasonal_naive_forecast = units_by_date[prior_7_date]
                actual = target["units"]
                forecasts = {
                    "weighted_moving_average": weighted_forecast,
                    "same_weekday_last_week": seasonal_naive_forecast,
                }
                for model, forecast in forecasts.items():
                    results[model]["absolute_error"] += abs(actual - forecast)
                    results[model]["signed_error"] += forecast - actual
                actual_total += actual
                evaluated_points += 1
                evaluation_dates.add(target_date)

        metrics = []
        for model, totals in results.items():
            metrics.append(
                {
                    "model": model,
                    "wape_percent": round(
                        totals["absolute_error"] / actual_total * 100, 2
                    )
                    if actual_total
                    else None,
                    "mae_units": round(
                        totals["absolute_error"] / evaluated_points, 2
                    )
                    if evaluated_points
                    else None,
                    "bias_units": round(
                        totals["signed_error"] / evaluated_points, 2
                    )
                    if evaluated_points
                    else None,
                }
            )

        best_model = min(
            metrics,
            key=lambda metric: (
                metric["wape_percent"]
                if metric["wape_percent"] is not None
                else float("inf")
            ),
        )["model"] if evaluated_points and actual_total else None
        return {
            "evaluation_days": len(evaluation_dates),
            "product_store_series": len(series),
            "evaluated_points": evaluated_points,
            "skipped_points": skipped_points,
            "best_model_by_wape": best_model,
            "metrics": metrics,
            "methodology": (
                "Rolling-origin daily evaluation on the latest 28 observed dates "
                "per product/store. Each forecast uses only earlier sales; WAPE, "
                "MAE, and signed forecast bias are reported."
            ),
        }

    def get_data_quality(self) -> dict[str, Any]:
        today = date.today()
        with connect_database(self.database_path) as connection:
            sales = connection.execute(
                """
                SELECT COUNT(*) AS row_count,
                       COUNT(DISTINCT store_id || ':' || product_id) AS series_count,
                       MIN(sales_date) AS first_date,
                       MAX(sales_date) AS latest_date,
                       COALESCE(SUM(CASE WHEN sales_date > ? THEN 1 ELSE 0 END), 0)
                           AS future_rows
                FROM sales
                """,
                (today.isoformat(),),
            ).fetchone()
            series_coverage = connection.execute(
                """
                SELECT store_id, product_id, MIN(sales_date) AS first_date,
                       MAX(sales_date) AS last_date, COUNT(*) AS row_count
                FROM sales
                GROUP BY store_id, product_id
                """
            ).fetchall()
            missing_inventory = connection.execute(
                """
                SELECT COUNT(*) AS missing_count
                FROM products AS p
                CROSS JOIN stores AS st
                WHERE NOT EXISTS (
                    SELECT 1 FROM inventory_snapshots AS i
                    WHERE i.product_id = p.product_id AND i.store_id = st.store_id
                )
                """
            ).fetchone()["missing_count"]
            inventory = connection.execute(
                "SELECT MAX(snapshot_date) AS latest_snapshot FROM inventory_snapshots"
            ).fetchone()
            latest_import = connection.execute(
                """
                SELECT imported_at, file_name, rows_imported, status
                FROM data_import_runs
                ORDER BY import_id DESC LIMIT 1
                """
            ).fetchone()
            product_count = connection.execute(
                "SELECT COUNT(*) FROM products"
            ).fetchone()[0]
            store_count = connection.execute(
                "SELECT COUNT(*) FROM stores"
            ).fetchone()[0]
            supplier_count = connection.execute(
                "SELECT COUNT(*) FROM suppliers"
            ).fetchone()[0]
            missing_supplier_mapping = connection.execute(
                """
                SELECT COUNT(*) FROM products AS p
                WHERE NOT EXISTS (
                    SELECT 1 FROM product_suppliers AS ps
                    WHERE ps.product_id = p.product_id
                )
                """
            ).fetchone()[0]
            purchase_order_count = connection.execute(
                "SELECT COUNT(*) FROM purchase_orders"
            ).fetchone()[0]
            open_purchase_order_count = connection.execute(
                "SELECT COUNT(*) FROM purchase_orders WHERE status = 'open'"
            ).fetchone()[0]

        latest_inventory_date = inventory["latest_snapshot"]
        inventory_age = (
            (today - date.fromisoformat(latest_inventory_date)).days
            if latest_inventory_date
            else None
        )
        missing_sales_days = sum(
            max(
                0,
                (date.fromisoformat(row["last_date"]) - date.fromisoformat(row["first_date"])).days
                + 1
                - row["row_count"],
            )
            for row in series_coverage
        )
        checks = [
            {
                "name": "Sales fact records",
                "status": "pass" if sales["row_count"] else "fail",
                "value": sales["row_count"],
                "detail": f"{sales['series_count']} product/store series",
            },
            {
                "name": "Future-dated sales",
                "status": "pass" if not sales["future_rows"] else "fail",
                "value": sales["future_rows"],
                "detail": "Sales dates must not be in the future",
            },
            {
                "name": "Sales date coverage",
                "status": "pass" if not missing_sales_days else "warning",
                "value": "Complete"
                if not missing_sales_days
                else f"{missing_sales_days} gaps",
                "detail": "Missing dates within each product/store series range",
            },
            {
                "name": "Inventory coverage",
                "status": "pass" if not missing_inventory else "warning",
                "value": f"{product_count * store_count - missing_inventory}/"
                f"{product_count * store_count}",
                "detail": f"{missing_inventory} product/store pairs lack a snapshot",
            },
            {
                "name": "Inventory freshness",
                "status": "pass"
                if inventory_age is not None and inventory_age <= 2
                else "warning",
                "value": f"{inventory_age} days old"
                if inventory_age is not None
                else "No snapshots",
                "detail": "Current inventory should be refreshed at least every 2 days",
            },
            {
                "name": "Supplier mappings",
                "status": "pass"
                if supplier_count and not missing_supplier_mapping
                else "warning",
                "value": f"{product_count - missing_supplier_mapping}/{product_count}",
                "detail": f"{supplier_count} suppliers in the reference table",
            },
            {
                "name": "Purchase order history",
                "status": "pass" if purchase_order_count else "warning",
                "value": f"{purchase_order_count} orders",
                "detail": f"{open_purchase_order_count} currently open",
            },
        ]
        return {
            "overall_status": (
                "fail"
                if any(check["status"] == "fail" for check in checks)
                else "warning"
                if any(check["status"] == "warning" for check in checks)
                else "pass"
            ),
            "sales_row_count": sales["row_count"],
            "sales_date_range": {
                "first": sales["first_date"],
                "latest": sales["latest_date"],
            },
            "latest_import": dict(latest_import) if latest_import else None,
            "checks": checks,
        }

    def import_sales_csv(self, csv_text: str) -> dict[str, Any]:
        if not csv_text.strip():
            raise ValueError("CSV content is empty.")
        if len(csv_text.encode("utf-8")) > 5_000_000:
            raise ValueError("CSV content exceeds the 5 MB limit.")

        with connect_database(self.database_path) as connection:
            rows, errors = validate_sales_csv(connection, csv_text)
            if errors:
                connection.execute(
                    """
                    INSERT INTO data_import_runs
                        (file_name, rows_imported, status, validation_errors)
                    VALUES (?, 0, 'failed', ?)
                    """,
                    ("uploaded_sales.csv", json.dumps(errors)),
                )
                return {"imported_rows": 0, "errors": errors}
            if not rows:
                errors = [{"row": 1, "message": "CSV contains no sales records."}]
                connection.execute(
                    """
                    INSERT INTO data_import_runs
                        (file_name, rows_imported, status, validation_errors)
                    VALUES (?, 0, 'failed', ?)
                    """,
                    ("uploaded_sales.csv", json.dumps(errors)),
                )
                return {"imported_rows": 0, "errors": errors}

            connection.executemany(
                """
                INSERT INTO sales (sales_date, store_id, product_id, units_sold)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(sales_date, store_id, product_id)
                DO UPDATE SET units_sold = excluded.units_sold
                """,
                rows,
            )
            connection.execute(
                """
                INSERT INTO data_import_runs
                    (file_name, rows_imported, status, validation_errors)
                VALUES (?, ?, 'succeeded', '[]')
                """,
                ("uploaded_sales.csv", len(rows)),
            )
        return {"imported_rows": len(rows), "errors": []}

    def get_product_detail(
        self, product_id: str, store_id: str
    ) -> dict[str, Any] | None:
        item = next(
            (
                recommendation
                for recommendation in self.get_recommendations()
                if recommendation["product_id"] == product_id
                and recommendation["store_id"] == store_id
            ),
            None,
        )
        if item is None:
            return None

        start_date = (date.today() - timedelta(days=29)).isoformat()
        with connect_database(self.database_path) as connection:
            history = connection.execute(
                """
                SELECT sales_date, units_sold
                FROM sales
                WHERE product_id = ? AND store_id = ? AND sales_date >= ?
                ORDER BY sales_date
                """,
                (product_id, store_id, start_date),
            ).fetchall()
        item["sales_history"] = [dict(row) for row in history]
        return item

    def record_action(
        self,
        *,
        product_id: str,
        store_id: str,
        action: str,
        recommended_units: int,
        note: str,
    ) -> int:
        if action not in {"ordered", "dismissed"}:
            raise ValueError("action must be 'ordered' or 'dismissed'")
        if recommended_units < 0:
            raise ValueError("recommended_units cannot be negative")
        if len(note) > 500:
            raise ValueError("note must be 500 characters or fewer")

        with connect_database(self.database_path) as connection:
            cursor = connection.execute(
                """
                INSERT INTO recommendation_actions
                    (store_id, product_id, action, recommended_units, note)
                VALUES (?, ?, ?, ?, ?)
                """,
                (store_id, product_id, action, recommended_units, note),
            )
            return int(cursor.lastrowid)

    def export_sales_csv_rows(self) -> list[dict[str, Any]]:
        with connect_database(self.database_path) as connection:
            rows = connection.execute(
                """
                SELECT sa.sales_date, st.store_id, st.store_name,
                       p.product_id, p.sku, p.product_name, p.category,
                       sa.units_sold, p.unit_price,
                       ROUND(sa.units_sold * p.unit_price, 2) AS sales_revenue
                FROM sales AS sa
                JOIN stores AS st ON st.store_id = sa.store_id
                JOIN products AS p ON p.product_id = sa.product_id
                ORDER BY sa.sales_date, st.store_name, p.product_name
                """
            ).fetchall()
        return [dict(row) for row in rows]

    def export_recommendations_csv_rows(self) -> list[dict[str, Any]]:
        return self.get_recommendations()

    def export_trends_csv_rows(self, days: int = 30) -> list[dict[str, Any]]:
        return self.get_trends(days)

    def export_backtest_csv_rows(self) -> list[dict[str, Any]]:
        report = self.get_forecast_backtest()
        return [
            {
                **metric,
                "evaluation_days": report["evaluation_days"],
                "evaluated_points": report["evaluated_points"],
                "best_model_by_wape": report["best_model_by_wape"],
            }
            for metric in report["metrics"]
        ]
