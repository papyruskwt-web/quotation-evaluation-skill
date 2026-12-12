#!/usr/bin/env python3
"""
Quotation Evaluation Report builder - "award dossier" design.

Reads a JSON file describing an RFQ / purchase request and 1-10 supplier
quotations, computes the commercial + weighted evaluation deterministically,
and renders a committee-ready PDF: a dark cover with the award stamp,
binder-tab spine, ledger tables, Harvey-ball compliance matrix and a
cash-exposure timeline.

Usage:
    python build_report.py data.json --preview          # print scores & warnings only
    python build_report.py data.json -o report.pdf      # build the PDF

See ../references/data-schema.md for the JSON format.
"""
import argparse
import json
import math
import os
import sys
import tempfile
from datetime import date

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    import numpy as np
    from reportlab.graphics.shapes import Circle, Drawing, Line, Wedge
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen import canvas as rl_canvas
    from reportlab.platypus import (CondPageBreak, Flowable, Image, KeepTogether, PageBreak,
                                    Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle)
except ImportError as exc:  # pragma: no cover
    sys.exit(f"Missing dependency ({exc}). Run: pip install reportlab matplotlib numpy "
             f"(add --break-system-packages if pip asks)")

# --------------------------------------------------------------------------
# Evaluation constants
# --------------------------------------------------------------------------
CRITERIA = [
    ("price", "Price"),
    ("technical", "Technical compliance"),
    ("payment", "Payment terms"),
    ("delivery", "Delivery lead time"),
    ("warranty", "Warranty / after-sales"),
]
SHORT_CRIT = {"price": "Price", "technical": "Technical", "payment": "Payment", "delivery": "Delivery", "warranty": "Warranty"}
DEFAULT_WEIGHTS = {"price": 50, "technical": 20, "payment": 15, "delivery": 10, "warranty": 5}
STATUS_POINTS = {"compliant": 100, "partial": 60, "non_compliant": 0, "not_quoted": 0}
STATUS_LABEL = {"compliant": "Compliant", "partial": "Minor deviation",
                "non_compliant": "Non-compliant", "not_quoted": "Not quoted"}
THREE_DEC = {"KWD", "BHD", "OMR", "JOD", "IQD", "LYD", "TND"}

# --------------------------------------------------------------------------
# Design tokens - "award dossier"
#   ink green + brass: ledger ink and the brass of an official seal
# --------------------------------------------------------------------------
INK = "#14322E"          # text, cover
LEDGER = "#1F5C53"       # primary
LEDGER_2 = "#2E4F4A"     # cover hairlines
COVER_SOFT = "#9FB8B1"   # secondary text on cover
SAGE = "#DCE6E1"
SAGE_2 = "#EEF3F0"
RULE = "#D3DDD9"
MIST = "#A9BCB5"         # non-recommended bars
TEXT_2 = "#5E716C"
BRASS = "#B8862B"        # award accent
BRASS_PALE = "#F6EEDC"
LOW_BG = "#DCEBE5"       # lowest price per line
GOOD = "#2F8F5B"
GOOD_BG = "#E2F1E8"
CAUTION = "#D9822B"
CAUTION_BG = "#FBEBDB"
RISK = "#B8323A"
RISK_BG = "#F7E1E2"
NQ = "#8A9894"
CRITERIA_COLORS = ["#0b8a5c", "#c28a14", "#3077c9", "#d36447", "#9057c9"]  # validated, adjacent order
TOP3_COLORS = ["#0b8a5c", "#c28a14", "#3077c9"]
STATUS_COLOR = {"compliant": GOOD, "partial": CAUTION, "non_compliant": RISK, "not_quoted": NQ}
STATUS_BG = {"compliant": GOOD_BG, "partial": CAUTION_BG, "non_compliant": RISK_BG, "not_quoted": "#ECEFEE"}

# --------------------------------------------------------------------------
# Fonts (Barlow family, SIL OFL, bundled in ../assets/fonts). Falls back to Helvetica.
# --------------------------------------------------------------------------
FONT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets", "fonts")
F = {"r": "Helvetica", "it": "Helvetica-Oblique", "med": "Helvetica", "semi": "Helvetica-Bold", "bold": "Helvetica-Bold",
     "sc": "Helvetica", "sc_med": "Helvetica", "sc_semi": "Helvetica-Bold",
     "c_light": "Helvetica", "c_med": "Helvetica", "c_semi": "Helvetica-Bold", "c_bold": "Helvetica-Bold"}
MPL_FAMILY = "DejaVu Sans"


def setup_fonts():
    global MPL_FAMILY
    files = {"r": "Barlow-Regular", "it": "Barlow-Italic", "med": "Barlow-Medium", "semi": "Barlow-SemiBold",
             "bold": "Barlow-Bold", "sc": "BarlowSemiCondensed-Regular", "sc_med": "BarlowSemiCondensed-Medium",
             "sc_semi": "BarlowSemiCondensed-SemiBold", "c_light": "BarlowCondensed-Light",
             "c_med": "BarlowCondensed-Medium", "c_semi": "BarlowCondensed-SemiBold", "c_bold": "BarlowCondensed-Bold"}
    ok = True
    for key, fn in files.items():
        path = os.path.join(FONT_DIR, fn + ".ttf")
        if not os.path.exists(path):
            ok = False
            continue
        try:
            pdfmetrics.registerFont(TTFont(fn, path))
            F[key] = fn
            font_manager.fontManager.addfont(path)
        except Exception:
            ok = False
    if F["sc"].startswith("Barlow"):
        MPL_FAMILY = "Barlow Semi Condensed"
    plt.rcParams.update({"font.family": MPL_FAMILY, "font.size": 8, "axes.unicode_minus": False})
    if not ok:
        print("Note: some bundled fonts were not found; using fallbacks.")


setup_fonts()


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
def num(v, default=0.0):
    if v is None or v == "":
        return default
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).replace(",", "").strip())
    except ValueError:
        return default


def money(v, cur, show_cur=True):
    if v is None:
        return "—"
    d = 3 if cur in THREE_DEC else 2
    s = f"{v:,.{d}f}"
    return f"{cur} {s}" if show_cur else s


def pct(v, d=1):
    return "—" if v is None else f"{v:.{d}f}%"


