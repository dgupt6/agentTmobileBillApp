# Storage for historical T-Mobile bills: one row per bill month, per line and per person.
# Uses Turso (hosted SQLite, via libsql) when TURSO_DATABASE_URL is set, else a local SQLite file.
# Phone numbers and names are tokenized (see pii.py) when PII_TOKEN_KEY is set.
# Developer :  Devraj Gupta
import os
import sqlite3
import tempfile
from contextlib import closing

import pandas as pd

from tmobile_bill_agent import pii
from tmobile_bill_agent.pii import get_secret

DB_PATH = os.environ.get("BILL_DB_PATH", "bill_history.db")
MIN_MONTHS_FOR_CHART = 3

SCHEMA = """
CREATE TABLE IF NOT EXISTS bills (
    month TEXT PRIMARY KEY,              -- 'YYYY-MM'
    total REAL NOT NULL,
    saved_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS bill_lines (
    month TEXT NOT NULL REFERENCES bills(month) ON DELETE CASCADE,
    phone TEXT NOT NULL,                 -- token 'ph_...' (or plain phone without PII_TOKEN_KEY)
    line_type TEXT,
    plans REAL, equipment REAL, services REAL, one_time REAL, line_total REAL,
    individual_amount REAL,              -- unused (legacy); per person amounts are in bill_people
    phone_last4 TEXT,                    -- to recognise a line that is no longer in the config
    PRIMARY KEY (month, phone)
);
CREATE TABLE IF NOT EXISTS bill_people (
    month TEXT NOT NULL REFERENCES bills(month) ON DELETE CASCADE,
    person TEXT NOT NULL,                -- token 'pn_...' (or plain name without PII_TOKEN_KEY)
    individual_amount REAL,              -- final amount the person pays (after adjustments)
    PRIMARY KEY (month, person)
);
"""
LINE_COLS = ["month", "phone", "phone_last4", "line_type", "plans", "equipment", "services",
             "one_time", "line_total"]
PEOPLE_COLS = ["month", "person", "individual_amount"]
_ready = set()   # databases whose schema has been created/upgraded in this process


def turso_url():
    return get_secret("TURSO_DATABASE_URL")


def is_remote(path=None):
    """True when bills go to Turso (no explicit local path given and a Turso URL is configured)."""
    return path is None and bool(turso_url())


def _connect(path=None):
    if is_remote(path):
        import libsql   # only needed for Turso
        target = turso_url()
        conn = libsql.connect(target, auth_token=get_secret("TURSO_AUTH_TOKEN") or "")
    else:
        target = path or DB_PATH
        conn = sqlite3.connect(target)
    if target not in _ready:
        conn.executescript(SCHEMA)
        cols = [r[1] for r in conn.execute("PRAGMA table_info(bill_lines)").fetchall()]
        if "phone_last4" not in cols:   # databases created before tokenization
            conn.execute("ALTER TABLE bill_lines ADD COLUMN phone_last4 TEXT")
        conn.commit()
        _ready.add(target)
    return conn


def _frame(conn, sql, params=()):
    cur = conn.execute(sql, params)
    return pd.DataFrame(cur.fetchall(), columns=[d[0] for d in cur.description])


def _insert(conn, table, cols, rows):
    if rows:
        conn.executemany(f"INSERT INTO {table} ({', '.join(cols)}) VALUES "
                         f"({', '.join('?' * len(cols))})", rows)


def _delete(conn, month):
    # Delete child rows explicitly instead of relying on PRAGMA foreign_keys / ON DELETE CASCADE,
    # which is per connection and not guaranteed over a remote Turso connection.
    conn.execute("DELETE FROM bill_lines WHERE month = ?", (month,))
    conn.execute("DELETE FROM bill_people WHERE month = ?", (month,))
    conn.execute("DELETE FROM bills WHERE month = ?", (month,))


def _num(value):
    return None if value is None or pd.isna(value) else float(value)


def save_bill(month, total, bill_df, final_df, path=None):
    """Insert or replace the bill for `month`.
    bill_df = extracted per line table, final_df = per person amounts (Person, Individual amount)."""
    lines = []
    for _, r in bill_df.iterrows():
        phone, last4 = pii.protect_phone(r["Phone Number"])
        lines.append((month, phone, last4, r["Line Type"], _num(r["Plans"]), _num(r["Equipment"]),
                      _num(r["Services"]), _num(r["One-time"]), _num(r["Total"])))
    people = [(month, pii.protect_person(p), _num(a))
              for p, a in zip(final_df["Person"], final_df["Individual amount"])]
    with closing(_connect(path)) as conn, conn:
        _delete(conn, month)
        conn.execute("INSERT INTO bills (month, total) VALUES (?, ?)", (month, float(total)))
        _insert(conn, "bill_lines", LINE_COLS, lines)
        _insert(conn, "bill_people", PEOPLE_COLS, people)


def month_exists(month, path=None):
    with closing(_connect(path)) as conn:
        return conn.execute("SELECT 1 FROM bills WHERE month = ?", (month,)).fetchone() is not None


def list_totals(path=None):
    with closing(_connect(path)) as conn:
        return _frame(conn, "SELECT month AS Month, total AS Total FROM bills ORDER BY month")


def load_lines(month, path=None):
    """Per line amounts. 'Phone Number' is the stored value (token); 'Last 4' helps label it."""
    with closing(_connect(path)) as conn:
        return _frame(
            conn,
            "SELECT phone AS 'Phone Number', phone_last4 AS 'Last 4', line_type AS 'Line Type', "
            "plans AS Plans, equipment AS Equipment, services AS Services, one_time AS 'One-time', "
            "line_total AS Total FROM bill_lines WHERE month = ? ORDER BY rowid", (month,))


