"""KPIs, machine/supplier/quality analytics and the what-if comparison.

Money values use the FICTIONAL assumptions in ASSUME. They are inputs, not measurements.
"""
from __future__ import annotations

import math
import re

from .engine import ALPHA, DAY, GAUGE, H, NOM, TOL, classify_all, mine, simulate

ASSUME = {
    "promiseDays": 7, "workHoursPerDay": 24,
    "rate": {"CNC": 1500, "Grinder": 1200, "QC": 600},
    "materialPerBatch": 30000, "latePenaltyPerDay": 5000,
    "invest": {"lathes": 4500000, "qwait": 3000000, "cal": 150000, "cool": 200000, "dual": 0, "qrev": 50000, "skip": 20000},
}
PRODUCTION = {"CNC Turning", "Grinding", "Rework (Regrinding)", "Replacement Batch Turning"}
LEVERS = [
    {"k": "lathes", "on": 3, "t": "Add a third CNC lathe", "d": "Scheduling wait −40%, jobs spread over 3 lathes"},
    {"k": "qwait", "on": 0.5, "t": "Add a second inspection bench (CMM)", "d": "Halves the queue before Final Inspection"},
    {"k": "cal", "on": 0, "t": "Replace vernier calipers with micrometers", "d": "Gauge error ±0.012 → ±0.004 mm"},
    {"k": "cool", "on": True, "t": "Cooling buffer before measuring", "d": "Parts measured at 22 °C instead of up to 35 °C"},
    {"k": "dual", "on": True, "t": "Improve supplier delivery (dual-source)", "d": "Slowest supplier's delay risk drops to the best level"},
    {"k": "qrev", "on": 0.06, "t": "Standard costing template at RFQ", "d": "Quotation revisions 18% → 6% of orders"},
    {"k": "skip", "on": 0, "t": "Prevent inspection bypass", "d": "Final Inspection becomes a hard gate"},
]


def rate_of(res):
    res = res or ""
    if "CNC" in res:
        return ASSUME["rate"]["CNC"]
    if "Grinder" in res:
        return ASSUME["rate"]["Grinder"]
    if res.startswith("QC"):
        return ASSUME["rate"]["QC"]
    return 0


def _avg(a):
    return sum(a) / len(a) if a else 0.0


def _busy_hours(ev, i, lifecycle):
    """Hours a resource worked on event i: processing time if the log has start times, else the gap."""
    e = ev[i]
    if lifecycle:
        return max(0.0, (e["ts"] - e.get("start", e["ts"])) / H)
    return (e["ts"] - ev[i - 1]["ts"]) / H


def case_facts(c, lifecycle):
    ev = c["events"]
    po = next((e for e in ev if e["act"] == "PO Received"), None)
    disp = next((e for e in reversed(ev) if e["act"] == "Dispatched"), None)
    promised = po["ts"] + ASSUME["promiseDays"] * DAY if po else None
    late = max(0.0, (disp["ts"] - promised) / DAY) if promised and disp else 0.0
    fi = next((i for i, e in enumerate(ev) if e["act"] == "Final Inspection"), -1)
    inspected = fi >= 0
    first_pass = inspected and fi + 1 < len(ev) and ev[fi + 1]["act"] == "Inspection Passed"
    cost, mh = ASSUME["materialPerBatch"], 0.0
    for i in range(1, len(ev)):
        r = rate_of(ev[i]["res"])
        if r:
            h = _busy_hours(ev, i, lifecycle)
            cost += h * r
            if ev[i]["act"] in PRODUCTION:
                mh += h
    scrapped = any(e["act"] == "Scrapped" for e in ev)
    if scrapped:
        cost += ASSUME["materialPerBatch"]
    cost += late * ASSUME["latePenaltyPerDay"]
    turning = next((e for e in ev if e["act"] == "CNC Turning"), None)
    ops = []
    for e in ev:
        res = e.get("res") or ""
        if res.startswith("QC-") and res != "QC-CMM" and res[3:] not in ops:
            ops.append(res[3:])
    return {"po": po["ts"] if po else None, "promised": promised, "disp": disp["ts"] if disp else None, "late": late,
            "onTime": (disp["ts"] <= promised) if (promised and disp) else None, "inspected": inspected,
            "firstPass": first_pass, "rework": any(e["act"] == "Rework (Regrinding)" for e in ev),
            "scrapped": scrapped, "cost": cost, "machineHours": mh,
            "stage": "Dispatched" if disp else ev[-1]["act"],
            "lathe": (turning or {}).get("res") or "—", "ops": ops}