def esc(t):
    return (str(t if t is not None else "")
            .replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def lrank(s):
    return f"L{s['_price_rank']}" if s.get("_price_rank") else "NC"


def trunc(t, n):
    t = str(t)
    return t if len(t) <= n else t[: n - 1] + "…"


# --------------------------------------------------------------------------
# Evaluation engine
# --------------------------------------------------------------------------
def evaluate(data):
    rep = data.setdefault("report", {})
    base = rep.get("currency", "KWD")
    boq = data.get("boq") or []
    sups = data.get("suppliers") or []
    warnings = []

    if len(sups) < 2:
        warnings.append("Fewer than 2 quotations: a comparison is not possible; report shows a single-offer review.")
    if len(sups) > 10:
        warnings.append(f"{len(sups)} quotations supplied; this report supports a maximum of 10. Only the first 10 are used.")
        sups = sups[:10]
        data["suppliers"] = sups
    if 0 < len(sups) < 3:
        warnings.append("Fewer than 3 quotations received: most procurement policies require at least 3 competitive offers - record the justification.")
        data.setdefault("_auto_notes", []).append(
            ("Single quotation received: a sole-source justification must be recorded on file before the PO is issued."
             if len(sups) == 1 else
             f"Only {len(sups)} quotations received: most procurement policies require at least three competitive offers; "
             f"record why (e.g. limited market, sole distributor, urgency)."))

    # BOQ fallback: derive from the first supplier if not given
    if not boq and sups:
        boq = [{"id": it.get("id", str(i + 1)), "description": it.get("description") or it.get("offered", ""),
                "qty": it.get("qty", 1), "uom": it.get("uom", "EA")}
               for i, it in enumerate(sups[0].get("items", []))]
        data["boq"] = boq
    boq_ids = [str(b["id"]) for b in boq]
    boq_by_id = {str(b["id"]): b for b in boq}

    # short labels
    use_codes = len(sups) > 5
    for i, s in enumerate(sups):
        s["_code"] = f"S{i + 1}"
        s["_label"] = s["_code"] if use_codes else trunc(s.get("short") or s["name"], 22)
        s["_chart_label"] = trunc(s.get("short") or s["name"], 16)
        s["_items"] = {str(it.get("id")): it for it in s.get("items", [])}

    # unit prices in base currency, per item
    def unit_base(s, iid):
        it = s["_items"].get(iid)
        if not it or it.get("unit_price") in (None, "") or it.get("status") == "not_quoted":
            return None
        return num(it["unit_price"]) * num(s.get("fx_rate"), 1.0)

    auto_load = rep.get("auto_load_missing", True)
    for s in sups:
        fx = num(s.get("fx_rate"), 1.0)
        cur = s.get("currency", base)
        if cur != base and not s.get("fx_rate"):
            warnings.append(f"{s['name']}: quoted in {cur} but no fx_rate to {base} given - assumed 1.0. Fix before issuing.")
        subtotal = 0.0
        line_totals = {}
        for iid in boq_ids:
            it = s["_items"].get(iid)
            qty = num((it or {}).get("qty"), num(boq_by_id[iid].get("qty"), 1)) if it else num(boq_by_id[iid].get("qty"), 1)
            boq_qty = num(boq_by_id[iid].get("qty"), qty)
            if it and it.get("status") is None:
                it["status"] = "compliant"
            if not it:
                s["_items"][iid] = it = {"id": iid, "status": "not_quoted", "unit_price": None, "offered": "Not quoted"}
            if it.get("unit_price") in (None, "") or it.get("status") == "not_quoted":
                it["status"] = "not_quoted"
                it.setdefault("offered", "Not quoted")
                line_totals[iid] = None
                continue
            if abs(qty - boq_qty) > 1e-9:
                warnings.append(f"{s['name']}: item {iid} quoted qty {qty:g} vs required {boq_qty:g} - price normalised to required qty.")
            lt = num(it["unit_price"]) * boq_qty
            line_totals[iid] = lt
            subtotal += lt
        s["_line_totals"] = line_totals
        s["_subtotal"] = subtotal
        disc = num(s.get("discount"))
        charges = sum(num(c.get("amount")) for c in s.get("charges", []))
        tax = num(s.get("tax"))
        quoted_total = subtotal - disc + charges + tax
        s["_quoted_total"] = quoted_total
        if s.get("stated_total") not in (None, ""):
            st = num(s["stated_total"])
            diff = quoted_total - st
            if abs(diff) > max(0.5, 0.0001 * max(st, 1)):
                warnings.append(f"Arithmetic check - {s['name']}: computed total {money(quoted_total, cur)} vs stated "
                                f"{money(st, cur)} (difference {money(diff, cur)}). Clarify with supplier.")
                data.setdefault("_auto_notes", []).append(
                    f"Arithmetic check: {s['name']}'s quotation states {money(st, cur)}, but the line items add up to "
                    f"{money(quoted_total, cur)} (difference {money(diff, cur)}). The evaluation uses the computed figure; "
                    f"obtain written confirmation from the supplier.")
        adjustments = [dict(a) for a in s.get("adjustments", [])]
        # load missing items so totals are like-for-like
        if auto_load and len(sups) > 1:
            for iid in boq_ids:
                if s["_line_totals"].get(iid) is None:
                    others = [unit_base(o, iid) for o in sups if o is not s]
                    others = [o for o in others if o is not None]
                    if others:
                        load = max(others) * num(boq_by_id[iid].get("qty"), 1) / fx
                        adjustments.append({"label": f"Loading: item {iid} not quoted (highest competing price)",
                                            "amount": load, "_auto": True})
        s["_adjustments"] = adjustments
        adj_total = sum(num(a.get("amount")) for a in adjustments)
        s["_eval_total_cur"] = quoted_total + adj_total
        s["_eval_total"] = (quoted_total + adj_total) * fx
        s["_quoted_total_base"] = quoted_total * fx

        # technical
        pts = [STATUS_POINTS.get(s["_items"][iid].get("status", "compliant"), 0) for iid in boq_ids] or [100]
        s["_tech_score"] = sum(pts) / len(pts)
        statuses = [s["_items"][iid].get("status") for iid in boq_ids]
        if any(x in ("non_compliant", "not_quoted") for x in statuses):
            s["_tech_status"] = "non_compliant"
        elif any(x == "partial" for x in statuses):
            s["_tech_status"] = "partial"
        else:
            s["_tech_status"] = "compliant"
        elig = s.get("eligible")
        s["_eligible"] = (s["_tech_status"] != "non_compliant") if elig is None else bool(elig)

    # scores
    elig_totals = [s["_eval_total"] for s in sups if s["_eval_total"] > 0 and s["_eligible"]]
    all_totals = [s["_eval_total"] for s in sups if s["_eval_total"] > 0]
    totals = elig_totals or all_totals
    min_total = min(totals) if totals else 0
    days = [num(s.get("lead_time_days"), None) for s in sups]
    valid_days = [max(d, 1) for d in days if d is not None]
    min_days = min(valid_days) if valid_days else None
    warr = [num(s.get("warranty_months"), None) for s in sups]
    max_warr = max([w for w in warr if w is not None] or [0])
    req_days = num(rep.get("required_delivery_days"), None)

    for s, d, w in zip(sups, days, warr):
        sc = {}
        sc["price"] = min(100.0, min_total / s["_eval_total"] * 100) if s["_eval_total"] > 0 else 0
        sc["technical"] = s["_tech_score"]
        ps = s.get("payment_score")
        if ps is None:
            warnings.append(f"{s['name']}: no payment_score given - scored 0. Assign one from the payment-terms rubric.")
        sc["payment"] = max(0.0, min(100.0, num(ps)))
        if d is None:
            sc["delivery"] = 0
            warnings.append(f"{s['name']}: delivery lead time not stated - scored 0 and listed for clarification.")
            data.setdefault("_auto_clar", []).append(f"{s['name']}: confirm delivery lead time (not stated in the quotation).")
        else:
            sc["delivery"] = min_days / max(d, 1) * 100
            if req_days is not None and d > req_days:
                data.setdefault("_auto_notes", []).append(
                    f"Delivery: {s['name']} quotes {d:g} days, beyond the required {req_days:g} days.")
        if w is None:
            sc["warranty"] = 0
            warnings.append(f"{s['name']}: warranty not stated - scored 0 and listed for clarification.")
            data.setdefault("_auto_clar", []).append(f"{s['name']}: confirm warranty period and coverage (not stated in the quotation).")
        else:
            sc["warranty"] = (w / max_warr * 100) if max_warr > 0 else 100
        s["_scores"] = sc

    weights = dict(DEFAULT_WEIGHTS)
    weights.update({k: num(v) for k, v in (data.get("weights") or {}).items() if k in weights})
    wsum = sum(weights.values()) or 1
    data["_weights"] = weights
    for s in sups:
        s["_weighted"] = {k: s["_scores"][k] * weights[k] / wsum for k, _ in CRITERIA}
        s["_total_score"] = sum(s["_weighted"].values())

    # price rank (L1 = lowest technically eligible offer; non-eligible offers get no L-rank)
    pool = [x for x in sups if x["_eligible"]] or sups
    for i, s in enumerate(sorted(pool, key=lambda x: x["_eval_total"])):
        s["_price_rank"] = i + 1
    for s in sups:
        s.setdefault("_price_rank", None)
    avg_total = sum(s["_eval_total"] for s in pool) / len(pool) if pool else 0
    data["_avg_total"] = avg_total
    data["_avg_basis"] = "eligible offers" if len(pool) < len(sups) else "all offers"
    for s in sups:
        s["_var_lowest"] = ((s["_eval_total"] - min_total) / min_total * 100) if min_total else 0

    ranked = sorted(sups, key=lambda x: (not x["_eligible"], -round(x["_total_score"], 1), x["_eval_total"]))
    for i, s in enumerate(ranked):
        s["_rank"] = i + 1
    data["_ranked"] = ranked

    # recommended supplier
    rec = (data.get("recommendation") or {}).get("supplier")
    rec_s = None
    if rec:
        for s in sups:
            if s["name"].strip().lower() == str(rec).strip().lower() or s.get("short", "").lower() == str(rec).lower():
                rec_s = s
        if rec_s is None:
            warnings.append(f"Recommended supplier '{rec}' not found among suppliers - using the top-ranked supplier.")
    if rec_s is None and ranked:
        rec_s = ranked[0]
    if rec_s is not None and ranked and rec_s is not ranked[0]:
        warnings.append(f"Recommendation ({rec_s['name']}) differs from the top weighted score ({ranked[0]['name']}). "
                        f"Make sure the justification explains why.")
    data["_rec"] = rec_s

    # split award (lowest compliant price per line)
    split_total, split_lines = 0.0, []
    if len(boq_ids) > 1 and len(sups) > 1 and rep.get("show_split_award", True):
        for iid in boq_ids:
            cands = []
            for s in sups:
                # zero-priced lines are bundled or excluded scope, never a stand-alone price
                if s["_items"][iid].get("status") in ("compliant", "partial") and unit_base(s, iid):
                    cands.append((unit_base(s, iid), s))
            if cands:
                u, s = min(cands, key=lambda x: x[0])
                split_total += u * num(boq_by_id[iid].get("qty"), 1)
                split_lines.append((iid, s))
        winners = {s["name"] for _, s in split_lines}
        data["_split"] = {"total": split_total, "suppliers": winners} if len(winners) > 1 and len(split_lines) == len(boq_ids) else None
    else:
        data["_split"] = None

    data["_warnings"] = warnings
    data["_use_codes"] = use_codes
    return data




# --------------------------------------------------------------------------
# Small helpers for the design layer
# --------------------------------------------------------------------------
def money0(v, cur):
    return "—" if v is None else f"{cur} {v:,.0f}"


def has_terms(s):
    return s.get("advance_pct") is not None or s.get("credit_days") is not None


def advance_share(s):
    return max(0.0, min(100.0, num(s.get("advance_pct"), 0))) / 100.0


def exposure(s):
    """Amount paid before goods arrive, in base currency (quoted total, not evaluation loadings)."""
    return advance_share(s) * s["_quoted_total_base"]


def pay_band(score):
    if score >= 80:
        return "Favourable", GOOD
    if score >= 55:
        return "Acceptable", CAUTION
    if score >= 35:
        return "Elevated risk", CAUTION
    return "High risk", RISK


def disp_name(s, data, n=None):
    nm = s["_code"] + "  " + s["_chart_label"] if data["_use_codes"] else s["_chart_label"]
    return nm if n is None else trunc(nm, n)


def _clean(ax, grid="x"):
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(RULE)
    ax.tick_params(colors=TEXT_2, labelsize=8, length=0, pad=4)
    (ax.xaxis if grid == "x" else ax.yaxis).grid(True, color="#E6ECE9", linewidth=0.7)
    ax.set_axisbelow(True)


# --------------------------------------------------------------------------
# Charts
# --------------------------------------------------------------------------
def chart_prices(data, path):
    sups = sorted(data["suppliers"], key=lambda s: s["_eval_total"])
    cur = data["report"].get("currency", "KWD")
    rec = data["_rec"]
    n = len(sups)
    size = (6.8, 0.44 * n + 0.95)
    fig, ax = plt.subplots(figsize=size, dpi=220)
    y = np.arange(n)[::-1]
    top = max(s["_eval_total"] for s in sups) or 1
    for yi, s in zip(y, sups):
        v = s["_eval_total"]
        if s is rec:
            ax.barh(yi, v, height=0.56, color=BRASS, linewidth=0, zorder=3)
        elif s["_eligible"]:
            ax.barh(yi, v, height=0.56, color=MIST, linewidth=0, zorder=3)
        else:
            ax.barh(yi, v, height=0.56, color="#EEF1F0", edgecolor="#B9C5C1", hatch="////", linewidth=0, zorder=3)
        lab = money(v, cur, False)
        tag = lrank(s) if s["_price_rank"] != 1 else "L1 lowest"
        if s["_price_rank"] and s["_price_rank"] > 1:
            tag += f"  +{s['_var_lowest']:.1f}%"
        if not s["_eligible"]:
            tag = "not eligible"
        ax.annotate(lab, (v, yi), xytext=(5, 0), textcoords="offset points", va="center", ha="left", fontsize=8.6,
                    color=INK, fontweight="semibold" if s is rec else "normal", zorder=6,
                    bbox=dict(boxstyle="square,pad=0.12", fc="white", ec="none"))
        ax.annotate(tag + ("   Recommended" if s is rec else ""), (v, yi), xytext=(9 + len(lab) * 4.3, 0),
                    textcoords="offset points", va="center", ha="left", fontsize=7.6,
                    color=BRASS if s is rec else TEXT_2, zorder=6,
                    bbox=dict(boxstyle="square,pad=0.12", fc="white", ec="none"))
    avg = data["_avg_total"]
    ax.axvline(avg, color=INK, lw=0.8, ls=(0, (3, 3)), zorder=4)
    ax.text(avg, n - 0.38, f"Average of {data['_avg_basis']}  {money(avg, cur, False)}", ha="center", va="bottom",
            fontsize=7.4, color=TEXT_2, bbox=dict(boxstyle="square,pad=0.15", fc="white", ec="none"), zorder=7)
    ax.set_yticks(y)
    ax.set_yticklabels([disp_name(s, data, 26) for s in sups], fontsize=8.6, color=INK)
    ax.set_ylim(-0.6, n - 0.05)
    ax.set_xlim(0, top * 1.42)
    ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, p: f"{v:,.0f}"))
    ax.set_xlabel(f"Evaluated total ({cur})", fontsize=8, color=TEXT_2)
    _clean(ax, "x")
    fig.tight_layout()
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    return size


