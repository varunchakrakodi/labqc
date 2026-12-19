import sqlite3
from pathlib import Path

DB_PATH = Path.home() / "LabQC" / "qc.db"
DB_PATH.parent.mkdir(exist_ok=True)

db = sqlite3.connect(DB_PATH)
db.row_factory = sqlite3.Row

db.executescript("""
CREATE TABLE IF NOT EXISTS lots(
  id INTEGER PRIMARY KEY, test TEXT, make TEXT, lot_no TEXT, expiry TEXT,
  unit TEXT, prepared_by TEXT, notes TEXT, created TEXT);
CREATE TABLE IF NOT EXISTS levels(
  id INTEGER PRIMARY KEY, lot_id INTEGER, name TEXT, material TEXT,
  qc_lot TEXT, mean REAL, sd REAL);
CREATE TABLE IF NOT EXISTS baseline(
  id INTEGER PRIMARY KEY, level_id INTEGER, value REAL);
CREATE TABLE IF NOT EXISTS runs(
  id INTEGER PRIMARY KEY, run_key TEXT, lot_id INTEGER, level_id INTEGER,
  run_dt TEXT, operator TEXT, value REAL, comment TEXT);
CREATE TABLE IF NOT EXISTS audit(
  id INTEGER PRIMARY KEY, ts TEXT, user TEXT, action TEXT, entity TEXT,
  entity_id TEXT, lot_id INTEGER, details TEXT, prev_hash TEXT, hash TEXT);
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit
BEGIN SELECT RAISE(ABORT, 'Audit trail is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit
BEGIN SELECT RAISE(ABORT, 'Audit trail is append-only'); END;
""")


def ensure_column(table, col, decl):
    cols = [r["name"] for r in db.execute(f"PRAGMA table_info({table})")]
    if col not in cols:
        db.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")


ensure_column("lots", "tea_pct", "REAL")
ensure_column("lots", "rule_mode", "TEXT DEFAULT 'auto'")
ensure_column("levels", "ref_mean", "REAL")
ensure_column("runs", "deleted", "INTEGER DEFAULT 0")
ensure_column("runs", "deleted_reason", "TEXT")
ensure_column("runs", "deleted_by", "TEXT")
db.commit()


def q(sql, args=(), commit=True):
    cur = db.execute(sql, args)
    if commit:
        db.commit()
    return cur
