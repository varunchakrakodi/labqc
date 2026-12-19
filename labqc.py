import sys, csv, uuid
from datetime import datetime
import numpy as np
from PySide6.QtCore import Qt, QDateTime, QDate
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QTabWidget, QVBoxLayout, QHBoxLayout, QFormLayout,
    QGroupBox, QLineEdit, QPushButton, QLabel, QComboBox, QTableWidget, QTableWidgetItem,
    QDateEdit, QDateTimeEdit, QPlainTextEdit, QTextEdit, QMessageBox, QFileDialog, QSpinBox,
    QAbstractItemView, QHeaderView, QInputDialog)
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg, NavigationToolbar2QT
from matplotlib.figure import Figure

import audit
from database import q, db
from analysis import analyse_lot
from westgard import insights, rules_str
from sigma import sigma_lines, classify
from charts import draw_lj, draw_nmedx, status_color
from report import export_pdf


def parse_numbers(text):
    return [float(t) for t in text.replace(",", " ").replace(";", " ").split()]


def fill_lot_combo(combo):
    cur = combo.currentData()
    combo.blockSignals(True); combo.clear()
    for r in q("SELECT * FROM lots ORDER BY test, lot_no"):
        combo.addItem(f"{r['test']} | {r['make']} | Lot {r['lot_no']}", r["id"])
    i = combo.findData(cur)
    if i >= 0: combo.setCurrentIndex(i)
    combo.blockSignals(False)


def make_table(headers):
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    t.setSelectionMode(QAbstractItemView.SingleSelection)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
    return t


def set_row(t, r, vals, color=None):
    for c, v in enumerate(vals):
        it = QTableWidgetItem(str(v))
        if color: it.setForeground(QColor(color))
        t.setItem(r, c, it)


def recompute_level(level_id):
    v = [r["value"] for r in q("SELECT value FROM baseline WHERE level_id=?", (level_id,))]
    if len(v) >= 2:
        q("UPDATE levels SET mean=?, sd=? WHERE id=?",
          (float(np.mean(v)), float(np.std(v, ddof=1)), level_id), commit=False)
        return float(np.mean(v)), float(np.std(v, ddof=1))


