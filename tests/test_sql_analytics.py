import shutil
import tempfile
import unittest
from pathlib import Path

from inventory import connect_database
from seed_data import DEFAULT_DATABASE, create_seed_database


ROOT = Path(__file__).resolve().parents[1]
QUERY_FILES = sorted((ROOT / "sql").glob("*.sql"))


class SqlAnalyticsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp_dir = tempfile.TemporaryDirectory()
        cls.database_path = Path(cls.temp_dir.name) / "analytics.db"
        if DEFAULT_DATABASE.is_file():
            shutil.copyfile(DEFAULT_DATABASE, cls.database_path)
        else:
            create_seed_database(cls.database_path)

    @classmethod
    def tearDownClass(cls):
        cls.temp_dir.cleanup()

    def test_sql_pack_executes_and_returns_expected_analytics(self):
        self.assertEqual(len(QUERY_FILES), 5)
        with connect_database(self.database_path) as connection:
            results = {
                query_file.name: connection.execute(
                    query_file.read_text(encoding="utf-8")
                ).fetchall()
                for query_file in QUERY_FILES
            }

        self.assertEqual(len(results["01_product_performance_90d.sql"]), 48)
        self.assertEqual(len(results["02_inventory_risk_by_store.sql"]), 576)
        self.assertEqual(len(results["03_supplier_delivery_scorecard.sql"]), 8)
        self.assertEqual(len(results["04_abc_product_classification.sql"]), 48)
        self.assertGreater(len(results["05_open_purchase_orders.sql"]), 0)

        supplier_row = results["03_supplier_delivery_scorecard.sql"][0]
        self.assertIn("on_time_delivery_percent", supplier_row.keys())
        self.assertIn("estimated_order_value", supplier_row.keys())
        abc_classes = {
            row["abc_class"]
            for row in results["04_abc_product_classification.sql"]
        }
        self.assertTrue(abc_classes.issubset({"A", "B", "C"}))


if __name__ == "__main__":
    unittest.main()
