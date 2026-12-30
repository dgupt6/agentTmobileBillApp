# Run: python -m unittest discover tests
import os
import tempfile
import unittest

import pandas as pd

from tmobile_bill_agent import bill_store

BILL = pd.DataFrame([
    {"Phone Number": "(111) 222-3333", "Line Type": "Voice", "Plans": 10.0, "Equipment": 5.0,
     "Services": 0.0, "One-time": 0.0, "Total": 15.0},
    {"Phone Number": "(444) 555-6666", "Line Type": "Wearable", "Plans": 10.0, "Equipment": 0.0,
     "Services": 0.0, "One-time": 0.0, "Total": 10.0},
])
FINAL = pd.DataFrame({"Person": ["(111) 222-3333", "(444) 555-6666"], "Individual amount": [20.0, 12.5]})


class BillStoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "a.db")

    def tearDown(self):
        self.tmp.cleanup()

    def test_save_load_replace_delete(self):
        bill_store.save_bill("2026-01", 25.0, BILL, FINAL, path=self.db)
        bill_store.save_bill("2026-02", 30.0, BILL, FINAL, path=self.db)
        bill_store.save_bill("2026-01", 26.0, BILL, FINAL, path=self.db)   # replace
        self.assertEqual(bill_store.list_totals(self.db)["Total"].tolist(), [26.0, 30.0])
        lines = bill_store.load_lines("2026-01", self.db)
        self.assertEqual(lines["Phone Number"].tolist(), ["(111) 222-3333", "(444) 555-6666"])
        self.assertEqual(lines["Individual amount"].tolist(), [20.0, 12.5])
        self.assertEqual(bill_store.per_line_history(self.db).shape, (2, 2))
        bill_store.delete_month("2026-01", self.db)
        self.assertFalse(bill_store.month_exists("2026-01", self.db))
        self.assertTrue(bill_store.load_lines("2026-01", self.db).empty)   # lines removed too

    def test_export_import_roundtrip(self):
        bill_store.save_bill("2026-01", 25.0, BILL, FINAL, path=self.db)
        data = bill_store.export_sqlite(self.db)
        other = os.path.join(self.tmp.name, "b.db")
        bill_store.save_bill("2025-12", 99.0, BILL, FINAL, path=other)
        self.assertEqual(bill_store.import_sqlite(data, other), 1)
        self.assertEqual(bill_store.list_totals(other)["Month"].tolist(), ["2025-12", "2026-01"])
        self.assertEqual(len(bill_store.load_lines("2026-01", other)), 2)

    def test_explicit_path_never_remote(self):
        os.environ["TURSO_DATABASE_URL"] = "libsql://example.turso.io"
        try:
            self.assertTrue(bill_store.is_remote())
            self.assertFalse(bill_store.is_remote(self.db))
        finally:
            del os.environ["TURSO_DATABASE_URL"]


if __name__ == "__main__":
    unittest.main()
