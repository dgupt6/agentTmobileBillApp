# Storage for historical T-Mobile bills (one row per bill month, one row per line).
# Uses Turso (hosted SQLite, via libsql) when TURSO_DATABASE_URL is set, else a local SQLite file.
# Developer :  Devraj Gupta
import os
import sqlite3
import tempfile
from contextlib import closing

import pandas as pd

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
    phone TEXT NOT NULL,
    line_type TEXT,
    plans REAL, equipment REAL, services REAL, one_time REAL, line_total REAL,
    individual_amount REAL,              -- final per person amount (after adjustments)
    PRIMARY KEY (month, phone)
);
"""
LINE_COLS = "month, phone, line_type, plans, equipment, services, one_time, line_total, individual_amount"


def _secret(name):
    """Env var first (tests, CLI), then Streamlit secrets."""
    if os.environ.get(name):
        return os.environ[name]
    try:
        import streamlit as st
        return st.secrets.get(name)
    except Exception:   # no Streamlit runtime or no secrets.toml
        return None


def turso_url():
    return _secret("TURSO_DATABASE_URL")


def is_remote(path=None):
    """True when bills go to Turso (no explicit local path given and a Turso URL is configured)."""
    return path is None and bool(turso_url())


def _connect(path=None):
    if is_remote(path):
        import libsql   # only needed for Turso
        conn = libsql.connect(turso_url(), auth_token=_secret("TURSO_AUTH_TOKEN") or "")
    else:
        conn = sqlite3.connect(path or DB_PATH)
    conn.executescript(SCHEMA)
    conn.commit()
    return conn


def _frame(conn, sql, params=()):
    cur = conn.execute(sql, params)
    return pd.DataFrame(cur.fetchall(), columns=[d[0] for d in cur.description])


def _delete(conn, month):
    # Delete lines explicitly instead of relying on PRAGMA foreign_keys / ON DELETE CASCADE,
    # which is per connection and not guaranteed over a remote Turso connection.
    conn.execute("DELETE FROM bill_lines WHERE month = ?", (month,))
    conn.execute("DELETE FROM bills WHERE month = ?", (month,))


def save_bill(month, total, bill_df, final_df, path=None):
    """Insert or replace the bill for `month`. bill_df = extracted table, final_df = per person amounts."""
    individual = dict(zip(final_df["Person"], final_df["Individual amount"]))
    rows = [(month, r["Phone Number"], r["Line Type"], float(r["Plans"]), float(r["Equipment"]),
             float(r["Services"]), float(r["One-time"]), float(r["Total"]),
             None if individual.get(r["Phone Number"]) is None else float(individual[r["Phone Number"]]))
            for _, r in bill_df.iterrows()]
    with closing(_connect(path)) as conn, conn:
        _delete(conn, month)
        conn.execute("INSERT INTO bills (month, total) VALUES (?, ?)", (month, float(total)))
        conn.executemany(f"INSERT INTO bill_lines ({LINE_COLS}) VALUES (?,?,?,?,?,?,?,?,?)", rows)


def month_exists(month, path=None):
    with closing(_connect(path)) as conn:
        return conn.execute("SELECT 1 FROM bills WHERE month = ?", (month,)).fetchone() is not None


def list_totals(path=None):
    with closing(_connect(path)) as conn:
        return _frame(conn, "SELECT month AS Month, total AS Total FROM bills ORDER BY month")


def load_lines(month, path=None):
    with closing(_connect(path)) as conn:
        return _frame(
            conn,
            "SELECT phone AS 'Phone Number', line_type AS 'Line Type', plans AS Plans, "
            "equipment AS Equipment, services AS Services, one_time AS 'One-time', "
            "line_total AS Total, individual_amount AS 'Individual amount' "
            "FROM bill_lines WHERE month = ? ORDER BY rowid", (month,))


def per_line_history(path=None):
    """Wide table: one row per month, one column per phone, values = line total."""
    with closing(_connect(path)) as conn:
        df = _frame(conn, "SELECT month, phone, line_total FROM bill_lines")
    if df.empty:
        return df
    return df.pivot_table(index="month", columns="phone", values="line_total", aggfunc="sum").sort_index()


def delete_month(month, path=None):
    with closing(_connect(path)) as conn, conn:
        _delete(conn, month)


# ---------------------------------------------------------------- backup / restore / migration
def export_sqlite(path=None):
    """Return the whole history as the bytes of a standalone SQLite .db file (works for Turso too)."""
    with closing(_connect(path)) as src:
        bills = src.execute("SELECT month, total, saved_at FROM bills").fetchall()
        lines = src.execute(f"SELECT {LINE_COLS} FROM bill_lines ORDER BY rowid").fetchall()
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "bill_history.db")
        with closing(sqlite3.connect(out)) as dst, dst:
            dst.executescript(SCHEMA)
            dst.executemany("INSERT INTO bills (month, total, saved_at) VALUES (?,?,?)", bills)
            dst.executemany(f"INSERT INTO bill_lines ({LINE_COLS}) VALUES (?,?,?,?,?,?,?,?,?)", lines)
        with open(out, "rb") as file:
            return file.read()


def import_sqlite(source, path=None):
    """Copy every month from a SQLite .db (file path or bytes) into the current store.
    Months already present are replaced; other months are kept. Returns the number of months copied."""
    with tempfile.TemporaryDirectory() as tmp:
        if isinstance(source, (bytes, bytearray)):
            src_path = os.path.join(tmp, "upload.db")
            with open(src_path, "wb") as file:
                file.write(source)
        else:
            src_path = source
        with closing(sqlite3.connect(src_path)) as src:
            bills = src.execute("SELECT month, total, saved_at FROM bills").fetchall()
            lines = src.execute(f"SELECT {LINE_COLS} FROM bill_lines ORDER BY rowid").fetchall()
    with closing(_connect(path)) as conn, conn:
        for month, _, _ in bills:
            _delete(conn, month)
        conn.executemany("INSERT INTO bills (month, total, saved_at) VALUES (?,?,?)", bills)
        conn.executemany(f"INSERT INTO bill_lines ({LINE_COLS}) VALUES (?,?,?,?,?,?,?,?,?)", lines)
    return len(bills)


if __name__ == "__main__":
    # One-off migration: python -m tmobile_bill_agent.bill_store [local.db]
    # Copies a local SQLite history into Turso (needs TURSO_DATABASE_URL / TURSO_AUTH_TOKEN).
    import sys
    if not turso_url():
        sys.exit("Set TURSO_DATABASE_URL and TURSO_AUTH_TOKEN (env or .streamlit/secrets.toml) first.")
    src = sys.argv[1] if len(sys.argv) > 1 else DB_PATH
    print(f"Copied {import_sqlite(src)} month(s) from {src} to Turso.")