def chart_cash(data, path):
    """When money leaves vs. when goods arrive, per supplier."""
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch
    rows = data["_ranked"]
    cur = data["report"].get("currency", "KWD")
    n = len(rows)
    ends = []
    for s in rows:
        lead = num(s.get("lead_time_days"), None)
        ends.append((lead or 0) + num(s.get("credit_days"), 0))
    xmax = max(max(ends + [30]) * 1.18, 40)
    size = (6.8, 0.52 * n + 1.35)
    fig, ax = plt.subplots(figsize=size, dpi=220)
    y = np.arange(n)[::-1]
    for yi, s in zip(y, rows):
        lead = num(s.get("lead_time_days"), None)
        if not has_terms(s):
            ax.text(1, yi, "payment timing not provided", va="center", fontsize=7.5, color=TEXT_2, style="italic")
            continue
        adv = advance_share(s)
        total = s["_quoted_total_base"]
        credit = num(s.get("credit_days"), 0)
        if lead is not None:
            if adv > 0:
                ax.fill_between([0, lead], yi - 0.24, yi + 0.24, color=RISK_BG, zorder=1, linewidth=0)
            ax.plot([0, lead], [yi, yi], color=MIST, lw=2.0, solid_capstyle="round", zorder=2)
            ax.scatter([lead], [yi], marker="s", s=30, color=INK, zorder=4)
        if adv > 0:
            ax.scatter([0], [yi], s=40 + 260 * adv, color=RISK, edgecolor="white", linewidth=1.2, zorder=5)
            ax.annotate(f"{money0(adv * total, cur)} ({adv * 100:.0f}%)", (0, yi), xytext=(9, 7),
                        textcoords="offset points", fontsize=7.3, color=RISK, zorder=6)
        if adv < 1 and lead is not None:
            pay_day = lead + credit
            col = GOOD if credit > 0 else LEDGER
            if credit > 0:
                ax.plot([lead, pay_day], [yi, yi], color=GOOD, lw=1.2, ls=(0, (2, 2)), zorder=2)
            ax.scatter([pay_day], [yi], s=40 + 260 * (1 - adv), color=col, edgecolor="white", linewidth=1.2, zorder=5)
            when = f"+{credit:g} days credit" if credit > 0 else "on delivery"
            ax.annotate(f"{(1 - adv) * 100:.0f}% {when}", (pay_day, yi), xytext=(9, 7), textcoords="offset points",
                        fontsize=7.3, color=col, zorder=6)
        elif lead is None and adv < 1:
            ax.text(2, yi - 0.32, "lead time not stated", fontsize=7, color=TEXT_2, style="italic")
    ax.set_yticks(y)
    ax.set_yticklabels([disp_name(s, data, 26) for s in rows], fontsize=8.6, color=INK)
    ax.set_xlim(-xmax * 0.03, xmax)
    ax.set_ylim(-0.7, n - 0.3)
    ax.set_xlabel("Days from purchase order", fontsize=8, color=TEXT_2)
    _clean(ax, "x")
    handles = [Line2D([], [], marker="o", ls="", color=RISK, markersize=7, label="Paid before goods arrive"),
               Line2D([], [], marker="o", ls="", color=LEDGER, markersize=7, label="Paid on delivery"),
               Line2D([], [], marker="o", ls="", color=GOOD, markersize=7, label="Paid on credit"),
               Line2D([], [], marker="s", ls="", color=INK, markersize=5.5, label="Goods arrive"),
               Patch(color=RISK_BG, label="Money out, goods not yet in")]
    ax.legend(handles=handles, loc="lower left", bbox_to_anchor=(0, 1.0), ncol=5, fontsize=7.2, frameon=False,
              handletextpad=0.4, columnspacing=1.1)
    fig.tight_layout()
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    return size


def chart_payment_scores(data, path):
    """Fallback when payment timing is not provided."""
    sups = sorted(data["suppliers"], key=lambda s: -s["_scores"]["payment"])
    n = len(sups)
    size = (6.8, 0.38 * n + 0.8)
    fig, ax = plt.subplots(figsize=size, dpi=220)
    y = np.arange(n)[::-1]
    for yi, s in zip(y, sups):
        sc = s["_scores"]["payment"]
        band, col = pay_band(sc)
        ax.barh(yi, sc, color=col, height=0.5, linewidth=0, zorder=3)
        ax.text(sc + 1.5, yi, f"{sc:.0f}  {band}", va="center", fontsize=7.6, color=INK)
    ax.set_yticks(y)
    ax.set_yticklabels([disp_name(s, data, 26) for s in sups], fontsize=8.6, color=INK)
    ax.set_xlim(0, 125)
    ax.set_xticks([0, 25, 50, 75, 100])
    ax.set_xlabel("Payment-terms score (buyer's side, 0-100)", fontsize=8, color=TEXT_2)
    _clean(ax, "x")
    fig.tight_layout()
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    return size


def chart_scores(data, path):
    ranked = data["_ranked"]
    n = len(ranked)
    size = (6.8, 0.44 * n + 1.15)
    fig, ax = plt.subplots(figsize=size, dpi=220)
    y = np.arange(n)[::-1]
    left = np.zeros(n)
    w = data["_weights"]
    wsum = sum(w.values()) or 1
    for (k, _), col in zip(CRITERIA, CRITERIA_COLORS):
        vals = np.array([s["_weighted"][k] for s in ranked])
        ax.barh(y, vals, left=left, color=col, height=0.56, edgecolor="white", linewidth=1.6,
                label=f"{SHORT_CRIT[k]} {w[k] / wsum * 100:.0f}%", zorder=3)
        left += vals
    for yi, s, tot in zip(y, ranked, left):
        ax.text(tot + 1.2, yi, f"{tot:.1f}" + ("" if s["_eligible"] else "   not eligible"), va="center",
                fontsize=8.6, color=BRASS if s is data["_rec"] else INK,
                fontweight="semibold" if s is data["_rec"] else "normal")
    ax.set_yticks(y)
    ax.set_yticklabels([f"{s['_rank']}   " + disp_name(s, data, 24) for s in ranked], fontsize=8.6, color=INK)
    ax.set_xlim(0, 112)
    ax.set_ylim(-0.6, n - 0.4)
    ax.set_xlabel("Weighted score (out of 100)", fontsize=8, color=TEXT_2)
    _clean(ax, "x")
    ax.legend(loc="lower left", bbox_to_anchor=(0, 1.0), ncol=5, fontsize=7.4, frameon=False,
              handlelength=1.0, handleheight=0.9, columnspacing=1.2)
    fig.tight_layout()
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    return size


def chart_dots(data, path):
    top = [s for s in data["_ranked"] if s["_eligible"]][:3] or data["_ranked"][:3]
    w = data["_weights"]
    wsum = sum(w.values()) or 1
    k = len(CRITERIA)
    size = (3.7, 2.55)
    fig, ax = plt.subplots(figsize=size, dpi=220)
    ys = np.arange(k)[::-1]
    ax.hlines(ys, 0, 100, color="#E9EFEC", lw=7, zorder=1, capstyle="round")
    offs = [0.17, 0, -0.17][:len(top)]
    for s, col, off in zip(top, TOP3_COLORS, offs):
        xs = [s["_scores"][c] for c, _ in CRITERIA]
        ax.scatter(xs, ys + off, s=34, color=col, edgecolor="white", linewidth=1.1, zorder=3,
                   label=f"{s['_rank']}  {trunc(s['_chart_label'], 16)}")
    ax.set_yticks(ys)
    ax.set_yticklabels([f"{SHORT_CRIT[c]} {w[c] / wsum * 100:.0f}%" for c, _ in CRITERIA], fontsize=7.8, color=INK)
    ax.set_xlim(-4, 104)
    ax.set_xticks([0, 50, 100])
    ax.set_ylim(-0.6, k - 0.4)
    for side in ("top", "right", "left", "bottom"):
        ax.spines[side].set_visible(False)
    ax.tick_params(colors=TEXT_2, labelsize=7.5, length=0)
    ax.legend(loc="lower left", bbox_to_anchor=(-0.02, 1.0), ncol=3, fontsize=7, frameon=False,
              handletextpad=0.2, columnspacing=0.8)
    fig.tight_layout()
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    return size