def analyse(S: dict) -> dict:
    lifecycle = S.get("lifecycle", False)
    C = [{**c, **case_facts(c, lifecycle)} for c in S["cases"]]
    n = len(C)
    insp = [c for c in C if c["inspected"]]
    t0 = min(c["events"][0]["ts"] for c in C)
    t1 = max(c["events"][-1]["ts"] for c in C)
    span_d = max(1.0, (t1 - t0) / DAY)
    disp = [c for c in C if c["disp"]]
    on_t = [c for c in disp if c["onTime"]]
    # machines
    M = {}
    for c in C:
        ev = c["events"]
        for i in range(1, len(ev)):
            e = ev[i]
            res = e.get("res") or ""
            if not re.search(r"CNC|Grinder", res):
                continue
            m = M.setdefault(res, {"name": res, "busy": 0.0, "jobs": set(), "breakdowns": 0, "repairH": 0.0, "downH": 0.0})
            h = _busy_hours(ev, i, lifecycle)
            if e["act"] in PRODUCTION:
                m["busy"] += h
                m["jobs"].add(c["id"])
            if e["act"] == "Machine Breakdown":
                m["breakdowns"] += 1
                m["downH"] += h
            if e["act"] == "Machine Repaired":
                m["repairH"] += h
                m["downH"] += h
    avail = span_d * ASSUME["workHoursPerDay"]
    machines = sorted([{"name": m["name"], "busy": m["busy"], "util": 100 * m["busy"] / avail, "jobs": len(m["jobs"]),
                        "breakdowns": m["breakdowns"], "downH": m["downH"],
                        "mtbf": m["busy"] / m["breakdowns"] if m["breakdowns"] else None,
                        "mttr": m["repairH"] / m["breakdowns"] if m["breakdowns"] else None,
                        "perWeek": 7 * len(m["jobs"]) / span_d} for m in M.values()], key=lambda x: x["name"])
    # suppliers
    SP = {}
    for c in C:
        ev = c["events"]
        o = next((i for i, e in enumerate(ev) if e["act"] == "Material Ordered"), -1)
        r = next((i for i, e in enumerate(ev) if i > o and e["act"] == "Material Received"), -1) if o >= 0 else -1
        if o < 0 or r < 0:
            continue
        s = SP.setdefault(c["sup"], {"name": c["sup"], "n": 0, "del": [], "late": 0, "rej": 0, "lead": []})
        h = (ev[r]["ts"] - ev[o]["ts"]) / H
        s["n"] += 1
        s["del"].append(h)
        if h > 48:
            s["late"] += 1
        if any(e["act"] == "Material Rejected" for e in ev):
            s["rej"] += 1
        s["lead"].append(c["lead"])
    suppliers = sorted([{"name": s["name"], "n": s["n"], "avgDel": _avg(s["del"]), "onTime": 100 * (s["n"] - s["late"]) / s["n"],
                         "late": s["late"], "rej": s["rej"], "lead": _avg(s["lead"])} for s in SP.values()],
                       key=lambda x: -x["onTime"])
    # quality
    q = S.get("q") or []
    fails = [r for r in q if r["naive"] == "FAIL"]
    fps = [r for r in fails if r["truth"] == "GOOD_PART"]
    gauges = []
    for g, sd in GAUGE.items():
        rr = [x for x in q if x["gauge"] == g]
        f = [x for x in rr if x["naive"] == "FAIL"]
        fp = [x for x in f if x["truth"] == "GOOD_PART"]
        U = 2 * math.sqrt(sd ** 2 + (ALPHA * NOM) ** 2)
        gauges.append({"g": g, "n": len(rr), "fail": len(f), "fp": len(fp), "fpShare": 100 * len(fp) / len(f) if f else 0,
                       "U": U, "ratio": (2 * TOL) / (2 * U)})
    # weekly trend
    wk = {}
    for c in C:
        wk.setdefault(int((c["events"][0]["ts"] - t0) // (7 * DAY)), []).append(c)
    weeks = [{"w": w, "n": len(wk[w]), "lead": _avg([c["lead"] for c in wk[w]]),
              "onTime": 100 * sum(1 for c in wk[w] if c["onTime"]) / max(1, sum(1 for c in wk[w] if c["disp"]))}
             for w in sorted(wk)]
    mid = t0 + (t1 - t0) / 2

    def half(A):
        return {"lead": _avg([c["lead"] for c in A]),
                "onTime": 100 * sum(1 for c in A if c["onTime"]) / max(1, sum(1 for c in A if c["disp"])),
                "fpy": 100 * sum(1 for c in A if c["firstPass"]) / max(1, sum(1 for c in A if c["inspected"]))}

    ni = max(1, len(insp))
    k = {"orders": n, "throughput": 7 * len(disp) / span_d, "lead": _avg([c["lead"] for c in C]),
         "onTime": 100 * len(on_t) / max(1, len(disp)), "util": _avg([m["util"] for m in machines]),
         "fpy": 100 * sum(1 for c in insp if c["firstPass"]) / ni,
         "rework": 100 * sum(1 for c in insp if c["rework"]) / ni,
         "scrap": 100 * sum(1 for c in insp if c["scrapped"]) / ni,
         "reject": 100 * len(fails) / len(q) if q else 0, "delay": sum(c["late"] for c in C),
         "cost": sum(c["cost"] for c in C), "fp": len(fps), "spanD": span_d,
         "h1": half([c for c in C if c["events"][0]["ts"] < mid]), "h2": half([c for c in C if c["events"][0]["ts"] >= mid]),
         "late": sum(1 for c in C if c["onTime"] is False)}
    return {"C": C, "k": k, "machines": machines, "suppliers": suppliers, "gauges": gauges, "weeks": weeks,
            "nFails": len(fails), "nFps": len(fps), "fpsWarm": sum(1 for r in fps if r["temp"] >= 30)}


def build(ev, q):
    """Full analysis of an event list + classified inspections."""
    S = mine(ev)
    S["q"] = q
    return S, analyse(S)


def measure(p: dict) -> dict:
    """Simulate with params p and return the what-if summary."""
    ev, insp = simulate(p)
    S, A = build(ev, classify_all(insp))
    leads = sorted(c["lead"] for c in A["C"])
    return {"lead": A["k"]["lead"], "p90": leads[int(len(leads) * .9)], "ontime": A["k"]["onTime"],
            "loops": sum(l["hours"] for l in S["loops"]),
            "fp": next((l["hours"] for l in S["loops"] if l["name"].startswith("False")), 0.0),
            "rework": sum(1 for c in A["C"] if c["rework"]), "scrap": sum(1 for c in A["C"] if c["scrapped"]),
            "cost": A["k"]["cost"], "skipped": sum(1 for c in S["cases"] if "SKIPPED" in c["dev"]),
            "thru": A["k"]["throughput"], "spanD": A["k"]["spanD"], "n": len(A["C"]), "loopRows": S["loops"]}


def apply_levers(p, keys):
    q = dict(p)
    for l in LEVERS:
        if l["k"] in keys:
            q[l["k"]] = l["on"]
    return q


def whatif(base: dict, keys: list[str], each: bool = True) -> dict:
    keys = [k for k in keys if any(l["k"] == k for l in LEVERS)]
    A = measure(base)
    B = measure(apply_levers(base, keys))
    inv = sum(ASSUME["invest"][k] for k in keys)
    save = (A["cost"] - B["cost"]) * 365 / A["spanD"]
    out = {"base": A, "proposed": B, "invest": inv, "savePerYear": save,
           "paybackMonths": 12 * inv / save if save > 0 and inv > 0 else None,
           "roi": 100 * (save - inv) / inv if inv > 0 else None, "levers": keys}
    if each:
        out["each"] = sorted([{"k": l["k"], "t": l["t"], "v": A["lead"] - measure(apply_levers(base, [l["k"]]))["lead"]}
                              for l in LEVERS], key=lambda x: -x["v"])
    return out
