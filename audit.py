import hashlib
import json
from datetime import datetime
from database import db

USER = {"name": "unknown"}


def set_user(name):
    USER["name"] = name


def _hash(prev, ts, user, action, entity, eid, lot_id, details):
    s = "|".join([prev, ts, user, action, entity, str(eid), str(lot_id), details])
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def log(action, entity, entity_id="", details=None, lot_id=None):
    """Append a hash-chained entry and commit. Also commits any pending writes (commit=False)."""
    last = db.execute("SELECT hash FROM audit ORDER BY id DESC LIMIT 1").fetchone()
    prev = last["hash"] if last else "GENESIS"
    ts = datetime.now().isoformat(timespec="seconds")
    d = json.dumps(details or {}, sort_keys=True, default=str)
    h = _hash(prev, ts, USER["name"], action, entity, entity_id, lot_id, d)
    db.execute("INSERT INTO audit(ts,user,action,entity,entity_id,lot_id,details,prev_hash,hash)"
               " VALUES(?,?,?,?,?,?,?,?,?)",
               (ts, USER["name"], action, entity, str(entity_id), lot_id, d, prev, h))
    db.commit()


def verify():
    """Recompute the whole chain. Returns (ok, first_bad_id)."""
    prev = "GENESIS"
    for r in db.execute("SELECT * FROM audit ORDER BY id"):
        calc = _hash(prev, r["ts"], r["user"], r["action"], r["entity"],
                     r["entity_id"], r["lot_id"], r["details"])
        if r["prev_hash"] != prev or r["hash"] != calc:
            return False, r["id"]
        prev = r["hash"]
    return True, None


def fetch(limit=500, lot_id=None):
    sql = "SELECT * FROM audit "
    args = []
    if lot_id is not None:
        sql += "WHERE lot_id=? "
        args.append(lot_id)
    sql += "ORDER BY id DESC LIMIT ?"
    args.append(limit)
    return [dict(r) for r in db.execute(sql, args)]
