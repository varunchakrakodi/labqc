import numpy as np

FULL = {"1-2s", "1-3s", "2-2s", "R-4s", "4-1s", "10x"}
REJECT_RULES = {"1-3s", "2-2s", "R-4s", "4-1s", "8x", "10x"}
RULE_ORDER = ["1-2s", "1-3s", "2-2s", "R-4s", "4-1s", "8x", "10x"]


def rules_str(rules):
    return ", ".join(r for r in RULE_ORDER if r in rules)


def evaluate(rows, rules_by_level=None):
    """Adds z, flags, status to each row. rules_by_level: {level_id: set(rules)}."""
    rules_by_level = rules_by_level or {}
    rs = lambda r: rules_by_level.get(r["level_id"], FULL)
    by_level, by_run = {}, {}
    for r in rows:
        r["z"] = (r["value"] - r["mean"]) / r["sd"] if r["sd"] else 0.0
        r["flags"] = set()
        by_level.setdefault(r["level_id"], []).append(r)
        by_run.setdefault(r["run_key"], []).append(r)

    for pts in by_level.values():
        for i, p in enumerate(pts):
            z, active = p["z"], rs(p)
            if abs(z) > 3 and "1-3s" in active:
                p["flags"].add("1-3s")
            elif abs(z) > 2 and "1-2s" in active:
                p["flags"].add("1-2s")
            if "2-2s" in active and i >= 1:
                a = pts[i - 1]["z"]
                if (a > 2 and z > 2) or (a < -2 and z < -2):
                    p["flags"].add("2-2s")
            if "4-1s" in active and i >= 3:
                w = [x["z"] for x in pts[i - 3:i + 1]]
                if all(x > 1 for x in w) or all(x < -1 for x in w):
                    p["flags"].add("4-1s")
            for k in (8, 10):
                if f"{k}x" in active and i >= k - 1:
                    w = [x["z"] for x in pts[i - k + 1:i + 1]]
                    if all(x > 0 for x in w) or all(x < 0 for x in w):
                        p["flags"].add(f"{k}x")

    for grp in by_run.values():
        if len(grp) < 2:
            continue
        hi = [g for g in grp if g["z"] > 2 and "2-2s" in rs(g)]
        lo = [g for g in grp if g["z"] < -2 and "2-2s" in rs(g)]
        if len(hi) >= 2:
            for g in hi: g["flags"].add("2-2s")
        if len(lo) >= 2:
            for g in lo: g["flags"].add("2-2s")
        mx, mn = max(grp, key=lambda g: g["z"]), min(grp, key=lambda g: g["z"])
        if (mx["z"] > 2 and mn["z"] < -2 and mx["z"] - mn["z"] > 4
                and "R-4s" in rs(mx) and "R-4s" in rs(mn)):
            mx["flags"].add("R-4s"); mn["flags"].add("R-4s")

    for r in rows:
        r["status"] = ("REJECT" if r["flags"] & REJECT_RULES
                       else "WARNING" if r["flags"] else "OK")
    return rows


def insights(level, pts):
    n = len(pts)
    if n == 0:
        return ["No QC runs recorded for this level yet."]
    out = []
    v = np.array([p["value"] for p in pts]); z = np.array([p["z"] for p in pts])
    mean, sd = level["mean"], level["sd"]
    om = v.mean()
    osd = v.std(ddof=1) if n > 1 else float("nan")
    cv = osd / om * 100 if n > 1 and om else float("nan")
    bias = (om - mean) / mean * 100 if mean else float("nan")
    out.append(f"Runs: {n}. Observed mean {om:.3f}, SD {osd:.3f}, CV {cv:.2f}%. "
               f"Target mean {mean:.3f}, SD {sd:.3f}.")
    out.append(f"Shift from target mean: {bias:+.2f}%. Mean z-score: {z.mean():+.2f}.")
    if n > 1 and sd:
        ratio = osd / sd
        msg = f"Observed SD / target SD = {ratio:.2f}."
        if ratio > 1.5: msg += " Imprecision is clearly higher than baseline (random error)."
        elif ratio < 0.5: msg += " Much tighter than baseline; consider re-estimating the target SD."
        out.append(msg)
    cnt = {}
    for p in pts:
        for f in p["flags"]:
            cnt[f] = cnt.get(f, 0) + 1
    rej = sum(p["status"] == "REJECT" for p in pts)
    warn = sum(p["status"] == "WARNING" for p in pts)
    out.append(f"Rejections: {rej}, warnings only: {warn}, in control: {n - rej - warn}. "
               + ("Rule counts: " + ", ".join(f"{k}={c}" for k, c in sorted(cnt.items()))
                  if cnt else "No rule violations."))
    if cnt.get("1-3s", 0) + cnt.get("R-4s", 0):
        out.append("1-3s/R-4s violations point to random error (pipetting, bubbles, unstable reagent, mixing).")
    if cnt.get("2-2s", 0) + cnt.get("4-1s", 0) + cnt.get("8x", 0) + cnt.get("10x", 0):
        out.append("2-2s/4-1s/8x/10x violations point to systematic error (calibration drift, reagent or QC deterioration, instrument shift).")
    if n >= 5:
        r5 = z[-5:].mean()
        out.append(f"Recent trend: last 5 runs average z = {r5:+.2f} "
                   f"({'upward' if r5 > 0 else 'downward'} shift)." if abs(r5) > 1
                   else f"Last 5 runs are centred near the mean (average z = {r5:+.2f}).")
    last = pts[-1]
    out.append(f"Latest run ({last['run_dt'].replace('T', ' ')}): z = {last['z']:+.2f}, status {last['status']}"
               + (f" [{', '.join(sorted(last['flags']))}]" if last["flags"] else "") + ".")
    return out