# --------------------------------------------------------------------------
# PDF building blocks
# --------------------------------------------------------------------------
PAGE_W, PAGE_H = A4
SPINE_W = 10 * mm
LEFT = 22 * mm
RIGHT = 15 * mm
CONTENT_W = PAGE_W - LEFT - RIGHT


def _ps(name, font, size, leading=None, color=INK, **kw):
    return ParagraphStyle(name, fontName=font, fontSize=size, leading=leading or size * 1.32,
                          textColor=colors.HexColor(color), **kw)


ST = {
    "body": _ps("body", F["r"], 9.8, 14.2),
    "body_2": _ps("body_2", F["r"], 9.2, 13.2, TEXT_2),
    "small": _ps("small", F["r"], 7.9, 10.8, TEXT_2),
    "h2": _ps("h2", F["semi"], 10.6, 14, INK, spaceBefore=4, spaceAfter=3),
    "sec_num": _ps("sec_num", F["c_bold"], 25, 26, BRASS),
    "sec_title": _ps("sec_title", F["c_semi"], 21, 23, INK),
    "takeaway": _ps("takeaway", F["med"], 10.6, 14.6, LEDGER),
    "th": _ps("th", F["sc_semi"], 7.9, 9.8, INK),
    "th_r": _ps("th_r", F["sc_semi"], 7.9, 9.8, INK, alignment=TA_RIGHT),
    "th_c": _ps("th_c", F["sc_semi"], 7.9, 9.8, INK, alignment=TA_CENTER),
    "td": _ps("td", F["sc"], 8.3, 10.6),
    "td_2": _ps("td_2", F["sc"], 8.0, 10.2, TEXT_2),
    "td_b": _ps("td_b", F["sc_semi"], 8.3, 10.6),
    "td_r": _ps("td_r", F["sc"], 8.3, 10.6, alignment=TA_RIGHT),
    "td_rb": _ps("td_rb", F["sc_semi"], 8.3, 10.6, alignment=TA_RIGHT),
    "td_c": _ps("td_c", F["sc"], 8.3, 10.6, alignment=TA_CENTER),
    "td_cb": _ps("td_cb", F["sc_semi"], 8.3, 10.6, alignment=TA_CENTER),
    "bullet": _ps("bullet", F["r"], 9.6, 13.6, INK, leftIndent=12, bulletIndent=1, spaceAfter=2.5),
    "verdict_k": _ps("verdict_k", F["med"], 9.5, 12, BRASS),
    "verdict_name": _ps("verdict_name", F["c_bold"], 22, 24, INK),
    "verdict_line": _ps("verdict_line", F["med"], 9.8, 13.5, LEDGER),
}


def P(t, style="body"):
    return Paragraph(t, ST[style])


def bullets(items, color=BRASS, style="bullet"):
    return [Paragraph(f'<bullet><font name="{F["bold"]}" color="{color}" size="10">\u2022</font></bullet>{esc(i)}', ST[style])
            for i in items if str(i).strip()]


class Rule(Flowable):
    def __init__(self, width=None, thickness=1.0, color=INK, space=0):
        super().__init__()
        self.w, self.t, self.c = width, thickness, color

    def wrap(self, aw, ah):
        self.aw = self.w or aw
        return self.aw, self.t

    def draw(self):
        self.canv.setStrokeColor(colors.HexColor(self.c))
        self.canv.setLineWidth(self.t)
        self.canv.line(0, self.t / 2, self.aw, self.t / 2)


class SectionMarker(Flowable):
    """Zero-size flowable that tells the canvas which section is on this page (for the spine tabs)."""

    def __init__(self, idx):
        super().__init__()
        self.idx = idx

    def wrap(self, aw, ah):
        return 0, 0

    def draw(self):
        c = self.canv
        if hasattr(c, "_qe_sections"):
            c._qe_sections.add(self.idx)
            c._qe_current = self.idx


class Pill(Flowable):
    def __init__(self, text, fg, bg):
        super().__init__()
        self.text, self.fg, self.bg = text, fg, bg
        self.w = pdfmetrics.stringWidth(text, F["sc_semi"], 7.6) + 18
        self.h = 13

    def wrap(self, aw, ah):
        return self.w, self.h

    def draw(self):
        c = self.canv
        c.setFillColor(colors.HexColor(self.bg))
        c.roundRect(0, 0, self.w, self.h, self.h / 2, fill=1, stroke=0)
        c.setFillColor(colors.HexColor(self.fg))
        c.circle(7.5, self.h / 2, 2.5, fill=1, stroke=0)
        c.setFont(F["sc_semi"], 7.6)
        c.drawString(13, 3.9, self.text)


class Harvey(Flowable):
    """Harvey ball: full = compliant, half = minor deviation, empty ring = non-compliant, dashed = not quoted."""

    def __init__(self, status, r=4.8):
        super().__init__()
        self.status, self.r = status, r

    def wrap(self, aw, ah):
        self.aw = aw
        return aw, self.r * 2 + 2

    def draw(self):
        c = self.canv
        x, y, r = self.aw / 2, self.r + 1, self.r
        st = self.status
        if st == "compliant":
            c.setFillColor(colors.HexColor(LEDGER))
            c.circle(x, y, r, fill=1, stroke=0)
        elif st == "partial":
            c.setStrokeColor(colors.HexColor(CAUTION))
            c.setLineWidth(1.1)
            c.setFillColor(colors.white)
            c.circle(x, y, r, fill=1, stroke=1)
            c.setFillColor(colors.HexColor(CAUTION))
            p = c.beginPath()
            p.moveTo(x, y)
            p.arcTo(x - r, y - r, x + r, y + r, startAng=90, extent=180)
            p.close()
            c.drawPath(p, fill=1, stroke=0)
        elif st == "non_compliant":
            c.setStrokeColor(colors.HexColor(RISK))
            c.setLineWidth(1.3)
            c.circle(x, y, r, fill=0, stroke=1)
            d = r * 0.42
            c.line(x - d, y - d, x + d, y + d)
            c.line(x - d, y + d, x + d, y - d)
        else:
            c.setStrokeColor(colors.HexColor(NQ))
            c.setLineWidth(1)
            c.setDash(1.5, 1.5)
            c.circle(x, y, r, fill=0, stroke=1)
            c.setDash()


def ledger(rows, widths, extra=None, header=True, highlight_rows=(), low_cells=()):
    t = Table(rows, colWidths=widths, repeatRows=1 if header else 0)
    cmds = [("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 4.2), ("BOTTOMPADDING", (0, 0), (-1, -1), 4.2),
            ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ("LINEBELOW", (0, 1 if header else 0), (-1, -1), 0.45, colors.HexColor(RULE))]
    if header:
        cmds += [("LINEBELOW", (0, 0), (-1, 0), 1.1, colors.HexColor(INK)),
                 ("BOTTOMPADDING", (0, 0), (-1, 0), 5), ("VALIGN", (0, 0), (-1, 0), "BOTTOM")]
    for r in highlight_rows:
        cmds += [("BACKGROUND", (0, r), (-1, r), colors.HexColor(BRASS_PALE)),
                 ("LINEBEFORE", (0, r), (0, r), 3, colors.HexColor(BRASS))]
    for (cidx, r) in low_cells:
        cmds += [("BACKGROUND", (cidx, r), (cidx, r), colors.HexColor(LOW_BG))]
    if extra:
        cmds += extra
    t.setStyle(TableStyle(cmds))
    return t


def section_head(idx, title, takeaway):
    head = Table([[P(f"{idx:02d}", "sec_num"), P(esc(title), "sec_title")]], colWidths=[15 * mm, CONTENT_W - 15 * mm])
    head.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "BOTTOM"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                              ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                              ("TOPPADDING", (0, 0), (-1, -1), 0)]))
    out = [CondPageBreak(70 * mm), SectionMarker(idx), Spacer(1, 6), head, Spacer(1, 5)]
    if takeaway:
        out += [P(esc(takeaway), "takeaway"), Spacer(1, 6)]
    out += [Rule(thickness=1.2, color=INK), Spacer(1, 9)]
    return out


def H2(text, need=30):
    return [CondPageBreak(need * mm), Spacer(1, 4), P(text, "h2")]


def chart_image(path, size):
    w, h = size
    return Image(path, width=CONTENT_W, height=CONTENT_W * h / w)


