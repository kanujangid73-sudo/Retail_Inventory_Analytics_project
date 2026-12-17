import sqlite3
import shutil
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

from inventory import (
    InventoryService,
    calculate_availability,
    calculate_recommendation,
    connect_database,
)
from seed_data import (
    HISTORY_DAYS,
    PRODUCTS,
    STORES,
    SUPPLIERS,
    create_seed_database,
)


class RecommendationTests(unittest.TestCase):
    def test_zero_demand_does_not_create_false_stockout_risk(self):
        result = calculate_recommendation(
            units_last_7_days=0,
            units_last_28_days=0,
            on_hand_units=20,
            lead_time_days=5,
        )
        self.assertEqual(result["status"], "no recent demand")
        self.assertIsNone(result["days_of_cover"])
        self.assertEqual(result["recommended_units"], 0)

    def test_recommendation_increases_when_stock_is_below_lead_time_demand(self):
        low_stock = calculate_recommendation(
            units_last_7_days=70,
            units_last_28_days=280,
            on_hand_units=5,
            lead_time_days=5,
        )
        higher_stock = calculate_recommendation(
            units_last_7_days=70,
            units_last_28_days=280,
            on_hand_units=80,
            lead_time_days=5,
        )
        self.assertEqual(low_stock["status"], "at risk")
        self.assertGreater(low_stock["recommended_units"], 0)
        self.assertLess(higher_stock["recommended_units"], low_stock["recommended_units"])

    def test_availability_subtracts_reservations_and_safety_buffer(self):
        result = calculate_availability(
            on_hand_units=20,
            active_reserved_units=4,
            average_daily_demand=3.1,
            snapshot_age_days=0,
            requested_units=10,
            inbound_units_30_days=0,
            earliest_inbound_date=None,
        )
        self.assertEqual(result["safety_buffer_units"], 2)
        self.assertEqual(result["available_to_promise_units"], 14)
        self.assertTrue(result["promiseable"])

    def test_stale_inventory_is_never_promiseable(self):
        result = calculate_availability(
            on_hand_units=50,
            active_reserved_units=0,
            average_daily_demand=1,
            snapshot_age_days=2,
            requested_units=1,
            inbound_units_30_days=0,
            earliest_inbound_date=None,
        )
        self.assertEqual(result["availability_status"], "verify_stock")
        self.assertEqual(result["available_to_promise_units"], 0)
        self.assertFalse(result["promiseable"])

    def test_inbound_stock_is_signal_not_sellable_inventory(self):
        result = calculate_availability(
            on_hand_units=2,
            active_reserved_units=2,
            average_daily_demand=1,
            snapshot_age_days=0,
            requested_units=1,
            inbound_units_30_days=12,
            earliest_inbound_date="2026-03-10",
        )
        self.assertEqual(result["availability_status"], "replenishment_expected")
        self.assertEqual(result["available_to_promise_units"], 0)
        self.assertFalse(result["promiseable"])


class InventoryServiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.seed_dir = tempfile.TemporaryDirectory()
        cls.seed_database_path = Path(cls.seed_dir.name) / "seed.db"
        create_seed_database(cls.seed_database_path)

    @classmethod
    def tearDownClass(cls):
        cls.seed_dir.cleanup()

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temp_dir.name) / "retail.db"
        shutil.copyfile(self.seed_database_path, self.database_path)
        self.service = InventoryService(self.database_path)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_seed_data_supports_summary_and_product_detail(self):
        summary = self.service.get_summary()
        recommendations = self.service.get_recommendations()
        detail = self.service.get_product_detail(
            recommendations[0]["product_id"], recommendations[0]["store_id"]
        )
        expected_positions = len(PRODUCTS) * len(STORES)
        self.assertEqual(summary["product_store_count"], expected_positions)
        self.assertEqual(len(recommendations), expected_positions)
        self.assertEqual(len(detail["sales_history"]), 30)

    def test_availability_respects_fulfillment_eligibility_and_input_validation(self):
        pickup = self.service.get_store_availability(
            product_id="P001", channel="pickup"
        )
        ship_from_store = self.service.get_store_availability(
            product_id="P001", channel="ship_from_store"
        )
        self.assertEqual(pickup["store_count"], len(STORES))
        self.assertLess(ship_from_store["store_count"], pickup["store_count"])
        self.assertEqual(pickup["requested_units"], 1)
        self.assertIsNone(self.service.get_store_availability(
            product_id="UNKNOWN", channel="pickup"
        ))
        with self.assertRaises(ValueError):
            self.service.get_store_availability(
                product_id="P001", channel="delivery"
            )
        with self.assertRaises(ValueError):
            self.service.get_store_availability(
                product_id="P001", channel="pickup", requested_units=True
            )

    def test_expired_reservations_are_ignored_and_stale_stock_is_suppressed(self):
        stale_date = (date.today() - timedelta(days=2)).isoformat()
        now = datetime.now().replace(microsecond=0)
        with connect_database(self.database_path) as connection:
            connection.execute(
                "DELETE FROM inventory_reservations WHERE store_id = ? AND product_id = ?",
                ("S001", "P001"),
            )
            connection.execute(
                """
                UPDATE inventory_snapshots
                SET snapshot_date = ?, on_hand_units = 20
                WHERE store_id = ? AND product_id = ?
                """,
                (stale_date, "S001", "P001"),
            )
            connection.executemany(
                """
                INSERT INTO inventory_reservations
                    (reservation_id, store_id, product_id, channel, reserved_units,
                     status, created_at, expires_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    ("test-active", "S001", "P001", "pickup", 3, "confirmed",
                     now.isoformat(), (now + timedelta(hours=1)).isoformat()),
                    ("test-expired", "S001", "P001", "web", 9, "held",
                     (now - timedelta(hours=2)).isoformat(),
                     (now - timedelta(hours=1)).isoformat()),
                ],
            )
        result = self.service.get_store_availability(
            product_id="P001", channel="pickup"
        )
        offer = next(item for item in result["offers"] if item["store_id"] == "S001")
        self.assertEqual(offer["active_reserved_units"], 3)
        self.assertEqual(offer["availability_status"], "verify_stock")
        self.assertEqual(offer["available_to_promise_units"], 0)

    def test_buyer_action_is_persisted_and_unknown_items_are_rejected(self):
        recommendations = self.service.get_recommendations()
        item = recommendations[0]
        action_id = self.service.record_action(
            product_id=item["product_id"],
            store_id=item["store_id"],
            action="ordered",
            recommended_units=item["recommended_units"],
            note="Approved for the next order",
        )
        self.assertGreater(action_id, 0)
        with self.assertRaises(sqlite3.IntegrityError):
            self.service.record_action(
                product_id="missing",
                store_id=item["store_id"],
                action="ordered",
                recommended_units=1,
                note="",
            )

    def test_seed_refuses_to_overwrite_existing_demo_sales(self):
        with self.assertRaises(FileExistsError):
            create_seed_database(self.database_path)

    def test_backtest_uses_chronological_holdout_and_compares_baselines(self):
        result = self.service.get_forecast_backtest()
        self.assertEqual(result["product_store_series"], len(PRODUCTS) * len(STORES))
        self.assertEqual(result["evaluation_days"], 28)
        self.assertEqual(
            result["evaluated_points"], len(PRODUCTS) * len(STORES) * 28
        )
        self.assertEqual(len(result["metrics"]), 2)
        self.assertTrue(
            all(metric["wape_percent"] is not None for metric in result["metrics"])
        )
        self.assertIn(
            result["best_model_by_wape"],
            {"weighted_moving_average", "same_weekday_last_week"},
        )

    def test_scenario_recalculates_order_quantity_without_changing_baseline(self):
        item = self.service.get_recommendations()[0]
        baseline_scenario = self.service.get_replenishment_scenario(
            product_id=item["product_id"],
            store_id=item["store_id"],
            lead_time_days=item["lead_time_days"],
            coverage_days=7,
        )
        extended_scenario = self.service.get_replenishment_scenario(
            product_id=item["product_id"],
            store_id=item["store_id"],
            lead_time_days=item["lead_time_days"] + 5,
            coverage_days=14,
        )
        self.assertEqual(
            baseline_scenario["scenario"]["recommended_units"],
            item["recommended_units"],
        )
        self.assertGreaterEqual(
            extended_scenario["scenario"]["recommended_units"],
            item["recommended_units"],
        )
        with self.assertRaises(ValueError):
            self.service.get_replenishment_scenario(
                product_id=item["product_id"],
                store_id=item["store_id"],
                lead_time_days=True,
                coverage_days=7,
            )

    def test_supplier_scorecards_include_delivery_and_spend_metrics(self):
        scorecards = self.service.get_supplier_scorecards()
        self.assertEqual(len(scorecards), len(SUPPLIERS))
        self.assertTrue(all(card["total_orders"] > 0 for card in scorecards))
        self.assertTrue(
            all(card["on_time_rate_percent"] is not None for card in scorecards)
        )
        self.assertTrue(all(card["procurement_spend"] > 0 for card in scorecards))

    def test_csv_import_validates_full_batch_before_writing(self):
        first_date = (date.today() - timedelta(days=101)).isoformat()
        conflict_date = (date.today() - timedelta(days=100)).isoformat()
        valid_csv = "\ufeff" + (
            "sales_date,store_id,product_id,units_sold\n"
            f"{first_date},S001,P001,12\n"
        )
        result = self.service.import_sales_csv(valid_csv)
        self.assertEqual(result["imported_rows"], 1)
        self.assertEqual(result["errors"], [])

        with connect_database(self.database_path) as connection:
            baseline_row = connection.execute(
                """
                SELECT units_sold FROM sales
                WHERE sales_date = ?
                  AND store_id = 'S001' AND product_id = 'P001'
                """,
                (conflict_date,),
            ).fetchone()
        invalid_csv = (
            "sales_date,store_id,product_id,units_sold\n"
            f"{conflict_date},S001,P001,5\n"
            f"{(date.today() - timedelta(days=99)).isoformat()},UNKNOWN,P001,4\n"
        )
        failed = self.service.import_sales_csv(invalid_csv)
        self.assertEqual(failed["imported_rows"], 0)
        self.assertEqual(len(failed["errors"]), 1)
        with connect_database(self.database_path) as connection:
            row = connection.execute(
                """
                SELECT units_sold FROM sales
                WHERE sales_date = ?
                  AND store_id = 'S001' AND product_id = 'P001'
                """,
                (conflict_date,),
            ).fetchone()
            imports = [
                tuple(row)
                for row in connection.execute(
                    "SELECT status, rows_imported FROM data_import_runs ORDER BY import_id"
                ).fetchall()
            ]
        self.assertEqual(tuple(row), tuple(baseline_row))
        self.assertEqual(imports, [("succeeded", 1), ("failed", 0)])

    def test_quality_and_trend_endpoints_have_usable_results(self):
        quality = self.service.get_data_quality()
        trends = self.service.get_trends(days=30)
        self.assertEqual(
            quality["sales_row_count"],
            len(PRODUCTS) * len(STORES) * HISTORY_DAYS,
        )
        self.assertEqual(quality["overall_status"], "pass")
        self.assertEqual(len(trends), 30)
        with self.assertRaises(ValueError):
            self.service.get_trends(days=180)


if __name__ == "__main__":
    unittest.main()
