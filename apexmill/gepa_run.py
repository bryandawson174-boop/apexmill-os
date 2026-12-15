"""GEPA (DSPy) optimisation of an LLM QC classifier that reads the inspector's note.

Run:  GEMINI_API_KEY=... python -m apexmill.gepa_run
Writes data/gepa_results.json ONLY after a run completes. Progress goes to data/gepa_progress.log.
Data is simulated (fictional) inspection readings; accuracy is measured on a held-out test split.
"""
from __future__ import annotations

import json
import os
import random
import sys
import time
from pathlib import Path

DATA = Path(os.getenv("APEXMILL_DATA", Path(__file__).resolve().parent.parent / "data"))
RESULTS = DATA / "gepa_results.json"
PROGRESS = DATA / "gepa_progress.log"


def log(msg):
    with open(PROGRESS, "a") as f:
        f.write(time.strftime("%H:%M:%S ") + msg + "\n")
    print(msg, flush=True)


def build_pool(seeds=(7, 11, 23, 42, 99), n=150):
    from .engine import GAUGE, NOM, TOL, classify_all, guard, simulate
    rows = []
    for s in seeds:
        _, insp = simulate({"seed": s, "n": n})
        for r in classify_all(insp):
            if r["naive"] == "FAIL" or r["zone"] != "PASS":
                rows.append({**r, "seed": s})
    return rows


def main():
    import dspy
    from .engine import ALPHA, GAUGE, NOM, REFT, TOL, guard

    DATA.mkdir(exist_ok=True)
    PROGRESS.write_text("")
    model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash")
    if not os.getenv("GEMINI_API_KEY"):
        log("ERROR: GEMINI_API_KEY is not set. Nothing was run.")
        sys.exit(1)
    lm_name = "gemini/" + model
    budget = int(os.getenv("GEPA_MAX_METRIC_CALLS", "150"))

    class QCVerdict(dspy.Signature):
        """Decide whether a failed or borderline shaft-diameter inspection is a TRUE_DEFECT or a FALSE_POSITIVE
        (a good part that only looked bad because of how it was measured)."""
        measurement: str = dspy.InputField(desc="gauge, temperature, nominal, tolerance, measured value")
        operator_note: str = dspy.InputField(desc="free-text note written by the inspector")
        label: str = dspy.OutputField(desc="exactly TRUE_DEFECT or FALSE_POSITIVE")

    def to_ex(r):
        m = (f"Gauge: {r['gauge']} (typical error ±{GAUGE[r['gauge']]} mm). Part temperature: {r['temp']} °C. "
             f"Nominal Ø{NOM} mm, tolerance ±{TOL} mm. Measured {r['meas']} mm (deviation {r['meas'] - NOM:+.4f} mm).")
        gold = "TRUE_DEFECT" if r["truth"] == "TRUE_DEFECT" else "FALSE_POSITIVE"
        return dspy.Example(measurement=m, operator_note=r["note"], label=gold, row=r).with_inputs("measurement", "operator_note")

    def metric(gold, pred, trace=None, pred_name=None, pred_trace=None):
        got = (getattr(pred, "label", "") or "").strip().upper()
        ok = got == gold.label
        r = gold.row
        zone, dev, U, th = guard(r["gauge"], r["temp"], r["meas"])
        fb = (f"Correct answer: {gold.label}. Thermal expansion at {r['temp']} °C adds {th:+.4f} mm; temperature-corrected "
              f"deviation is {dev:+.4f} mm; uncertainty with {r['gauge']} is ±{U:.4f} mm (guard-band zone {zone}). ")
        if not ok:
            fb += ("You were wrong. Notes about burrs, warm parts, unzeroed gauges or jumping readings point to a measurement problem."
                   if gold.label == "FALSE_POSITIVE" else
                   "You were wrong. Consistent oversize, taper or the same reading at several positions indicate a real defect.")
        return dspy.Prediction(score=1.0 if ok else 0.0, feedback=fb)

    def acc(prog, data, what):
        hits = fails = 0
        for ex in data:
            try:
                hits += prog(measurement=ex.measurement, operator_note=ex.operator_note).label.strip().upper() == ex.label
            except Exception as e:
                fails += 1
                log(f"  call failed: {str(e)[:120]}")
        if fails > len(data) / 2:
            raise RuntimeError(f"{fails} of {len(data)} model calls failed during {what}; no result recorded "
                               "(check the API key, model name and rate limits).")
        return hits / max(1, len(data))

    rows = build_pool()
    data = [to_ex(r) for r in rows]
    random.Random(0).shuffle(data)
    data = data[: int(os.getenv("GEPA_N", "120"))]   # keeps the run inside free-tier request limits
    n = len(data)
    train, val, test = data[: n // 2], data[n // 2: 3 * n // 4], data[3 * n // 4:]
    log(f"{n} simulated failed/borderline readings -> train {len(train)} / val {len(val)} / test {len(test)}")

    # rule-based guard band on the same test set, for an honest comparison
    def rule_label(r):
        return "TRUE_DEFECT" if r["label"] == "TRUE_DEFECT" else "FALSE_POSITIVE"
    rule_acc = sum(rule_label(ex.row) == ex.label for ex in test) / max(1, len(test))
    log(f"Rule-based guard band on test (REMEASURE counted as not-a-defect): {rule_acc:.1%}")

    dspy.configure(lm=dspy.LM(lm_name, temperature=0, num_retries=8))
    baseline = dspy.Predict(QCVerdict)
    t0 = time.time()
    base_acc = acc(baseline, test, 'the baseline test')
    log(f"Baseline LLM accuracy on test: {base_acc:.1%}")

    opt = dspy.GEPA(metric=metric, max_metric_calls=budget, track_stats=True,
                    reflection_lm=dspy.LM(lm_name, temperature=1.0, max_tokens=8000, num_retries=8))
    log(f"Running GEPA (max {budget} metric calls)...")
    tuned = opt.compile(baseline, trainset=train, valset=val)
    tuned_acc = acc(tuned, test, 'the final test')
    log(f"GEPA-optimised accuracy on test: {tuned_acc:.1%}")
    instr = tuned.signature.instructions if hasattr(tuned, "signature") else ""
    result = {"completed_at": time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime()), "model": lm_name,
              "data": f"simulated inspection readings, failed or borderline only ({n} sampled from 5 seeds x 150 orders)",
              "n_train": len(train), "n_val": len(val), "n_test": len(test), "max_metric_calls": budget,
              "rule_based_test_accuracy": rule_acc, "baseline_test_accuracy": base_acc, "gepa_test_accuracy": tuned_acc,
              "original_instructions": QCVerdict.__doc__.strip(), "optimised_instructions": instr,
              "minutes": round((time.time() - t0) / 60, 1)}
    RESULTS.write_text(json.dumps(result, indent=2))
    log("DONE. Results saved.")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        log(f"FAILED: {type(e).__name__}: {str(e)[:300]}")
        sys.exit(1)