# --------------------------------------------------------------------------
# Canvas: cover, spine tabs, running head, footer
# --------------------------------------------------------------------------
def draw_stamp(c, cx, cy, r, score, color):
    col = colors.HexColor(color)
    c.saveState()
    c.translate(cx, cy)
    c.rotate(-11)
    c.setStrokeColor(col)
    c.setFillColor(col)
    c.setLineWidth(2.6)
    c.circle(0, 0, r, stroke=1, fill=0)
    c.setLineWidth(0.8)
    c.circle(0, 0, r - 13, stroke=1, fill=0)
    c.circle(0, 0, r - 16, stroke=1, fill=0)
    text = "RECOMMENDED FOR AWARD  •  RECOMMENDED FOR AWARD  •  "
    font, size = F["c_semi"], 8.6
    R = r - 9.6
    widths = [pdfmetrics.stringWidth(ch, font, size) for ch in text]
    circ = 2 * math.pi * R
    extra = (circ - sum(widths)) / len(text)
    ang = 90.0
    c.setFont(font, size)
    for ch, wch in zip(text, widths):
        adv = wch + extra
        mid = ang - math.degrees((adv / 2) / R)
        c.saveState()
        c.rotate(mid)
        c.translate(R, 0)
        c.rotate(-90)
        c.drawCentredString(0, -size * 0.34, ch)
        c.restoreState()
        ang -= math.degrees(adv / R)
    c.setFont(F["c_bold"], 28)
    c.drawCentredString(0, -9.5, f"{score:.1f}")
    c.setFont(F["med"], 6.6)
    c.drawCentredString(0, 18.5, "Weighted score")
    c.drawCentredString(0, -24, "out of 100")
    c.restoreState()


def wrap_lines(text, font, size, width):
    from reportlab.lib.utils import simpleSplit
    return simpleSplit(text, font, size, width)


def draw_cover(c, cv):
    c.setFillColor(colors.HexColor(INK))
    c.rect(0, 0, PAGE_W, PAGE_H, stroke=0, fill=1)
    x0 = 22 * mm
    x1 = PAGE_W - 22 * mm
    soft = colors.HexColor(COVER_SOFT)
    # top line
    c.setFillColor(soft)
    c.setFont(F["med"], 9)
    c.drawString(x0, PAGE_H - 22 * mm, cv["org"] or "Procurement")
    c.drawRightString(x1, PAGE_H - 22 * mm, "   ".join(b for b in [cv["ref"], cv["date"]] if b))
    c.setStrokeColor(colors.HexColor(LEDGER_2))
    c.setLineWidth(0.6)
    c.line(x0, PAGE_H - 25 * mm, x1, PAGE_H - 25 * mm)
    # title + subject
    c.setFillColor(colors.white)
    c.setFont(F["c_light"], 38)
    c.drawString(x0, PAGE_H - 47 * mm, cv["title"])
    c.setFillColor(colors.HexColor("#CFE0DA"))
    y = PAGE_H - 56 * mm
    for ln in wrap_lines(cv["subject"], F["r"], 12.5, 120 * mm)[:3]:
        c.setFont(F["r"], 12.5)
        c.drawString(x0, y, ln)
        y -= 16.5
    # award block
    c.setFillColor(colors.HexColor(BRASS))
    c.setFont(F["med"], 10.5)
    yb = PAGE_H - 96 * mm
    c.drawString(x0, yb, "Recommended for award")
    size = 44
    name_w = 112 * mm
    while size > 22:
        lines = wrap_lines(cv["rec_name"], F["c_bold"], size, name_w)
        if len(lines) <= 2:
            break
        size -= 2
    lines = wrap_lines(cv["rec_name"], F["c_bold"], size, name_w)[:2]
    c.setFillColor(colors.white)
    c.setFont(F["c_bold"], size)
    y = yb - size * 0.98
    for ln in lines:
        c.drawString(x0, y, ln)
        y -= size * 0.98
    c.setFillColor(colors.HexColor("#E3EDE9"))
    c.setFont(F["c_med"], 17)
    c.drawString(x0, y - 6, cv["rec_total"])
    c.setFillColor(soft)
    c.setFont(F["r"], 9.5)
    c.drawString(x0, y - 21, cv["rec_line"])
    draw_stamp(c, x1 - 66, yb - 30, 64, cv["score"], BRASS)
    # figures strip
    many = len(cv["ranking"]) > 3
    ytop = PAGE_H - (164 if many else 176) * mm
    c.setStrokeColor(colors.HexColor(LEDGER_2))
    c.setLineWidth(0.6)
    c.line(x0, ytop, x1, ytop)
    c.line(x0, ytop - 30 * mm, x1, ytop - 30 * mm)
    nfig = len(cv["figures"])
    cw = (x1 - x0) / nfig
    for i, (val, lab) in enumerate(cv["figures"]):
        fx = x0 + i * cw
        if i:
            c.line(fx, ytop - 25 * mm, fx, ytop - 5 * mm)
        px = fx + (6 if i else 0)
        c.setFillColor(colors.white)
        vs = 22
        while vs > 13 and pdfmetrics.stringWidth(val, F["c_semi"], vs) > cw - 12:
            vs -= 1
        c.setFont(F["c_semi"], vs)
        c.drawString(px, ytop - 14 * mm, val)
        c.setFillColor(soft)
        c.setFont(F["r"], 8.4)
        yy = ytop - 19.5 * mm
        for ln in wrap_lines(lab, F["r"], 8.4, cw - 12)[:2]:
            c.drawString(px, yy, ln)
            yy -= 10.5
    # ranking
    yr = ytop - 47 * mm
    c.setFillColor(colors.HexColor(BRASS))
    c.setFont(F["med"], 10.5)
    c.drawString(x0, yr, "Ranking")
    yr -= 10 * mm
    slots = max(1, len(cv["ranking"]) - 1 + (1 if cv["more"] else 0))
    step = min(11 * mm, (yr - 35 * mm) / slots)
    bar_x = x0 + 92 * mm
    bar_w = x1 - bar_x - 16 * mm
    for i, row in enumerate(cv["ranking"]):
        is_top = i == 0
        c.setFillColor(colors.HexColor(BRASS if is_top else COVER_SOFT))
        c.setFont(F["c_bold"], 16)
        c.drawString(x0, yr - 1, str(row["rank"]))
        c.setFillColor(colors.white if row["eligible"] else soft)
        c.setFont(F["semi"] if is_top else F["r"], 11)
        nm = trunc(row["name"], 40) + ("" if row["eligible"] else "  (not eligible)")
        c.drawString(x0 + 10 * mm, yr, nm)
        c.setFillColor(colors.HexColor(LEDGER_2))
        c.roundRect(bar_x, yr + 1, bar_w, 4, 2, stroke=0, fill=1)
        c.setFillColor(colors.HexColor(BRASS if is_top else COVER_SOFT))
        c.roundRect(bar_x, yr + 1, max(4, bar_w * row["score"] / 100), 4, 2, stroke=0, fill=1)
        c.setFillColor(colors.white)
        c.setFont(F["c_semi"], 13)
        c.drawRightString(x1, yr, f"{row['score']:.1f}")
        yr -= step
    if cv["more"]:
        c.setFillColor(soft)
        c.setFont(F["r"], 8.5)
        c.drawString(x0 + 10 * mm, yr + 3, cv["more"])
    # bottom
    c.setStrokeColor(colors.HexColor(LEDGER_2))
    c.line(x0, 27 * mm, x1, 27 * mm)
    c.setFillColor(soft)
    c.setFont(F["r"], 8.5)
    c.drawString(x0, 21 * mm, cv["bottom_left"])
    c.drawRightString(x1, 21 * mm, "Confidential, for internal procurement use")


class DossierCanvas(rl_canvas.Canvas):
    def __init__(self, *a, **kw):
        self._meta = kw.pop("meta", {})
        super().__init__(*a, **kw)
        self._saved = []
        self._qe_sections = set()
        self._qe_current = None
        self._qe_pages = []

    def showPage(self):
        self._qe_pages.append(set(self._qe_sections))
        self._qe_sections = {self._qe_current} if self._qe_current else set()
        self._saved.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        pages = list(self._qe_pages)
        total = len(self._saved)
        for i, st in enumerate(self._saved):
            self.__dict__.update(st)
            self._decorate(i + 1, total, pages[i] if i < len(pages) else set())
            super().showPage()
        super().save()

    def _decorate(self, pg, total, secs):
        m = self._meta
        if pg == 1:
            draw_cover(self, m["cover"])
            return
        # running head
        self.setFillColor(colors.HexColor(TEXT_2))
        self.setFont(F["r"], 7.8)
        self.drawString(LEFT, PAGE_H - 11 * mm, trunc(m.get("subject", ""), 95))
        self.drawRightString(PAGE_W - RIGHT, PAGE_H - 11 * mm, m.get("head_right", ""))
        self.setStrokeColor(colors.HexColor(RULE))
        self.setLineWidth(0.5)
        self.line(LEFT, PAGE_H - 13 * mm, PAGE_W - RIGHT, PAGE_H - 13 * mm)
        # spine tabs
        tabs = m["tabs"]
        y_top, y_bot = PAGE_H - 20 * mm, 20 * mm
        gap = 2.5
        h = (y_top - y_bot - gap * (len(tabs) - 1)) / len(tabs)
        for j, (idx, label) in enumerate(tabs):
            ty = y_top - (j + 1) * h - j * gap
            active = idx in secs
            self.setFillColor(colors.HexColor(LEDGER if active else SAGE_2))
            self.rect(0, ty, SPINE_W, h, stroke=0, fill=1)
            self.saveState()
            self.translate(SPINE_W / 2 + 2.8, ty + h / 2)
            self.rotate(90)
            self.setFillColor(colors.white if active else colors.HexColor(TEXT_2))
            self.setFont(F["c_semi"] if active else F["c_med"], 8.4)
            self.drawCentredString(0, 0, f"{idx:02d}   {label}")
            self.restoreState()
        # footer
        self.setFillColor(colors.HexColor(TEXT_2))
        self.setFont(F["r"], 7.6)
        self.drawString(LEFT, 9 * mm, "Confidential, for internal procurement use")
        self.drawRightString(PAGE_W - RIGHT, 9 * mm, f"Page {pg} of {total}")