class SetupTab(QWidget):
    def __init__(self):
        super().__init__()
        self.f = {k: QLineEdit() for k in ("test", "make", "lot_no", "unit", "prepared_by", "notes", "tea")}
        self.f["tea"].setPlaceholderText("e.g. 10 (allowable total error, % of target)")
        self.expiry = QDateEdit(QDate.currentDate().addYears(1)); self.expiry.setCalendarPopup(True)
        self.mode = QComboBox(); self.mode.addItem("Auto (sigma-based rules)", "auto")
        self.mode.addItem("Standard multirule", "standard")
        form = QFormLayout()
        for lab, k in [("Test / analyte", "test"), ("Make / manufacturer", "make"), ("Reagent lot number", "lot_no")]:
            form.addRow(lab, self.f[k])
        form.addRow("Expiry date", self.expiry)
        for lab, k in [("Unit", "unit"), ("Person setting up", "prepared_by"),
                       ("TEa (%)", "tea"), ("Notes", "notes")]:
            form.addRow(lab, self.f[k])
        form.addRow("QC rule mode", self.mode)
        b = QPushButton("Add reagent lot"); b.clicked.connect(self.add_lot)
        form.addRow(b)
        g1 = QGroupBox("New reagent lot"); g1.setLayout(form)
        self.lots = make_table(["Test", "Make", "Lot", "Expiry", "TEa %", "Rule mode"])
        self.lots.itemSelectionChanged.connect(self.load_levels)
        b_set = QPushButton("Edit selected lot: TEa / rule mode"); b_set.clicked.connect(self.edit_settings)
        b_del = QPushButton("Delete selected lot (only if no runs)"); b_del.clicked.connect(self.del_lot)
        left = QVBoxLayout()
        for w in (g1, self.lots, b_set, b_del): left.addWidget(w)

        self.lv = {k: QLineEdit() for k in ("name", "material", "qc_lot", "mean", "sd", "ref")}
        self.base = QPlainTextEdit()
        self.base.setPlaceholderText("Repeated QC measurements: spaces, commas or new lines")
        lf = QFormLayout()
        lf.addRow("Level name (e.g. Level 1)", self.lv["name"])
        lf.addRow("QC material", self.lv["material"])
        lf.addRow("QC lot number", self.lv["qc_lot"])
        lf.addRow("Baseline replicates", self.base)
        lf.addRow("OR manual mean", self.lv["mean"])
        lf.addRow("OR manual SD", self.lv["sd"])
        lf.addRow("Peer/EQA/assigned mean (for bias)", self.lv["ref"])
        for text, fn in [("Add QC level", self.add_level),
                         ("Append replicates to selected level", self.append_base),
                         ("Set reference mean of selected level", self.set_ref),
                         ("Delete selected level (only if no runs)", self.del_level)]:
            bt = QPushButton(text); bt.clicked.connect(fn); lf.addRow(bt)
        g2 = QGroupBox("QC levels for selected lot"); g2.setLayout(lf)
        self.levels = make_table(["Level", "Material", "QC lot", "Mean", "SD", "Ref mean", "n"])
        right = QVBoxLayout(); right.addWidget(g2); right.addWidget(self.levels)
        lay = QHBoxLayout(); lay.addLayout(left); lay.addLayout(right)
        self.setLayout(lay)
        self.refresh()

    def sel_lot(self):
        r = self.lots.currentRow()
        return self.lots.item(r, 0).data(Qt.UserRole) if r >= 0 else None

    def sel_level(self):
        r = self.levels.currentRow()
        return self.levels.item(r, 0).data(Qt.UserRole) if r >= 0 else None

    def refresh(self):
        keep = self.sel_lot()
        self.lots.setRowCount(0)
        for r in q("SELECT * FROM lots ORDER BY test, lot_no"):
            i = self.lots.rowCount(); self.lots.insertRow(i)
            set_row(self.lots, i, [r["test"], r["make"], r["lot_no"], r["expiry"],
                                   r["tea_pct"] if r["tea_pct"] else "-", r["rule_mode"] or "auto"])
            self.lots.item(i, 0).setData(Qt.UserRole, r["id"])
            if r["id"] == keep: self.lots.selectRow(i)
        self.load_levels()

    def load_levels(self):
        self.levels.setRowCount(0)
        lid = self.sel_lot()
        if lid is None: return
        for r in q("SELECT * FROM levels WHERE lot_id=? ORDER BY id", (lid,)):
            n = q("SELECT COUNT(*) c FROM baseline WHERE level_id=?", (r["id"],)).fetchone()["c"]
            i = self.levels.rowCount(); self.levels.insertRow(i)
            set_row(self.levels, i, [r["name"], r["material"], r["qc_lot"], f"{r['mean']:.4f}",
                                     f"{r['sd']:.4f}", f"{r['ref_mean']:.4f}" if r["ref_mean"] else "-", n])
            self.levels.item(i, 0).setData(Qt.UserRole, r["id"])

    def add_lot(self):
        v = {k: w.text().strip() for k, w in self.f.items()}
        if not v["test"] or not v["lot_no"]:
            return QMessageBox.warning(self, "Missing", "Test and lot number are required.")
        try: tea = float(v["tea"]) if v["tea"] else None
        except ValueError: return QMessageBox.warning(self, "Invalid", "TEa must be a number.")
        cur = q("INSERT INTO lots(test,make,lot_no,expiry,unit,prepared_by,notes,created,tea_pct,rule_mode)"
                " VALUES(?,?,?,?,?,?,?,?,?,?)",
                (v["test"], v["make"], v["lot_no"], self.expiry.date().toString("yyyy-MM-dd"), v["unit"],
                 v["prepared_by"], v["notes"], datetime.now().isoformat(timespec="seconds"),
                 tea, self.mode.currentData()), commit=False)
        audit.log("CREATE", "lot", cur.lastrowid, dict(v, expiry=self.expiry.date().toString("yyyy-MM-dd"),
                  rule_mode=self.mode.currentData()), lot_id=cur.lastrowid)
        for w in self.f.values(): w.clear()
        self.refresh()

    def edit_settings(self):
        lid = self.sel_lot()
        if lid is None: return
        lot = q("SELECT * FROM lots WHERE id=?", (lid,)).fetchone()
        tea, ok = QInputDialog.getDouble(self, "TEa", "Allowable total error TEa (%):",
                                         lot["tea_pct"] or 10.0, 0.1, 100.0, 2)
        if not ok: return
        items = ["auto", "standard"]
        mode, ok = QInputDialog.getItem(self, "Rule mode", "auto = sigma-based rules, standard = multirule:",
                                        items, items.index(lot["rule_mode"] or "auto"), False)
        if not ok: return
        q("UPDATE lots SET tea_pct=?, rule_mode=? WHERE id=?", (tea, mode, lid), commit=False)
        audit.log("UPDATE", "lot", lid, {"tea_pct": [lot["tea_pct"], tea],
                                         "rule_mode": [lot["rule_mode"], mode]}, lot_id=lid)
        self.refresh()

    def del_lot(self):
        lid = self.sel_lot()
        if lid is None: return
        if q("SELECT COUNT(*) c FROM runs WHERE lot_id=?", (lid,)).fetchone()["c"]:
            return QMessageBox.warning(self, "Blocked", "This lot has QC runs; it cannot be deleted (audit integrity).")
        if QMessageBox.question(self, "Delete", "Delete this lot and its levels?") != QMessageBox.Yes: return
        q("DELETE FROM baseline WHERE level_id IN (SELECT id FROM levels WHERE lot_id=?)", (lid,), commit=False)
        q("DELETE FROM levels WHERE lot_id=?", (lid,), commit=False)
        q("DELETE FROM lots WHERE id=?", (lid,), commit=False)
        audit.log("DELETE", "lot", lid, {}, lot_id=lid)
        self.refresh()

    def add_level(self):
        lid = self.sel_lot()
        if lid is None: return QMessageBox.warning(self, "Select lot", "Select a reagent lot first.")
        name = self.lv["name"].text().strip()
        if not name: return QMessageBox.warning(self, "Missing", "Level name required.")
        try:
            vals = parse_numbers(self.base.toPlainText())
            man_m = float(self.lv["mean"].text()) if self.lv["mean"].text().strip() else None
            man_s = float(self.lv["sd"].text()) if self.lv["sd"].text().strip() else None
            ref = float(self.lv["ref"].text()) if self.lv["ref"].text().strip() else None
        except ValueError:
            return QMessageBox.warning(self, "Invalid", "Non-numeric value entered.")
        if len(vals) >= 2: mean, sd = float(np.mean(vals)), float(np.std(vals, ddof=1))
        elif man_m is not None and man_s: mean, sd = man_m, man_s
        else: return QMessageBox.warning(self, "Need data", "Enter >= 2 replicates, or manual mean and SD.")
        cur = q("INSERT INTO levels(lot_id,name,material,qc_lot,mean,sd,ref_mean) VALUES(?,?,?,?,?,?,?)",
                (lid, name, self.lv["material"].text(), self.lv["qc_lot"].text(), mean, sd, ref), commit=False)
        for v in vals:
            q("INSERT INTO baseline(level_id,value) VALUES(?,?)", (cur.lastrowid, v), commit=False)
        audit.log("CREATE", "level", cur.lastrowid, {"name": name, "mean": mean, "sd": sd,
                  "ref_mean": ref, "baseline_values": vals}, lot_id=lid)
        self.base.clear()
        for w in self.lv.values(): w.clear()
        self.load_levels()

    def append_base(self):
        lv, lid = self.sel_level(), self.sel_lot()
        if lv is None: return QMessageBox.warning(self, "Select level", "Select a level first.")
        try: vals = parse_numbers(self.base.toPlainText())
        except ValueError: return QMessageBox.warning(self, "Invalid", "Non-numeric value entered.")
        old = q("SELECT mean, sd FROM levels WHERE id=?", (lv,)).fetchone()
        for v in vals: q("INSERT INTO baseline(level_id,value) VALUES(?,?)", (lv, v), commit=False)
        new = recompute_level(lv)
        audit.log("APPEND_BASELINE", "level", lv, {"values": vals, "old_mean_sd": [old["mean"], old["sd"]],
                  "new_mean_sd": new}, lot_id=lid)
        self.base.clear(); self.load_levels()

    def set_ref(self):
        lv, lid = self.sel_level(), self.sel_lot()
        if lv is None: return QMessageBox.warning(self, "Select level", "Select a level first.")
        row = q("SELECT * FROM levels WHERE id=?", (lv,)).fetchone()
        val, ok = QInputDialog.getDouble(self, "Reference mean", "Peer / EQA / assigned mean:",
                                         row["ref_mean"] or row["mean"], -1e9, 1e9, 4)
        if not ok: return
        q("UPDATE levels SET ref_mean=? WHERE id=?", (val, lv), commit=False)
        audit.log("UPDATE", "level", lv, {"ref_mean": [row["ref_mean"], val]}, lot_id=lid)
        self.load_levels()

    def del_level(self):
        lv, lid = self.sel_level(), self.sel_lot()
        if lv is None: return
        if q("SELECT COUNT(*) c FROM runs WHERE level_id=?", (lv,)).fetchone()["c"]:
            return QMessageBox.warning(self, "Blocked", "This level has QC runs; it cannot be deleted.")
        if QMessageBox.question(self, "Delete", "Delete this level?") != QMessageBox.Yes: return
        q("DELETE FROM baseline WHERE level_id=?", (lv,), commit=False)
        q("DELETE FROM levels WHERE id=?", (lv,), commit=False)
        audit.log("DELETE", "level", lv, {}, lot_id=lid)
        self.load_levels()