def load_people(month, path=None):
    """Per person amounts. 'Person' is the stored value (token)."""
    with closing(_connect(path)) as conn:
        return _frame(conn, "SELECT person AS Person, individual_amount AS 'Individual amount' "
                            "FROM bill_people WHERE month = ? ORDER BY rowid", (month,))


def per_line_history(label=None, path=None):
    """Wide table: one row per month, one column per line, values = line total.
    label(stored_phone, last4) -> column name; defaults to the stored value."""
    with closing(_connect(path)) as conn:
        df = _frame(conn, "SELECT month, phone, phone_last4, line_total FROM bill_lines")
    if df.empty:
        return df
    if label:
        df["phone"] = [label(p, l4) for p, l4 in zip(df["phone"], df["phone_last4"])]
    return df.pivot_table(index="month", columns="phone", values="line_total", aggfunc="sum").sort_index()


def delete_month(month, path=None):
    with closing(_connect(path)) as conn, conn:
        _delete(conn, month)


# ---------------------------------------------------------------- tokenizing existing rows
def tokenize_existing(path=None):
    """Replace plain phone numbers and names already in the DB with tokens (needs PII_TOKEN_KEY).
    Safe to run again: rows that are already tokens are skipped. Returns rows changed."""
    if not pii.enabled():
        raise RuntimeError(f"Set {pii.KEY_NAME} first.")
    changed = 0
    with closing(_connect(path)) as conn, conn:
        for month, phone in conn.execute("SELECT month, phone FROM bill_lines").fetchall():
            token, last4 = pii.protect_phone(phone)
            if token != phone:
                conn.execute("UPDATE bill_lines SET phone = ?, phone_last4 = ? "
                             "WHERE month = ? AND phone = ?", (token, last4, month, phone))
                changed += 1
        for month, person in conn.execute("SELECT month, person FROM bill_people").fetchall():
            token = pii.protect_person(person)
            if token != person:
                conn.execute("UPDATE bill_people SET person = ? WHERE month = ? AND person = ?",
                             (token, month, person))
                changed += 1
    return changed


# ---------------------------------------------------------------- backup / restore / migration
def _read_all(conn):
    """bills, lines, people rows from any version of the schema (older backups lack columns)."""
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    bills = conn.execute("SELECT month, total, saved_at FROM bills").fetchall()
    line_cols = [r[1] for r in conn.execute("PRAGMA table_info(bill_lines)").fetchall()]
    select = ", ".join(c if c in line_cols else "NULL" for c in LINE_COLS)
    lines = conn.execute(f"SELECT {select} FROM bill_lines ORDER BY rowid").fetchall()
    people = (conn.execute(f"SELECT {', '.join(PEOPLE_COLS)} FROM bill_people ORDER BY rowid").fetchall()
              if "bill_people" in tables else [])
    return bills, lines, people


def export_sqlite(path=None):
    """Return the whole history as the bytes of a standalone SQLite .db file (works for Turso too).
    Tokens stay tokens, so the backup holds no plain phone numbers or names."""
    with closing(_connect(path)) as src:
        bills, lines, people = _read_all(src)
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "bill_history.db")
        with closing(sqlite3.connect(out)) as dst, dst:
            dst.executescript(SCHEMA)
            _insert(dst, "bills", ["month", "total", "saved_at"], bills)
            _insert(dst, "bill_lines", LINE_COLS, lines)
            _insert(dst, "bill_people", PEOPLE_COLS, people)
        with open(out, "rb") as file:
            return file.read()


def import_sqlite(source, path=None):
    """Copy every month from a SQLite .db (file path or bytes) into the current store,
    tokenizing plain phones/names on the way in (when PII_TOKEN_KEY is set).
    Months already present are replaced; other months are kept. Returns the number of months copied."""
    with tempfile.TemporaryDirectory() as tmp:
        if isinstance(source, (bytes, bytearray)):
            src_path = os.path.join(tmp, "upload.db")
            with open(src_path, "wb") as file:
                file.write(source)
        else:
            src_path = source
        with closing(sqlite3.connect(src_path)) as src:
            bills, lines, people = _read_all(src)
    protected_lines = []
    for month, phone, last4, *rest in lines:
        token, new_last4 = pii.protect_phone(phone)
        protected_lines.append((month, token, last4 or new_last4, *rest))
    people = [(month, pii.protect_person(person), amount) for month, person, amount in people]
    with closing(_connect(path)) as conn, conn:
        for month, _, _ in bills:
            _delete(conn, month)
        _insert(conn, "bills", ["month", "total", "saved_at"], bills)
        _insert(conn, "bill_lines", LINE_COLS, protected_lines)
        _insert(conn, "bill_people", PEOPLE_COLS, people)
    return len(bills)


if __name__ == "__main__":
    # python -m tmobile_bill_agent.bill_store import [local.db]  -> copy a local history into Turso
    # python -m tmobile_bill_agent.bill_store tokenize           -> tokenize rows already stored
    import sys
    args = sys.argv[1:]
    command = args.pop(0) if args and args[0] in ("import", "tokenize") else "import"
    where = "Turso" if is_remote() else DB_PATH
    if command == "tokenize":
        try:
            print(f"Tokenized {tokenize_existing()} row(s) in {where}.")
        except RuntimeError as exc:
            sys.exit(str(exc))
    else:
        if not is_remote():
            sys.exit("Set TURSO_DATABASE_URL and TURSO_AUTH_TOKEN (env or .streamlit/secrets.toml) first.")
        src = args[0] if args else DB_PATH
        print(f"Copied {import_sqlite(src)} month(s) from {src} to Turso.")
