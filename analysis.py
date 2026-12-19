from database import q
from westgard import evaluate, FULL
from sigma import sigma_metrics, recommend


def load_rows(lot_id, include_deleted=False):
    sql = """SELECT r.id, r.run_key, r.level_id, r.run_dt, r.operator, r.value, r.comment,
                    r.deleted, l.name AS level, l.mean, l.sd
             FROM runs r JOIN levels l ON l.id=r.level_id
             WHERE r.lot_id=? """
    if not include_deleted:
        sql += "AND COALESCE(r.deleted,0)=0 "
    sql += "ORDER BY r.run_dt, r.id"
    return [dict(r) for r in q(sql, (lot_id,))]


def analyse_lot(lot_id):
    lot = dict(q("SELECT * FROM lots WHERE id=?", (lot_id,)).fetchone())
    levels = [dict(r) for r in q("SELECT * FROM levels WHERE lot_id=? ORDER BY id", (lot_id,))]
    rows = load_rows(lot_id)
    metrics, recs, rules = {}, {}, {}
    auto = (lot.get("rule_mode") or "auto") == "auto"
    for lv in levels:
        vals = [r["value"] for r in rows if r["level_id"] == lv["id"]]
        m = sigma_metrics(lv, vals, lot.get("tea_pct"))
        rec = recommend(m["sigma"] if m else None)
        metrics[lv["id"]], recs[lv["id"]] = m, rec
        rules[lv["id"]] = rec["rules"] if (auto and m) else set(FULL)
    evaluate(rows, rules)
    return dict(lot=lot, levels=levels, rows=rows, metrics=metrics, recs=recs, rules=rules)