class RunTab(QWidget):
    def __init__(self):
        super().__init__()
        self.lot = QComboBox(); self.lot.currentIndexChanged.connect(self.build_fields)
        self.op = QLineEdit()
        self.dt = QDateTimeEdit(QDateTime.currentDateTime()); self.dt.setCalendarPopup(True)
        self.dt.setDisplayFormat("yyyy-MM-dd HH:mm:ss")
        now = QPushButton("Now"); now.clicked.connect(lambda: self.dt.setDateTime(QDateTime.currentDateTime()))
        self.comment = QLineEdit()
        self.form = QFormLayout()
        top = QFormLayout()
        top.addRow("Reagent lot", self.lot)
        top.addRow("Operator", self.op)
        h = QHBoxLayout(); h.addWidget(self.dt); h.addWidget(now)
        top.addRow("Run date/time", h)
        top.addRow("Comment", self.comment)
        self.fields = {}
        g = QGroupBox("QC results for this run"); g.setLayout(self.form)
        save = QPushButton("Save run and evaluate"); save.clicked.connect(self.save)
        self.result = QTextEdit(); self.result.setReadOnly(True)
        lay = QVBoxLayout()
        for w in (g,): pass
        lay.addLayout(top); lay.addWidget(g); lay.addWidget(save); lay.addWidget(self.result)
        self.setLayout(lay)

    def refresh(self):
        fill_lot_combo(self.lot); self.build_fields()
        if not self.op.text(): self.op.setText(audit.USER["name"])

    def build_fields(self):
        while self.form.rowCount(): self.form.removeRow(0)
        self.fields = {}
        lid = self.lot.currentData()
        if lid is None: return
        for r in q("SELECT * FROM levels WHERE lot_id=? ORDER BY id", (lid,)):
            e = QLineEdit(); e.setPlaceholderText(f"target {r['mean']:.3f} (SD {r['sd']:.3f})")
            self.fields[r["id"]] = e
            self.form.addRow(f"{r['name']} - {r['material']}", e)

    def save(self):
        lid = self.lot.currentData()
        if lid is None or not self.fields: return QMessageBox.warning(self, "Setup", "Add a lot with QC levels first.")
        if not self.op.text().strip(): return QMessageBox.warning(self, "Missing", "Operator name required.")
        vals = {}
        try:
            for k, e in self.fields.items():
                if e.text().strip(): vals[k] = float(e.text())
        except ValueError: return QMessageBox.warning(self, "Invalid", "Non-numeric value.")
        if not vals: return QMessageBox.warning(self, "Missing", "Enter at least one QC value.")
        key, stamp = uuid.uuid4().hex, self.dt.dateTime().toString("yyyy-MM-ddTHH:mm:ss")
        for k, v in vals.items():
            q("INSERT INTO runs(run_key,lot_id,level_id,run_dt,operator,value,comment) VALUES(?,?,?,?,?,?,?)",
              (key, lid, k, stamp, self.op.text().strip(), v, self.comment.text()), commit=False)
        res = analyse_lot(lid)
        rows = [r for r in res["rows"] if r["run_key"] == key]
        html, verdict = [], "ACCEPT"
        for r in rows:
            html.append(f"<p>{r['level']}: {r['value']} (z = {r['z']:+.2f}) - "
                        f"<b style='color:{status_color(r['status'])}'>{r['status']}</b> "
                        f"{', '.join(sorted(r['flags']))} <i>(rules: {rules_str(res['rules'][r['level_id']])})</i></p>")
            if r["status"] == "REJECT": verdict = "REJECT RUN - do not report patient results"
            elif r["status"] == "WARNING" and verdict == "ACCEPT": verdict = "ACCEPT WITH CAUTION (1-2s warning)"
        audit.log("CREATE", "run", key, {"run_dt": stamp, "operator": self.op.text().strip(),
                  "values": {r["level"]: r["value"] for r in rows}, "verdict": verdict,
                  "flags": {r["level"]: sorted(r["flags"]) for r in rows}, "comment": self.comment.text()}, lot_id=lid)
        self.result.setHtml(f"<h3>Run verdict: {verdict}</h3>" + "".join(html))
        for e in self.fields.values(): e.clear()
        self.dt.setDateTime(QDateTime.currentDateTime())


