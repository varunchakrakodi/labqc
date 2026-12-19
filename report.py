import io
from datetime import datetime
from matplotlib.figure import Figure
from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (SimpleDocTemplate, Paragraph, Spacer, Table,
                                TableStyle, Image, PageBreak)
import audit
from database import q
from analysis import analyse_lot
from westgard import insights, rules_str
from sigma import sigma_lines, classify
from charts import draw_lj, draw_nmedx, status_color


def _img(fig, w_mm, ratio):
    buf = io.BytesIO(); fig.savefig(buf, format="png", dpi=150); buf.seek(0)
    return Image(buf, width=w_mm * mm, height=w_mm * mm * ratio)


def export_pdf(path, lot_id, last_n=0):
    res = analyse_lot(lot_id)
    lot, rows = res["lot"], res["rows"]
    st = getSampleStyleSheet()
    small = ParagraphStyle("small", parent=st["Normal"], fontSize=7, leading=8)
    doc = SimpleDocTemplate(path, pagesize=A4, leftMargin=15*mm, rightMargin=15*mm,
                            topMargin=15*mm, bottomMargin=15*mm)
    ok, bad = audit.verify()
    el = [Paragraph("Quantitative QC Report", st["Title"]),
          Paragraph(f"Generated {datetime.now():%Y-%m-%d %H:%M} by {audit.USER['name']}. "
                    f"Audit chain integrity: {'VERIFIED' if ok else f'BROKEN at entry {bad}'}.",
                    st["Normal"]), Spacer(1, 6)]
    info = [["Test", lot["test"]], ["Make", lot["make"]], ["Reagent lot", lot["lot_no"]],
            ["Expiry", lot["expiry"]], ["Unit", lot["unit"]], ["TEa (%)", lot.get("tea_pct") or "not set"],
            ["Rule mode", "Auto (sigma-based)" if (lot.get("rule_mode") or "auto") == "auto" else "Standard multirule"],
            ["Set up by", lot["prepared_by"]], ["Notes", lot["notes"]]]
    t = Table(info, colWidths=[40*mm, 130*mm])
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                           ("BACKGROUND", (0, 0), (0, -1), colors.whitesmoke)]))
    el += [t, Spacer(1, 8), Paragraph("Six Sigma summary", st["Heading2"])]

    data = [["Level", "n", "Bias %", "CV %", "Sigma", "Class", "Rules in force", "N/R"]]
    items = []
    for lv in res["levels"]:
        m, rec = res["metrics"][lv["id"]], res["recs"][lv["id"]]
        items.append((lv["name"], m))
        if m:
            data.append([lv["name"], m["n"], f"{m['bias']:.2f}", f"{m['cv']:.2f}", f"{m['sigma']:.2f}",
                         classify(m["sigma"]), rules_str(res["rules"][lv["id"]]), f"{rec['n']}/{rec['r']}"])
        else:
            data.append([lv["name"], "-", "-", "-", "-", "-", rules_str(res["rules"][lv["id"]]), "-"])
    tb = Table(data, repeatRows=1)
    tb.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.3, colors.grey),
                            ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey), ("FONTSIZE", (0, 0), (-1, -1), 8)]))
    el += [tb, Spacer(1, 6)]
    fig = Figure(figsize=(7, 4.2)); draw_nmedx(fig, items)
    el += [_img(fig, 140, 4.2 / 7), PageBreak()]

    for lv in res["levels"]:
        pts = [r for r in rows if r["level_id"] == lv["id"]]
        if last_n:
            pts = pts[-last_n:]
        el.append(Paragraph(f"{lv['name']} - {lv['material']} (QC lot {lv['qc_lot']})", st["Heading2"]))
        nb = q("SELECT COUNT(*) c FROM baseline WHERE level_id=?", (lv["id"],)).fetchone()["c"]
        el.append(Paragraph(f"Target mean {lv['mean']:.4f}, SD {lv['sd']:.4f} (baseline n = {nb}). "
                            f"Reference mean: {lv.get('ref_mean') or 'not set'}. "
                            f"Rules in force: {rules_str(res['rules'][lv['id']])}.", st["Normal"]))
        fig = Figure(figsize=(9, 3.8))
        draw_lj(fig, f"Levey-Jennings: {lot['test']} {lv['name']}", lv, pts)
        el.append(_img(fig, 175, 3.8 / 9))
        el.append(Paragraph("Insights", st["Heading3"]))
        for line in insights(lv, pts) + sigma_lines(res["metrics"][lv["id"]], res["recs"][lv["id"]]):
            el.append(Paragraph("&bull; " + line, st["Normal"]))
        el.append(Spacer(1, 6))
        d = [["Date/time", "Operator", "Value", "z", "Status", "Rules"]]
        for p in pts:
            d.append([p["run_dt"].replace("T", " "), p["operator"], f"{p['value']:.3f}",
                      f"{p['z']:+.2f}", p["status"], ", ".join(sorted(p["flags"]))])
        tb = Table(d, repeatRows=1, colWidths=[38*mm, 35*mm, 22*mm, 18*mm, 25*mm, 35*mm])
        style = [("GRID", (0, 0), (-1, -1), 0.3, colors.grey),
                 ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey), ("FONTSIZE", (0, 0), (-1, -1), 8)]
        for i, p in enumerate(pts, 1):
            if p["status"] != "OK":
                style.append(("TEXTCOLOR", (4, i), (4, i), colors.HexColor(status_color(p["status"]))))
        tb.setStyle(TableStyle(style))
        el += [tb, PageBreak()]

    el.append(Paragraph("Audit trail (latest 200 entries for this lot)", st["Heading2"]))
    a = [["Time", "User", "Action", "Entity", "Details"]]
    for r in audit.fetch(200, lot_id):
        a.append([r["ts"].replace("T", " "), Paragraph(r["user"], small), r["action"],
                  f"{r['entity']} {r['entity_id']}", Paragraph(r["details"][:220], small)])
    ta = Table(a, repeatRows=1, colWidths=[30*mm, 22*mm, 24*mm, 25*mm, 79*mm])
    ta.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.3, colors.grey), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                            ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey), ("FONTSIZE", (0, 0), (-1, -1), 7)]))
    el.append(ta)
    doc.build(el)
