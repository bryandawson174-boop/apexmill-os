"""
ApexMill OS engine: the single source of truth for simulation, process mining,
conformance and the QC classifier. The web app only renders what this returns.

All data produced by `simulate` is FICTIONAL (a modelled CNC shaft line).
Timestamps are milliseconds since the Unix epoch (UTC), the format the web app uses.

Event lifecycle: every event has `start` and `ts` (end).
  - work steps (turning, grinding, inspection...): start -> ts is processing time
  - milestones (customer approval, supplier delivery, scheduling, pickup): start == ts,
    so the whole gap before them counts as waiting
  - the queue for the single inspection bench is waiting before Final Inspection starts
Imported logs with one timestamp per event get start == ts (waiting and processing
cannot be separated; the app says so).
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from datetime import datetime, timezone

NOM, TOL, ALPHA, REFT = 25.000, 0.020, 11.5e-6, 20.0
GAUGE = {"Vernier caliper": 0.012, "Micrometer": 0.004, "CMM": 0.001}
OPS = ["Arun", "Divya", "Karthik", "Meena", "Suresh"]
SUP = ["Sri Steels", "Kovai Metals", "Raja Alloys"]
EXPECTED = ["RFQ Received", "Quotation Prepared", "Quotation Approved", "PO Received", "Process Planning",
            "Material Ordered", "Material Received", "Incoming Material Inspection", "Production Scheduled",
            "CNC Turning", "Grinding", "Final Inspection", "Inspection Passed", "Packing", "Dispatched"]
UNPLANNED = {"Inspection Failed", "Re-measurement", "Rework (Regrinding)", "Scrapped", "Machine Breakdown",
             "Machine Repaired", "Material Rejected", "Material Re-ordered", "Quotation Revised",
             "Replacement Batch Turning"}
MILESTONES = {"RFQ Received", "Quotation Approved", "PO Received", "Material Received", "Production Scheduled",
              "Dispatched"}
FPW = ["warm", "burr", "jumped", "not zeroed", "chips", "no time to let"]
DEFW = ["consistently", "taper", "3 positions", "clearly out", "worn"]
H = 3600e3
DAY = 864e5
T0 = datetime(2026, 10, 1, 9, tzinfo=timezone.utc).timestamp() * 1000

DEFAULT_PARAMS = {"n": 150, "dly": 0.20, "cal": 0.50, "warm": 0.40, "skip": 0.35, "seed": 7}

M32 = 0xFFFFFFFF


def _imul(a, b):
    return (a * b) & M32


class RNG:
    """mulberry32, bit-identical to the JavaScript version the first web app used."""

    def __init__(self, seed: int):
        self.s = seed & M32

    def reseed(self, seed: int):
        self.s = seed & M32

    def __call__(self) -> float:
        self.s = (self.s + 0x6D2B79F5) & M32
        s = self.s
        t = _imul(s ^ (s >> 15), 1 | s)
        t = ((t + _imul(t ^ (t >> 7), 61 | t)) & M32) ^ t
        return ((t ^ (t >> 14)) & M32) / 4294967296

    def U(self, a, b):
        return a + (b - a) * self()

    def pick(self, arr):
        return arr[math.floor(self() * len(arr))]

    def N(self, m, s):
        u = v = 0.0
        while not u:
            u = self()
        while not v:
            v = self()
        return m + s * math.sqrt(-2 * math.log(u)) * math.cos(2 * math.pi * v)

    def gamma26(self):
        return (-math.log(1 - self()) - math.log(1 - self())) * 6


def mk_note(r: RNG, g, temp, fps, bad):
    b = ["Measured with " + g.lower() + "."]
    if temp >= 30:
        b.append(r.pick(["Part still warm after grinding.", "Checked right after grinding, part warm to touch.",
                         "No time to let part cool, line was waiting."]))
    if fps:
        b.append(r.pick(["Small burr on the edge where I measured.", "Reading jumped between two values.",
                         "Gauge not zeroed since morning.", "Chips on the measuring face."]))
    if bad:
        b.append(r.pick(["Diameter consistently oversize all around.", "Visible taper along the length.",
                         "Same reading at 3 positions, clearly out.", "Grinding wheel looked worn."]))
    if len(b) == 1:
        b.append("Nothing unusual.")
    return " ".join(b)


def simulate(p: dict):
    """Simulate p['n'] orders. Same seed + params -> identical output (common random numbers per order)."""
    p = {**DEFAULT_PARAMS, **p}
    r = RNG(int(p["seed"]))
    ev, insp = [], []
    dly = p["dly"]
    sup_delay = {"Sri Steels": dly * 0.5,
                 "Kovai Metals": dly * 0.5 if p.get("dual") else min(0.95, dly * 1.75),
                 "Raja Alloys": dly * 0.75}
    qrev = p.get("qrev", 0.18)
    qwait = p.get("qwait", 1)
    three = p.get("lathes") == 3
    base_seed = int(p["seed"]) * 7919

    for i in range(int(p["n"])):
        r.reseed(base_seed + i * 104729)
        cid = f"ORD-{1001 + i}"
        st = {"t": T0 + r.U(0, 24 * 45) * H}
        sup = r.pick(SUP)
        exp = r() < 0.12

        def add(a, h, res):
            start = st["t"]
            st["t"] += max(0.05, h) * H
            ev.append({"case": cid, "act": a, "start": st["t"] if a in MILESTONES else start, "ts": st["t"],
                       "res": res, "sup": sup, "exp": exp})

        add("RFQ Received", 0, "Sales")
        add("Quotation Prepared", r.U(4, 30), "Estimator")
        while r() < qrev:
            add("Quotation Revised", r.U(8, 40), "Estimator")
        add("Quotation Approved", r.U(6, 72), "Customer")
        add("PO Received", r.U(2, 24), "Customer")
        add("Process Planning", r.U(3, 10), "Engineering")
        add("Material Ordered", r.U(1, 6), "Purchase")
        add("Material Received", r.U(24, 48) + (r.U(48, 120) if r() < sup_delay[sup] else 0), sup)
        add("Incoming Material Inspection", r.U(1, 4), "QC")
        if r() < 0.06:
            add("Material Rejected", r.U(.2, 1), "QC")
            add("Material Re-ordered", r.U(1, 4), "Purchase")
            add("Material Received", r.U(36, 72), sup)
            add("Incoming Material Inspection", r.U(1, 4), "QC")
        lathes = ["CNC-Lathe-1", "CNC-Lathe-2", "CNC-Lathe-3"] if three else ["CNC-Lathe-1", "CNC-Lathe-2"]
        mach = r.pick(lathes)
        add("Production Scheduled", r.U(2, 24) * (.3 if exp else 1) * (0.6 if three else 1), "Planning")
        add("CNC Turning", r.U(6, 16), mach)
        if r() < (0.16 if mach == "CNC-Lathe-2" else 0.07):
            add("Machine Breakdown", r.U(.5, 3), mach)
            add("Machine Repaired", r.U(4, 20), mach)
            add("CNC Turning", r.U(2, 6), mach)
        add("Grinding", r.U(4, 10), "Grinder-1")
        if exp and r() < p["skip"]:
            add("Packing", r.U(1, 3), "Stores")
            add("Dispatched", r.U(2, 12), "Logistics")
            continue
        r.reseed(base_seed + i * 104729 + 50021)
        dev, k = r.N(0, 0.011), 0
        while True:
            k += 1
            st["t"] += r.gamma26() * qwait * H          # queue for the single inspection bench
            x = r()
            g = "Vernier caliper" if x < p["cal"] else ("Micrometer" if x < p["cal"] + (1 - p["cal"]) * 0.7 else "CMM")
            temp = r.pick([31, 33, 35]) if r() < p["warm"] else r.pick([24, 25, 26, 27])
            if p.get("cool") and temp >= 30:
                add("Cooling Buffer", 0.75, "QC")
                temp = 22
            fps = r() < 0.35
            therm = (temp - REFT) * ALPHA * NOM
            meas = NOM + dev + therm + r.N(0, GAUGE[g]) + (((-1 if r() < .5 else 1) * r.U(.006, .014)) if fps else 0)
            bad, fail, op = abs(dev) > TOL, abs(meas - NOM) > TOL, r.pick(OPS)
            add("Final Inspection", r.U(.5, 1.5), "QC-" + op)
            insp.append({"case": cid, "attempt": k, "gauge": g, "temp": temp, "meas": float(f"{meas:.4f}"),
                         "dev": float(f"{meas - NOM:.4f}"), "naive": "FAIL" if fail else "PASS",
                         "truth": "TRUE_DEFECT" if bad else "GOOD_PART", "note": mk_note(r, g, temp, fps, bad),
                         "op": op})
            if not fail:
                add("Inspection Passed", r.U(.1, .5), "QC")
                break
            add("Inspection Failed", r.U(.1, .5), "QC")
            if not bad:
                add("Re-measurement", r.U(2, 8), "QC-CMM")
                add("Inspection Passed", r.U(.1, .5), "QC")
                break
            if dev > TOL and k < 3:
                add("Rework (Regrinding)", r.U(3, 8), "Grinder-1")
                dev = r.N(.004, .006)
                continue
            add("Scrapped", r.U(.2, 1), "QC")
            add("Replacement Batch Turning", r.U(8, 16), "CNC-Lathe-2")
            add("Grinding", r.U(4, 10), "Grinder-1")
            dev = r.N(0, .008)
            if k >= 4:
                add("Inspection Passed", r.U(.1, .5), "QC")
                break
        r.reseed(base_seed + i * 104729 + 90001)
        add("Packing", r.U(1, 4), "Stores")
        add("Dispatched", r.U(2, 24), "Logistics")
    return ev, insp


# ======================= conformance =======================
def conform(acts: list[str]) -> dict:
    """Align a trace with the designed process (longest common subsequence)."""
    m, n = len(acts), len(EXPECTED)
    L = [[0] * (n + 1) for _ in range(m + 1)]
    for i in range(1, m + 1):
        for j in range(1, n + 1):
            L[i][j] = L[i - 1][j - 1] + 1 if acts[i - 1] == EXPECTED[j - 1] else max(L[i - 1][j], L[i][j - 1])
    sync = L[m][n]
    missing, extra = n - sync, m - sync
    fitness = round(sync / (sync + missing + extra * 0.5), 3)
    s = set(acts)
    reasons = []
    if "Final Inspection" not in s:
        reasons.append("Final inspection SKIPPED")
    for act, txt in [("Re-measurement", "False-positive re-measure"), ("Rework (Regrinding)", "Rework loop"),
                     ("Scrapped", "Scrap + replacement"), ("Quotation Revised", "Quotation revised"),
                     ("Material Rejected", "Material rejected"), ("Machine Breakdown", "Machine breakdown")]:
        if act in s:
            reasons.append(txt)
    if not reasons and (missing or extra):
        reasons.append("Other deviation")
    return {"fitness": fitness, "missing": missing, "extra": extra, "fits": not missing and not extra,
            "dev": ", ".join(reasons) or "Follows expected process"}


# ======================= process mining =======================
LOOP_GROUPS = {"False-positive re-measurement": ["Re-measurement"], "Rework (regrinding)": ["Rework (Regrinding)"],
               "Scrap + replacement": ["Scrapped", "Replacement Batch Turning"],
               "Quotation revisions": ["Quotation Revised"],
               "Machine breakdown": ["Machine Breakdown", "Machine Repaired"],
               "Rejected material": ["Material Rejected", "Material Re-ordered"]}


def group_cases(ev):
    cases = defaultdict(list)
    for e in ev:
        cases[e["case"]].append(e)
    for c in cases.values():
        c.sort(key=lambda e: (e["ts"], e.get("start", e["ts"])))
    return cases


def mine(ev: list[dict]) -> dict:
    cases = group_cases(ev)
    edges, waits = {}, {}
    starts, ends, variants = Counter(), Counter(), Counter()
    rows = []
    for cid, c in cases.items():
        acts = [e["act"] for e in c]
        starts[acts[0]] += 1
        ends[acts[-1]] += 1
        for i in range(1, len(c)):
            prev, cur = c[i - 1], c[i]
            gap = (cur["ts"] - prev["ts"]) / H
            wait = max(0.0, (cur.get("start", cur["ts"]) - prev["ts"]) / H)
            proc = max(0.0, (cur["ts"] - cur.get("start", cur["ts"])) / H)
            e = edges.setdefault((prev["act"], cur["act"]), {"from": prev["act"], "to": cur["act"], "count": 0, "sum": 0.0})
            e["count"] += 1
            e["sum"] += gap
            a = waits.setdefault(cur["act"], {"act": cur["act"], "n": 0, "sum": 0.0, "max": 0.0, "wait": 0.0, "proc": 0.0})
            a["n"] += 1
            a["sum"] += gap
            a["max"] = max(a["max"], gap)
            a["wait"] += wait
            a["proc"] += proc
        variants[" → ".join(acts)] += 1
        rows.append({"id": cid, "acts": acts, "lead": (c[-1]["ts"] - c[0]["ts"]) / DAY, "sup": c[0].get("sup") or "—",
                     "exp": bool(c[0].get("exp")), "events": c, **conform(acts)})
    E = [{**e, "mean": e["sum"] / e["count"], "total": e["sum"]} for e in edges.values()]
    W = sorted([{**a, "mean": a["sum"] / a["n"], "meanWait": a["wait"] / a["n"], "meanProc": a["proc"] / a["n"]}
                for a in waits.values()], key=lambda a: -a["mean"])
    V = sorted([{"v": v, "n": n, "steps": len(v.split(" → "))} for v, n in variants.items()], key=lambda x: -x["n"])
    loops = []
    for name, acts in LOOP_GROUPS.items():
        h, ids, n = 0.0, set(), 0
        for c in rows:
            evs = c["events"]
            for i in range(1, len(evs)):
                if evs[i]["act"] in acts:
                    h += (evs[i]["ts"] - evs[i - 1]["ts"]) / H
                    ids.add(c["id"])
                    n += 1
        loops.append({"name": name, "orders": len(ids), "events": n, "hours": h})
    loops.sort(key=lambda l: -l["hours"])
    lifecycle = any(e.get("start", e["ts"]) != e["ts"] for e in ev)
    return {"cases": rows, "E": E, "W": W, "V": V, "loops": loops, "starts": list(starts.items()),
            "ends": list(ends.items()), "nEvents": len(ev), "lifecycle": lifecycle}


# ======================= QC classifier =======================
def guard(g, temp, meas):
    th = (temp - REFT) * ALPHA * NOM
    dev = (meas - th) - NOM
    tu = ALPHA * NOM
    U = 2 * math.sqrt(GAUGE[g] ** 2 + tu ** 2)
    zone = "PASS" if abs(dev) <= TOL - U else ("TRUE_DEFECT" if abs(dev) > TOL + U else "BORDERLINE")
    return zone, dev, U, th


def classify(g, temp, meas, note=""):
    """Rule-based verdict: thermal correction + guard band + keyword evidence in the note. Not an LLM."""
    if g not in GAUGE:
        raise ValueError(f"Unknown gauge: {g}")
    zone, dev, U, th = guard(g, temp, meas)
    n = (note or "").lower()
    fp = [w for w in FPW if w in n]
    de = [w for w in DEFW if w in n]
    naive = "FAIL" if abs(meas - NOM) > TOL else "PASS"
    d = f"{dev:+.4f}"
    if zone == "PASS":
        label, why = "PASS", f"Temperature-corrected deviation {d} mm is inside tolerance minus measurement uncertainty (±{U:.4f} mm)."
    elif zone == "TRUE_DEFECT" and not fp:
        label = "TRUE_DEFECT"
        why = f"Corrected deviation {d} mm is beyond tolerance + uncertainty" + (
            f"; the note confirms it ({', '.join(de)})." if de else ".")
    elif zone == "TRUE_DEFECT" and de:
        label, why = "TRUE_DEFECT", f"Clearly out ({d} mm) and the note shows a real defect ({', '.join(de)})."
    elif de and not fp:
        label, why = "TRUE_DEFECT", f"Borderline reading, but the note shows a real defect ({', '.join(de)})."
    elif naive == "PASS":
        label, why = "PASS", (f"Reading inside tolerance ({d} mm) and no defect evidence in the note. "
                              f"Gauge uncertainty ±{U:.4f} mm is high: use a micrometer next time.")
    else:
        label = "REMEASURE_CMM"
        why = f"Borderline ({d} mm, uncertainty ±{U:.4f} mm)" + (
            f"; note raises doubt: {', '.join(fp)}" if fp else "") + ". Re-check on the CMM before any rework."
    return {"label": label, "why": why, "naive": naive, "zone": zone, "dev": dev, "U": U, "th": th, "fp": fp, "de": de}


def classify_all(insp):
    out = []
    for r in insp:
        c = classify(r["gauge"], r["temp"], r["meas"], r["note"])
        out.append({**r, **c, "dev": r["dev"], "cdev": c["dev"]})
    return out