# --------------------------------------------------------------------------
# Report
# --------------------------------------------------------------------------
def build_pdf(data, out_path):
    rep = data["report"]
    cur = rep.get("currency", "KWD")
    sups = data["suppliers"]
    boq = data["boq"]
    rec = data["_rec"]
    ranked = data["_ranked"]
    codes = data["_use_codes"]
    r = data.get("recommendation") or {}
    tmp = tempfile.mkdtemp(prefix="qe_")
    n = len(sups)
    pool = [s for s in sups if s["_eligible"]] or sups
    lowest = min(pool, key=lambda s: s["_eval_total"])
    highest = max(pool, key=lambda s: s["_eval_total"])
    spread = ((highest["_eval_total"] - lowest["_eval_total"]) / lowest["_eval_total"] * 100) if lowest["_eval_total"] else 0
    sav_avg = data["_avg_total"] - rec["_eval_total"]
    avg_pct = (abs(sav_avg) / data["_avg_total"] * 100) if data["_avg_total"] else 0
    n_elig = sum(1 for s in sups if s["_eligible"])

    def hdr_name(s, width=14):
        return s["_code"] if (codes or n > 4) else esc(trunc(s["_label"], width))

    def sup_cell(s, w=30):
        return P(f'<font name="{F["sc_semi"]}">{esc(s["_code"])}</font>&nbsp;&nbsp;{esc(trunc(s["name"], w))}', "td")

    # ---------------- cover ----------------
    figures = [(f"{n}", f"quotations received, {n_elig} technically eligible"),
               (money0(lowest["_eval_total"], cur), f"lowest {'compliant ' if n_elig < n else ''}offer, {trunc(lowest.get('short') or lowest['name'], 24)}")]
    figures.append((f"{avg_pct:.1f}%", ("below" if sav_avg >= 0 else "above") + f" the average of {data['_avg_basis']}"))
    if rep.get("budget"):
        b = num(rep["budget"])
        diff = b - rec["_eval_total"]
        figures.append((money0(abs(diff), cur), ("within budget of " if diff >= 0 else "over budget of ") + money0(b, cur)))
    else:
        figures.append((f"{spread:.1f}%", "price spread, highest to lowest " + ("eligible " if n_elig < n else "") + "offer"))
    rank_rows = [{"rank": s["_rank"], "name": s["name"], "score": s["_total_score"], "eligible": s["_eligible"]} for s in ranked[:5]]
    bottom_bits = [b for b in [("Prepared by " + rep["prepared_by"]) if rep.get("prepared_by") else "",
                               ("Requested by " + rep["department"]) if rep.get("department") else "",
                               "Currency " + cur] if b]
    cover = {"org": rep.get("organization", ""), "ref": rep.get("reference", ""),
             "date": rep.get("date") or date.today().isoformat(),
             "title": "Quotation evaluation", "subject": rep.get("subject", ""),
             "rec_name": rec["name"], "rec_total": f"{money(rec['_eval_total'], cur)} evaluated total",
             "rec_line": f"Ranked {rec['_rank']} of {n} on weighted score, price position {lrank(rec)}, "
                         f"technical status {STATUS_LABEL[rec['_tech_status']].lower()}.",
             "score": rec["_total_score"], "figures": figures, "ranking": rank_rows,
             "more": f"{n - 5} more offers ranked in section 05" if n > 5 else "",
             "bottom_left": "     ".join(bottom_bits)}

    # ---------------- takeaways ----------------
    ts = data.get("technical_summary") or {}
    verdict = ts.get("verdict")
    if not verdict:
        st_set = {s["_tech_status"] for s in sups}
        verdict = "identical" if st_set == {"compliant"} else ("material" if "non_compliant" in st_set else "minor")
    tech_take = {"identical": "The offers are technically identical, so the award is a commercial decision.",
                 "minor": "The offers are broadly comparable; minor deviations are noted below.",
                 "material": f"The offers differ materially; {n_elig} of {n} meet the specification."}.get(verdict)
    loaded_flip = any(s["_eligible"] and s is not lowest and s["_quoted_total_base"] < lowest["_eval_total"] for s in sups)
    com_take = (f"{lowest['name']} is the lowest {'compliant ' if n_elig < n else ''}offer at {money0(lowest['_eval_total'], cur)}"
                + (" once excluded scope is loaded" if loaded_flip else "")
                + f"; eligible offers spread {spread:.1f}% from lowest to highest.")
    timed = [s for s in sups if has_terms(s)]
    best_pay = max(sups, key=lambda s: s["_scores"]["payment"])
    if timed:
        adv_s = [s for s in timed if advance_share(s) > 0]
        pay_take = (f"{best_pay['name']} offers the safest terms. "
                    + (f"{len(adv_s)} of {n} offers ask for money before delivery, up to {money0(max(exposure(s) for s in adv_s), cur)}."
                       if adv_s else "No offer asks for payment before delivery."))
    else:
        pay_take = f"{best_pay['name']} offers the strongest payment terms."
    r1 = ranked[0]
    r2 = ranked[1] if n > 1 else None
    score_take = (f"{r1['name']} leads with {r1['_total_score']:.1f} points"
                  + (f", {r1['_total_score'] - r2['_total_score']:.1f} ahead of {r2['name']}." if r2 else "."))
    head = r.get("headline") or f"Proceed with {rec['name']}"
    notes = list(data.get("_auto_notes", [])) + list(data.get("notes") or [])
    clar = list(data.get("clarifications") or [])
    clar += [c for c in data.get("_auto_clar", []) if not any(c.split(":")[0] in x and ("warranty" in x.lower() if "warranty" in c else "deliver" in x.lower()) for x in clar)]

    tabs = [(1, "Brief"), (2, "Commercial"), (3, "Technical"), (4, "Payment"), (5, "Scoring"), (6, "Recommendation")]
    if notes or clar:
        tabs.append((7, "Notes"))

    story = [Spacer(1, 1), PageBreak()]

    # ---------------- 01 Brief ----------------
    story += section_head(1, "Brief", f"{n} quotation{'s' if n != 1 else ''} received; {n_elig} meet{'s' if n_elig == 1 else ''} the specification.")
    for para in data.get("brief") or []:
        story += [P(esc(para)), Spacer(1, 5)]
    story += H2("Quotations received")
    rows = [[P("", "th"), P("Supplier", "th"), P("Quote ref.", "th"), P("Date", "th"), P("Validity", "th"),
             P("Currency", "th_c"), P("Quoted total", "th_r")]]
    for s in sups:
        rows.append([P(s["_code"], "td_b"), P(esc(s["name"]), "td"), P(esc(s.get("quote_ref", "—")), "td"),
                     P(esc(s.get("quote_date", "—")), "td"), P(esc(s.get("validity", "—")), "td"),
                     P(esc(s.get("currency", cur)), "td_c"),
                     P(money(s["_quoted_total"], s.get("currency", cur), show_cur=False), "td_r")])
    story.append(ledger(rows, [10 * mm, 50 * mm, 27 * mm, 20 * mm, 27 * mm, 15 * mm, CONTENT_W - 149 * mm]))

    # ---------------- 02 Commercial ----------------
    story += section_head(2, "Commercial evaluation", com_take)
    rows = [[P("Supplier", "th"), P("Items", "th_r"), P("Discount", "th_r"), P("Charges", "th_r"),
             P("Tax", "th_r"), P("Loading", "th_r"), P(f"Evaluated ({cur})", "th_r"), P("vs L1", "th_r"), P("", "th_c")]]
    hl, extra = [], []
    for s in sorted(sups, key=lambda x: x["_eval_total"]):
        fx = num(s.get("fx_rate"), 1.0)
        charges = sum(num(c.get("amount")) for c in s.get("charges", [])) * fx
        adj = sum(num(a.get("amount")) for a in s["_adjustments"]) * fx
        rows.append([sup_cell(s, 28),
                     P(money(s["_subtotal"] * fx, cur, False), "td_r"),
                     P(money(-num(s.get("discount")) * fx, cur, False) if num(s.get("discount")) else "—", "td_r"),
                     P(money(charges, cur, False) if charges else "—", "td_r"),
                     P(money(num(s.get("tax")) * fx, cur, False) if num(s.get("tax")) else "—", "td_r"),
                     P(money(adj, cur, False) if adj else "—", "td_r"),
                     P(money(s["_eval_total"], cur, False), "td_rb"),
                     P("lowest" if s["_price_rank"] == 1 else f"{s['_var_lowest']:+.1f}%", "td_r"),
                     P(lrank(s), "td_cb")])
        if s is rec:
            hl.append(len(rows) - 1)
        if not s["_eligible"]:
            extra.append(("TEXTCOLOR", (0, len(rows) - 1), (-1, len(rows) - 1), colors.HexColor(TEXT_2)))
    story.append(ledger(rows, [47 * mm, 20 * mm, 15 * mm, 15 * mm, 13 * mm, 17 * mm, 22 * mm, 13 * mm, CONTENT_W - 162 * mm],
                        highlight_rows=hl))
    story += [Spacer(1, 3), P("Evaluated total = items − discount + charges + tax + loading, in " + cur +
                              ". Loading brings every offer to the same scope and is not a payable amount. "
                              "Brass marks the recommended offer.", "small")]
    p1 = os.path.join(tmp, "prices.png")
    sz = chart_prices(data, p1)
    story += [Spacer(1, 8), KeepTogether([P("Evaluated total by supplier", "h2"), chart_image(p1, sz)])]

    story += H2("Unit prices line by line", 40)
    story.append(P(f"Unit prices in {cur}; the lowest compliant price on each line is shaded.", "small"))
    story.append(Spacer(1, 4))
    groups = [sups] if n <= 6 else (lambda k: [sups[i:i + -(-n // k)] for i in range(0, n, -(-n // k))])(-(-n // 5))
    lows = {}
    for b in boq:
        iid = str(b["id"])
        cand = [num(s["_items"][iid]["unit_price"]) * num(s.get("fx_rate"), 1.0) for s in sups
                if s["_items"][iid].get("status") in ("compliant", "partial") and num(s["_items"][iid].get("unit_price")) > 0]
        lows[iid] = min(cand) if cand else None
    for gi, grp in enumerate(groups):
        g = len(grp)
        sup_w = 21 * mm if g <= 5 else 18 * mm
        desc_w = CONTENT_W - 8 * mm - 15 * mm - g * sup_w
        rows = [[P("#", "th"), P("Item", "th"), P("Qty", "th_c")] + [P(hdr_name(s), "th_r") for s in grp]]
        lowc, extra = [], []
        for b in boq:
            iid = str(b["id"])
            row = [P(esc(iid), "td_2"), P(esc(trunc(b.get("description", ""), 95)), "td"),
                   P(f"{num(b.get('qty'), 1):g} {esc(b.get('uom', ''))}", "td_c")]
            for j, s in enumerate(grp):
                it = s["_items"][iid]
                stt = it.get("status")
                u = None if stt == "not_quoted" or it.get("unit_price") in (None, "") else num(it["unit_price"]) * num(s.get("fx_rate"), 1.0)
                row.append(P("not quoted" if u is None else money(u, cur, False), "td_r" if u is not None else "td_2"))
                if u and lows[iid] is not None and abs(u - lows[iid]) < 1e-9 and stt in ("compliant", "partial"):
                    lowc.append((3 + j, len(rows)))
                if stt == "non_compliant":
                    extra.append(("TEXTCOLOR", (3 + j, len(rows)), (3 + j, len(rows)), colors.HexColor(RISK)))
            rows.append(row)
        rows.append([P("", "td"), P("Items subtotal", "td_b"), P("", "td")] +
                    [P(money(s["_subtotal"] * num(s.get("fx_rate"), 1.0), cur, False), "td_rb") for s in grp])
        extra.append(("LINEABOVE", (0, len(rows) - 1), (-1, len(rows) - 1), 1.1, colors.HexColor(INK)))
        if gi:
            story.append(Spacer(1, 7))
        story.append(ledger(rows, [8 * mm, desc_w, 15 * mm] + [sup_w] * g, extra=extra, low_cells=lowc))
    if data.get("_split"):
        sp = data["_split"]
        story += [Spacer(1, 6), P(f"Split-award check: buying each line from its lowest compliant bidder would cost "
                                   f"{money(sp['total'], cur)}, which is {money(abs(rec['_eval_total'] - sp['total']), cur)} "
                                   f"{'below' if rec['_eval_total'] >= sp['total'] else 'above'} the recommended single award, "
                                   f"spread across {len(sp['suppliers'])} suppliers. Weigh that against the extra purchase orders, "
                                   f"delivery coordination and warranty administration.", "body_2")]

    # ---------------- 03 Technical ----------------
    story += section_head(3, "Technical compliance", tech_take)
    if ts.get("headline"):
        story += [P(esc(ts["headline"])), Spacer(1, 3)]
    story += bullets(ts.get("details") or [], LEDGER)
    story.append(Spacer(1, 6))
    desc_w2 = max(52 * mm, CONTENT_W - 8 * mm - n * (17 * mm if n <= 6 else 12.5 * mm))
    sw2 = (CONTENT_W - 8 * mm - desc_w2) / n
    rows = [[P("#", "th"), P("Required item", "th")] + [P(hdr_name(s, 12), "th_c") for s in sups]]
    for b in boq:
        iid = str(b["id"])
        rows.append([P(esc(iid), "td_2"), P(esc(trunc(b.get("description", ""), 90)), "td")] +
                    [Harvey(s["_items"][iid].get("status", "compliant")) for s in sups])
    rows.append([P("", "td"), P("Compliance score", "td_b")] + [P(f"{s['_tech_score']:.0f}%", "td_cb") for s in sups])
    story.append(ledger(rows, [8 * mm, desc_w2] + [sw2] * n,
                        extra=[("LINEABOVE", (0, len(rows) - 1), (-1, len(rows) - 1), 1.1, colors.HexColor(INK))]))
    leg = Table([[Harvey("compliant", 4), P("Compliant", "small"), Harvey("partial", 4), P("Minor deviation", "small"),
                  Harvey("non_compliant", 4), P("Non-compliant", "small"), Harvey("not_quoted", 4), P("Not quoted", "small")]],
                colWidths=[6 * mm, 22 * mm, 6 * mm, 27 * mm, 6 * mm, 25 * mm, 6 * mm, 22 * mm], hAlign="LEFT")
    leg.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 1),
                             ("RIGHTPADDING", (0, 0), (-1, -1), 1)]))
    story += [Spacer(1, 4), leg]

    story += H2("What each supplier offered", 40)
    long_boq = len(boq) > 6
    rows = [[P("Supplier", "th"), P("Offered" + (" (lines that deviate)" if long_boq else ""), "th"), P("Status", "th"),
             P("Deviations and remarks", "th")]]
    for s in sups:
        ids = [str(b["id"]) for b in boq]
        shown = [i for i in ids if s["_items"][i].get("status") != "compliant"] if long_boq else ids
        offered = "<br/>".join(f'<font color="{TEXT_2}">{esc(iid)}</font>&nbsp; {esc(trunc(s["_items"][iid].get("offered", "—"), 70))}' for iid in shown)
        if long_boq:
            rest = len(ids) - len(shown)
            offered = (offered + "<br/>" if offered else "") + (f"<i>{'All' if not shown else 'Other'} {rest} lines as per BOQ</i>" if rest else "")
        remarks = [f'<font color="{TEXT_2}">{esc(str(b["id"]))}</font>&nbsp; {esc(s["_items"][str(b["id"])].get("remark"))}'
                   for b in boq if s["_items"][str(b["id"])].get("remark")]
        if s.get("technical_remark"):
            remarks.insert(0, esc(s["technical_remark"]))
        stt = s["_tech_status"]
        rows.append([sup_cell(s, 24), P(offered, "td"), Pill(STATUS_LABEL[stt], STATUS_COLOR[stt], STATUS_BG[stt]),
                     P("<br/>".join(remarks) or "—", "td")])
    story.append(ledger(rows, [38 * mm, 60 * mm, 28 * mm, CONTENT_W - 126 * mm]))

    # ---------------- 04 Payment ----------------
    story += section_head(4, "Payment and delivery", pay_take)
    rows = [[P("Supplier", "th"), P("Terms as quoted", "th"), P("Procurement view", "th"), P("Score", "th_c"),
             P("Delivery", "th"), P("Warranty", "th")]]
    for s in sorted(sups, key=lambda x: -x["_scores"]["payment"]):
        sc = s["_scores"]["payment"]
        band, col = pay_band(sc)
        rows.append([sup_cell(s, 22), P(esc(s.get("payment_terms", "Not stated")), "td"),
                     P(f'<font name="{F["sc_semi"]}" color="{col}">{band}.</font> {esc(s.get("payment_assessment", ""))}', "td"),
                     P(f"{sc:.0f}", "td_cb"),
                     P(esc(s.get("delivery_text") or (f"{num(s.get('lead_time_days')):g} days" if s.get('lead_time_days') is not None else "Not stated")), "td"),
                     P(esc(s.get("warranty_text") or (f"{num(s.get('warranty_months')):g} months" if s.get('warranty_months') is not None else "Not stated")), "td")])
    story.append(ledger(rows, [31 * mm, 30 * mm, 50 * mm, 11 * mm, 22 * mm, CONTENT_W - 144 * mm]))
    p2 = os.path.join(tmp, "cash.png")
    if timed:
        sz = chart_cash(data, p2)
        story += [Spacer(1, 9), KeepTogether([P("When money leaves and when goods arrive", "h2"),
                                              P("Each row starts at the purchase order. Red is cash paid before anything is "
                                                "delivered; the shaded stretch is how long that money is at risk.", "small"),
                                              Spacer(1, 3), chart_image(p2, sz)])]
    else:
        sz = chart_payment_scores(data, p2)
        story += [Spacer(1, 9), KeepTogether([P("Payment terms from the buyer's side", "h2"), chart_image(p2, sz)])]

    # ---------------- 05 Scoring ----------------
    story += section_head(5, "Weighted scoring", score_take)
    w = data["_weights"]
    wsum = sum(w.values()) or 1
    story.append(P("Each offer is scored 0-100 per criterion and weighted. Price: lowest eligible evaluated total ÷ the "
                   "supplier's total. Technical: share of BOQ lines compliant (minor deviation counts 60%). Payment: the "
                   "procurement rubric, where credit after delivery scores highest and full advance lowest. Delivery: "
                   "shortest lead time ÷ the supplier's. Warranty: the supplier's months ÷ the longest offered. Offers that "
                   "are not technically eligible rank after eligible ones.", "small"))
    story.append(Spacer(1, 7))

    def heat(v):
        steps = [(90, "#1F6F5C", "white"), (75, "#5FA28C", "white"), (55, "#A9CDBE", INK), (35, "#D6E6DF", INK), (-1, "#F1F5F3", INK)]
        for lim, bg, fg in steps:
            if v >= lim:
                return bg, fg
    hdr = [P("", "th_c"), P("Supplier", "th")] + [P(f"{SHORT_CRIT[k]}<br/>{w[k] / wsum * 100:.0f}%", "th_c") for k, _ in CRITERIA] + [P("Score", "th_c")]
    rows, extra, hl = [hdr], [], []
    for s in ranked:
        row = [P(str(s["_rank"]), "td_cb"),
               P(f'<font name="{F["sc_semi"]}">{esc(s["_code"])}</font>&nbsp;&nbsp;{esc(trunc(s["name"], 26))}'
                 + ("" if s["_eligible"] else f' <font color="{RISK}">not eligible</font>'), "td")]
        for j, (k, _) in enumerate(CRITERIA):
            v = s["_scores"][k]
            bg, fg = heat(v)
            row.append(P(f'<font color="{fg}">{v:.0f}</font>', "td_c"))
            extra.append(("BACKGROUND", (2 + j, len(rows)), (2 + j, len(rows)), colors.HexColor(bg)))
        row.append(P(f"{s['_total_score']:.1f}", "td_cb"))
        if s is rec:
            hl.append(len(rows))
        rows.append(row)
    extra.append(("GRID", (2, 1), (6, len(rows) - 1), 1.2, colors.white))
    story.append(ledger(rows, [10 * mm, CONTENT_W - 10 * mm - 6 * 19 * mm] + [19 * mm] * 6, extra=extra, highlight_rows=hl))
    p3 = os.path.join(tmp, "scores.png")
    sz = chart_scores(data, p3)
    story += [Spacer(1, 9), KeepTogether([P("How each score is built", "h2"), chart_image(p3, sz)])]
    p4 = os.path.join(tmp, "dots.png")
    dsz = chart_dots(data, p4)
    top3 = [s for s in ranked if s["_eligible"]][:3] or ranked[:3]
    side = [P("The leading offers, criterion by criterion", "h2"), Spacer(1, 2)]
    for s in top3:
        strengths = sorted(CRITERIA, key=lambda c: -s["_scores"][c[0]])
        best = [SHORT_CRIT[k].lower() for k, _ in strengths if s["_scores"][k] >= 90][:3]
        weak = [SHORT_CRIT[k].lower() for k, _ in strengths if s["_scores"][k] < 60][:2]
        txt = f'<font name="{F["semi"]}">{s["_rank"]}&nbsp;&nbsp;{esc(s["name"])}</font><br/>{s["_total_score"]:.1f} points, {money0(s["_eval_total"], cur)}.'
        if best:
            txt += f" Strongest on {', '.join(best)}."
        if weak:
            txt += f" Weaker on {', '.join(weak)}."
        side += [P(txt, "body_2"), Spacer(1, 5)]
    img_w = 88 * mm
    rt = Table([[Image(p4, width=img_w, height=img_w * dsz[1] / dsz[0]), side]], colWidths=[img_w + 4 * mm, CONTENT_W - img_w - 4 * mm])
    rt.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    story += [Spacer(1, 6), KeepTogether(rt)]

    # ---------------- 06 Recommendation ----------------
    story += section_head(6, "Recommendation", head)
    inner = [P("Recommended for award", "verdict_k"), Spacer(1, 2), P(esc(rec["name"]), "verdict_name"), Spacer(1, 3),
             P(f"Evaluated total {money(rec['_eval_total'], cur)}, weighted score {rec['_total_score']:.1f} of 100, "
               f"ranked {rec['_rank']} of {n}.", "verdict_line")]
    if r.get("summary"):
        inner += [Spacer(1, 5), P(esc(r["summary"]))]
    if r.get("justification"):
        inner += [Spacer(1, 6), P("Why", "h2")] + bullets(r["justification"])
    panel = Table([["", inner]], colWidths=[3.2 * mm, CONTENT_W - 3.2 * mm])
    panel.setStyle(TableStyle([("BACKGROUND", (0, 0), (0, 0), colors.HexColor(BRASS)),
                               ("BACKGROUND", (1, 0), (1, 0), colors.HexColor(BRASS_PALE)),
                               ("LEFTPADDING", (1, 0), (1, 0), 12), ("RIGHTPADDING", (1, 0), (1, 0), 12),
                               ("TOPPADDING", (0, 0), (-1, -1), 11), ("BOTTOMPADDING", (0, 0), (-1, -1), 11),
                               ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story.append(panel)
    story += H2("Ranking of offers")
    notes_map = {k.strip().lower(): v for k, v in (r.get("ranking_notes") or {}).items()}
    rows = [[P("", "th_c"), P("Supplier", "th"), P(f"Evaluated ({cur})", "th_r"), P("Score", "th_c"), P("Position", "th")]]
    hl = []
    for s in ranked:
        reason = notes_map.get(s["name"].strip().lower()) or notes_map.get(str(s.get("short", "")).strip().lower()) or ""
        rows.append([P(str(s["_rank"]), "td_cb"), sup_cell(s, 40), P(money(s["_eval_total"], cur, False), "td_r"),
                     P(f"{s['_total_score']:.1f}", "td_c"), P(esc(reason) or "—", "td")])
        if s is rec:
            hl.append(len(rows) - 1)
    story.append(ledger(rows, [10 * mm, 50 * mm, 25 * mm, 13 * mm, CONTENT_W - 98 * mm], highlight_rows=hl))
    neg, cond = r.get("negotiation_points") or [], r.get("conditions") or []
    if neg or cond:
        colw = (CONTENT_W - 8 * mm) / 2
        left = [P("Negotiate before the PO", "h2")] + bullets(neg, LEDGER) if neg else []
        right = [P("Conditions and next steps", "h2")] + bullets(cond, LEDGER) if cond else []
        two = Table([[left, "", right]], colWidths=[colw, 8 * mm, colw])
        two.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                 ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                                 ("LINEABOVE", (0, 0), (0, 0), 1.1, colors.HexColor(INK)),
                                 ("LINEABOVE", (2, 0), (2, 0), 1.1, colors.HexColor(INK)),
                                 ("TOPPADDING", (0, 0), (-1, -1), 5)]))
        story += [CondPageBreak(45 * mm), Spacer(1, 12), two]

    # ---------------- 07 Notes ----------------
    if notes or clar:
        story += section_head(7, "Notes and clarifications",
                              f"{len(notes)} observation{'s' if len(notes) != 1 else ''} and {len(clar)} question{'s' if len(clar) != 1 else ''} for suppliers before award.")
        if notes:
            story += [P("Observations and risks", "h2")] + bullets(notes, CAUTION)
        if clar:
            story += H2("Clarifications to request", 25) + bullets(clar, LEDGER)

    # ---------------- Sign-off ----------------
    appr = data.get("approvals", ["Prepared by (Procurement)", "Reviewed by", "Approved by"])
    if appr:
        cells_top, cells_bot = [], []
        for a in appr[:4]:
            role = a.get("role", "") if isinstance(a, dict) else str(a)
            name = a.get("name", "") if isinstance(a, dict) else ""
            cells_top.append(P(esc(name), "body") if name else "")
            cells_bot.append([P(esc(role), "td_b"), P("Name, signature and date", "small")])
        k = len(cells_top)
        gap = 8 * mm
        cw = (CONTENT_W - gap * (k - 1)) / k
        row1, row2, widths = [], [], []
        for i in range(k):
            row1.append(cells_top[i])
            row2.append(cells_bot[i])
            widths.append(cw)
            if i < k - 1:
                row1.append("")
                row2.append("")
                widths.append(gap)
        t = Table([row1, row2], colWidths=widths, rowHeights=[16 * mm, None])
        cmds = [("VALIGN", (0, 0), (-1, 0), "BOTTOM"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]
        for i in range(0, 2 * k - 1, 2):
            cmds.append(("LINEABOVE", (i, 1), (i, 1), 0.9, colors.HexColor(INK)))
        t.setStyle(TableStyle(cmds))
        story += [CondPageBreak(50 * mm), Spacer(1, 16), KeepTogether([P("Sign-off", "h2"), Spacer(1, 2), t])]

    meta = {"cover": cover, "subject": rep.get("subject", ""), "tabs": tabs,
            "head_right": "Quotation evaluation" + (f"   {rep['reference']}" if rep.get("reference") else "")}
    doc = SimpleDocTemplate(out_path, pagesize=A4, leftMargin=LEFT, rightMargin=RIGHT,
                            topMargin=18 * mm, bottomMargin=16 * mm,
                            title="Quotation evaluation" + (" - " + rep["subject"] if rep.get("subject") else ""),
                            author=rep.get("prepared_by") or "Procurement")
    doc.build(story, canvasmaker=lambda *a, **k: DossierCanvas(*a, meta=meta, **k))
    return out_path


def preview(data):
    cur = data["report"].get("currency", "KWD")
    print(f"{'Rank':<5}{'Supplier':<34}{'Eval total':>16}{'L#':>4}{'Price':>7}{'Tech':>6}{'Pay':>6}{'Deliv':>7}{'Warr':>6}{'Score':>8}  Eligible")
    for s in data["_ranked"]:
        sc = s["_scores"]
        print(f"{s['_rank']:<5}{trunc(s['name'], 32):<34}{money(s['_eval_total'], cur, False):>16}{lrank(s):>4}"
              f"{sc['price']:>7.1f}{sc['technical']:>6.0f}{sc['payment']:>6.0f}{sc['delivery']:>7.1f}{sc['warranty']:>6.0f}"
              f"{s['_total_score']:>8.1f}  {'yes' if s['_eligible'] else 'NO'}")
    print(f"\nAverage evaluated total: {money(data['_avg_total'], cur)}")
    if data.get("_split"):
        print(f"Split award (lowest compliant per line): {money(data['_split']['total'], cur)} across {', '.join(data['_split']['suppliers'])}")
    print(f"Recommended (current): {data['_rec']['name']}")
    if data["_warnings"]:
        print("\nWARNINGS:")
        for w in data["_warnings"]:
            print(" -", w)


def main():
    ap = argparse.ArgumentParser(description="Build a quotation evaluation PDF from JSON.")
    ap.add_argument("data", help="path to evaluation JSON")
    ap.add_argument("-o", "--out", help="output PDF path")
    ap.add_argument("--preview", action="store_true", help="print computed scores and warnings only")
    a = ap.parse_args()
    with open(a.data, encoding="utf-8") as f:
        data = json.load(f)
    data = evaluate(data)
    preview(data)
    if a.preview:
        return
    out = a.out or "Quotation_Evaluation.pdf"
    build_pdf(data, out)
    print(f"\nPDF written: {out}")


if __name__ == "__main__":
    main()