class ChartTab(QWidget):
    def __init__(self):
        super().__init__()
        self.lot = QComboBox(); self.lvl = QComboBox()
        self.last = QSpinBox(); self.last.setRange(0, 100000); self.last.setSpecialValueText("All")
        self.lot.currentIndexChanged.connect(self.load_levels)
        self.lvl.currentIndexChanged.connect(self.plot)
        self.last.valueChanged.connect(self.plot)
        bar = QHBoxLayout()
        for lab, w in [("Lot", self.lot), ("Level", self.lvl), ("Last N runs", self.last)]:
            bar.addWidget(QLabel(lab)); bar.addWidget(w)
        pdf = QPushButton("Export PDF (all levels)"); pdf.clicked.connect(self.export)
        dele = QPushButton("Void selected run"); dele.clicked.connect(self.void_run)
        bar.addWidget(pdf); bar.addWidget(dele)
        self.fig = Figure(figsize=(8, 4))
        self.canvas = FigureCanvasQTAgg(self.fig)
        self.tb = NavigationToolbar2QT(self.canvas, self)
        self.text = QTextEdit(); self.text.setReadOnly(True)
        self.table = make_table(["Date/time", "Operator", "Value", "z", "Status", "Rules", "Comment"])
        lay = QVBoxLayout(); lay.addLayout(bar); lay.addWidget(self.tb)
        lay.addWidget(self.canvas, 3); lay.addWidget(self.text, 1); lay.addWidget(self.table, 2)
        self.setLayout(lay)

    def refresh(self):
        fill_lot_combo(self.lot); self.load_levels()

    def load_levels(self):
        self.lvl.blockSignals(True); self.lvl.clear()
        lid = self.lot.currentData()
        if lid is not None:
            for r in q("SELECT * FROM levels WHERE lot_id=? ORDER BY id", (lid,)):
                self.lvl.addItem(f"{r['name']} - {r['material']}", r["id"])
        self.lvl.blockSignals(False); self.plot()

    def plot(self):
        lid, lvid = self.lot.currentData(), self.lvl.currentData()
        self.table.setRowCount(0)
        if lid is None or lvid is None:
            self.fig.clear(); self.canvas.draw(); self.text.clear(); return
        res = analyse_lot(lid)
        level = next(l for l in res["levels"] if l["id"] == lvid)
        lot = res["lot"]
        pts = [r for r in res["rows"] if r["level_id"] == lvid]
        if self.last.value(): pts = pts[-self.last.value():]
        draw_lj(self.fig, f"{lot['test']} - {level['name']} (lot {lot['lot_no']}) | rules: "
                          f"{rules_str(res['rules'][lvid])}", level, pts)
        self.canvas.draw()
        lines = insights(level, pts) + sigma_lines(res["metrics"][lvid], res["recs"][lvid])
        self.text.setHtml("<b>Insights</b><ul>" + "".join(f"<li>{s}</li>" for s in lines) + "</ul>")
        for p in reversed(pts):
            i = self.table.rowCount(); self.table.insertRow(i)
            set_row(self.table, i, [p["run_dt"].replace("T", " "), p["operator"], f"{p['value']:.3f}",
                                    f"{p['z']:+.2f}", p["status"], ", ".join(sorted(p["flags"])), p["comment"]],
                    status_color(p["status"]) if p["status"] != "OK" else None)
            self.table.item(i, 0).setData(Qt.UserRole, p["id"])

    def void_run(self):
        r, lid = self.table.currentRow(), self.lot.currentData()
        if r < 0: return
        reason, ok = QInputDialog.getText(self, "Void result", "Reason for voiding (required):")
        if not ok or not reason.strip(): return
        rid = self.table.item(r, 0).data(Qt.UserRole)
        row = q("SELECT * FROM runs WHERE id=?", (rid,)).fetchone()
        q("UPDATE runs SET deleted=1, deleted_reason=?, deleted_by=? WHERE id=?",
          (reason.strip(), audit.USER["name"], rid), commit=False)
        audit.log("VOID", "run", rid, {"reason": reason.strip(), "value": row["value"], "run_dt": row["run_dt"],
                                       "operator": row["operator"]}, lot_id=lid)
        self.plot()

    def export(self):
        lid = self.lot.currentData()
        if lid is None: return
        path, _ = QFileDialog.getSaveFileName(self, "Save PDF", "QC_report.pdf", "PDF (*.pdf)")
        if not path: return
        try:
            audit.log("EXPORT_PDF", "report", lid, {"path": path, "last_n": self.last.value()}, lot_id=lid)
            export_pdf(path, lid, self.last.value())
            QMessageBox.information(self, "Saved", f"Report saved to\n{path}")
        except Exception as e:
            QMessageBox.critical(self, "Export failed", str(e))


