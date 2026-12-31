# Run: python -m unittest discover tests
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from unittest import mock

import pandas as pd

from tmobile_bill_agent import bill_store, pii
from tmobile_bill_agent.bill_config import parse_config

BILL = pd.DataFrame([
    {"Phone Number": "Account", "Line Type": "Account", "Plans": 30.0, "Equipment": 0.0,
     "Services": 0.0, "One-time": 0.0, "Total": 30.0},
    {"Phone Number": "(111) 222-3333", "Line Type": "Voice", "Plans": 10.0, "Equipment": 5.0,
     "Services": 0.0, "One-time": 0.0, "Total": 15.0},
    {"Phone Number": "(444) 555-6666", "Line Type": "Wearable", "Plans": 10.0, "Equipment": 0.0,
     "Services": 0.0, "One-time": 0.0, "Total": 10.0},
])
FINAL = pd.DataFrame({"Person": ["Alice", "Bob"], "Individual amount": [35.0, 20.0]})
CONFIG = parse_config({"billing": {"owner_name": "Alice", "members": [
    {"name": "Alice", "lines": [{"phone": "1112223333", "label": "Alice cell"}]},
    {"name": "Bob", "lines": [{"phone": "4445556666", "label": "Bob watch"}]}]}})
KEY = {"PII_TOKEN_KEY": "test-key", "TURSO_DATABASE_URL": ""}
NO_KEY = {"PII_TOKEN_KEY": "", "TURSO_DATABASE_URL": ""}


def raw_values(db, sql):
    with closing(sqlite3.connect(db)) as conn:
        return [r[0] for r in conn.execute(sql).fetchall()]


class TmpDb(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "a.db")

    def tearDown(self):
        self.tmp.cleanup()


@mock.patch.dict(os.environ, KEY)
class TokenizedStoreTest(TmpDb):
    def test_no_plain_phones_or_names_in_db(self):
        bill_store.save_bill("2026-01", 55.0, BILL, FINAL, path=self.db)
        phones = raw_values(self.db, "SELECT phone FROM bill_lines")
        people = raw_values(self.db, "SELECT person FROM bill_people")
        self.assertEqual(phones[0], "Account")
        self.assertTrue(all(p.startswith("ph_") for p in phones[1:]))
        self.assertTrue(all(p.startswith("pn_") for p in people))
        with open(self.db, "rb") as file:
            raw = file.read()
        for secret in (b"222-3333", b"1112223333", b"Alice", b"Bob"):
            self.assertNotIn(secret, raw)
        self.assertEqual(raw_values(self.db, "SELECT phone_last4 FROM bill_lines"), [None, "3333", "6666"])

    def test_tokens_are_stable_and_keyed(self):
        a = pii.protect_phone("(111) 222-3333")[0]
        self.assertEqual(a, pii.protect_phone("+1 111-222-3333")[0])   # normalized first
        self.assertNotEqual(a, pii.protect_phone("(111) 222-3333", key="other")[0])
        self.assertEqual(pii.protect_person(" alice "), pii.protect_person("Alice"))

    def test_display_uses_config_then_last4(self):
        bill_store.save_bill("2026-01", 55.0, BILL, FINAL, path=self.db)
        names = pii.display_names(CONFIG)
        lines = bill_store.load_lines("2026-01", self.db)
        shown = [pii.show(p, names, l4) for p, l4 in zip(lines["Phone Number"], lines["Last 4"])]
        self.assertEqual(shown, ["Account", "Alice cell (111) 222-3333", "Bob watch (444) 555-6666"])
        people = bill_store.load_people("2026-01", self.db)
        self.assertEqual([pii.show(p, names) for p in people["Person"]], ["Alice", "Bob"])
        self.assertEqual(people["Individual amount"].tolist(), [35.0, 20.0])
        # a line no longer in the config is masked, not shown as a raw token
        self.assertEqual(pii.show(lines["Phone Number"][2], pii.display_names(None), "6666"), "•••-6666")

    def test_per_line_history_relabels(self):
        bill_store.save_bill("2026-01", 55.0, BILL, FINAL, path=self.db)
        names = pii.display_names(CONFIG)
        wide = bill_store.per_line_history(label=lambda p, l4: pii.show(p, names, l4), path=self.db)
        self.assertIn("Alice cell (111) 222-3333", wide.columns)

    def test_tokenize_existing_upgrades_old_db(self):
        # an old database: no phone_last4 column, no bill_people table, plain phones
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.executescript("""
                CREATE TABLE bills (month TEXT PRIMARY KEY, total REAL NOT NULL,
                                    saved_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
                CREATE TABLE bill_lines (month TEXT NOT NULL, phone TEXT NOT NULL, line_type TEXT,
                    plans REAL, equipment REAL, services REAL, one_time REAL, line_total REAL,
                    individual_amount REAL, PRIMARY KEY (month, phone));
                INSERT INTO bills (month, total) VALUES ('2025-12', 25);
                INSERT INTO bill_lines VALUES ('2025-12', 'Account', 'Account', 10, 0, 0, 0, 10, NULL);
                INSERT INTO bill_lines VALUES ('2025-12', '(111) 222-3333', 'Voice', 15, 0, 0, 0, 15, NULL);
            """)
        bill_store._ready.discard(self.db)
        self.assertEqual(bill_store.tokenize_existing(self.db), 1)
        self.assertEqual(bill_store.tokenize_existing(self.db), 0)   # idempotent
        phones = raw_values(self.db, "SELECT phone FROM bill_lines ORDER BY rowid")
        self.assertEqual(phones, ["Account", pii.protect_phone("(111) 222-3333")[0]])

    def test_import_tokenizes_plain_backup(self):
        with mock.patch.dict(os.environ, NO_KEY):
            plain = os.path.join(self.tmp.name, "plain.db")
            bill_store.save_bill("2026-01", 55.0, BILL, FINAL, path=plain)
            self.assertIn("(111) 222-3333", raw_values(plain, "SELECT phone FROM bill_lines"))
        self.assertEqual(bill_store.import_sqlite(plain, self.db), 1)
        self.assertNotIn("(111) 222-3333", raw_values(self.db, "SELECT phone FROM bill_lines"))
        self.assertEqual(len(bill_store.load_people("2026-01", self.db)), 2)