class SigmaTab(QWidget):
    def __init__(self):
        super().__init__()
        self.lot = QComboBox(); self.lot.currentIndexChanged.connect(self.plot)
        bar = QHBoxLayout(); bar.addWidget(QLabel("Lot")); bar.addWidget(self.lot, 1)
        self.fig = Figure(figsize=(7, 4)); self.canvas = FigureCanvasQTAgg(self.fig)
        self.table = make_table(["Level", "n", "Ref mean", "Bias %", "CV %", "TEa %", "Sigma",
                                 "Class", "Rules in force", "N / R"])
        self.text = QTextEdit(); self.text.setReadOnly(True)
        lay = QVBoxLayout(); lay.addLayout(bar)
        h = QHBoxLayout(); h.addWidget(self.canvas, 3)
        v = QVBoxLayout(); v.addWidget(self.table, 1); v.addWidget(self.text, 1)
        h.addLayout(v, 3); lay.addLayout(h); self.setLayout(lay)

    def refresh(self):
        fill_lot_combo(self.lot); self.plot()

    def plot(self):
        lid = self.lot.currentData()
        self.table.setRowCount(0); self.text.clear()
        if lid is None:
            self.fig.clear(); self.canvas.draw(); return
        res = analyse_lot(lid)
        items, notes = [], []
        for lv in res["levels"]:
            m, rec = res["metrics"][lv["id"]], res["recs"][lv["id"]]
            items.append((lv["name"], m))
            i = self.table.rowCount(); self.table.insertRow(i)
            if m:
                set_row(self.table, i, [lv["name"], m["n"], f"{m['ref']:.3f}", f"{m['bias']:.2f}",
                        f"{m['cv']:.2f}", f"{m['tea']:.2f}", f"{m['sigma']:.2f}", classify(m["sigma"]),
                        rules_str(res["rules"][lv["id"]]), f"{rec['n']} / {rec['r']}"])
            else:
                set_row(self.table, i, [lv["name"], "-", "-", "-", "-", "-", "-", "-",
                                        rules_str(res["rules"][lv["id"]]), "-"])
            notes.append(f"<p><b>{lv['name']}</b><br>" + "<br>".join(sigma_lines(m, rec)) + "</p>")
        draw_nmedx(self.fig, items, f"NMEDx: {res['lot']['test']} (lot {res['lot']['lot_no']})")
        self.canvas.draw()
        mode = (res["lot"]["rule_mode"] or "auto")
        self.text.setHtml(f"<p><i>Rule mode: {mode}. "
                          + ("Rules are chosen per level from its sigma." if mode == "auto"
                             else "Standard multirule applied; the sigma recommendation below is advisory.")
                          + "</i></p>" + "".join(notes))


class AuditTab(QWidget):
    def __init__(self):
        super().__init__()
        self.limit = QSpinBox(); self.limit.setRange(10, 100000); self.limit.setValue(500)
        bar = QHBoxLayout(); bar.addWidget(QLabel("Show latest")); bar.addWidget(self.limit)
        for text, fn in [("Refresh", self.refresh), ("Verify integrity", self.verify), ("Export CSV", self.export)]:
            b = QPushButton(text); b.clicked.connect(fn); bar.addWidget(b)
        self.status = QLabel("")
        self.table = make_table(["#", "Time", "User", "Action", "Entity", "ID", "Details"])
        lay = QVBoxLayout(); lay.addLayout(bar); lay.addWidget(self.status); lay.addWidget(self.table)
        self.setLayout(lay)

    def refresh(self):
        self.table.setRowCount(0)
        for r in audit.fetch(self.limit.value()):
            i = self.table.rowCount(); self.table.insertRow(i)
            set_row(self.table, i, [r["id"], r["ts"].replace("T", " "), r["user"], r["action"],
                                    r["entity"], r["entity_id"], r["details"]])
        self.verify()

    def verify(self):
        ok, bad = audit.verify()
        self.status.setText("Audit chain VERIFIED: no tampering detected." if ok
                            else f"AUDIT CHAIN BROKEN at entry #{bad}: records were altered.")
        self.status.setStyleSheet(f"color: {'#2ca02c' if ok else '#d62728'}; font-weight: bold;")

    def export(self):
        path, _ = QFileDialog.getSaveFileName(self, "Export audit trail", "audit_trail.csv", "CSV (*.csv)")
        if not path: return
        rows = audit.fetch(10**9)[::-1]
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["id", "ts", "user", "action", "entity", "entity_id", "lot_id", "details", "prev_hash", "hash"])
            for r in rows:
                w.writerow([r[k] for k in ("id", "ts", "user", "action", "entity", "entity_id",
                                           "lot_id", "details", "prev_hash", "hash")])
        audit.log("EXPORT_AUDIT", "audit", "", {"path": path})


class Main(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Lab QC Manager - LJ, Westgard, Six Sigma, Audit trail")
        self.resize(1300, 880)
        self.tabs = QTabWidget()
        self.pages = [SetupTab(), RunTab(), ChartTab(), SigmaTab(), AuditTab()]
        names = ["1. Lots & QC setup", "2. Enter QC run", "3. LJ charts & insights",
                 "4. Six Sigma & NMEDx", "5. Audit trail"]
        for p, n in zip(self.pages, names): self.tabs.addTab(p, n)
        self.tabs.currentChanged.connect(lambda i: self.pages[i].refresh())
        self.setCentralWidget(self.tabs)
        self.statusBar().showMessage(f"User: {audit.USER['name']}")


if __name__ == "__main__":
    app = QApplication(sys.argv)
    name, ok = QInputDialog.getText(None, "Login", "Your name / user ID (recorded in the audit trail):")
    if not ok or not name.strip():
        sys.exit()
    audit.set_user(name.strip())
    audit.log("LOGIN", "session")
    w = Main(); w.show()
    sys.exit(app.exec())