class StoreBasicsTest(TmpDb):
    @mock.patch.dict(os.environ, NO_KEY)
    def test_save_load_replace_delete_without_key(self):
        bill_store.save_bill("2026-01", 25.0, BILL, FINAL, path=self.db)
        bill_store.save_bill("2026-02", 30.0, BILL, FINAL, path=self.db)
        bill_store.save_bill("2026-01", 26.0, BILL, FINAL, path=self.db)   # replace
        self.assertEqual(bill_store.list_totals(self.db)["Total"].tolist(), [26.0, 30.0])
        lines = bill_store.load_lines("2026-01", self.db)
        self.assertEqual(lines["Phone Number"].tolist(), ["Account", "(111) 222-3333", "(444) 555-6666"])
        self.assertEqual(bill_store.per_line_history(path=self.db).shape, (2, 3))
        bill_store.delete_month("2026-01", self.db)
        self.assertFalse(bill_store.month_exists("2026-01", self.db))
        self.assertTrue(bill_store.load_lines("2026-01", self.db).empty)
        self.assertTrue(bill_store.load_people("2026-01", self.db).empty)

    @mock.patch.dict(os.environ, KEY)
    def test_export_import_roundtrip(self):
        bill_store.save_bill("2026-01", 25.0, BILL, FINAL, path=self.db)
        data = bill_store.export_sqlite(self.db)
        other = os.path.join(self.tmp.name, "b.db")
        bill_store.save_bill("2025-12", 99.0, BILL, FINAL, path=other)
        self.assertEqual(bill_store.import_sqlite(data, other), 1)
        self.assertEqual(bill_store.list_totals(other)["Month"].tolist(), ["2025-12", "2026-01"])
        self.assertEqual(bill_store.load_lines("2026-01", other)["Phone Number"].tolist(),
                         bill_store.load_lines("2026-01", self.db)["Phone Number"].tolist())

    def test_explicit_path_never_remote(self):
        with mock.patch.dict(os.environ, {"TURSO_DATABASE_URL": "libsql://example.turso.io"}):
            self.assertTrue(bill_store.is_remote())
            self.assertFalse(bill_store.is_remote(self.db))


if __name__ == "__main__":
    unittest.main()
