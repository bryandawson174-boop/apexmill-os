"""PM4Py cross-check: Inductive Miner discovery + token-based replay fitness.

Loaded lazily because PM4Py is a large library. Results are what PM4Py computes;
nothing is estimated.
"""
from __future__ import annotations

from .engine import EXPECTED


def pm4py_report(ev: list[dict]) -> dict:
    import pandas as pd
    import pm4py

    df = pd.DataFrame([{"case:concept:name": e["case"], "concept:name": e["act"],
                        "time:timestamp": pd.to_datetime(e["ts"], unit="ms", utc=True)} for e in ev])
    df = df.sort_values(["case:concept:name", "time:timestamp"])
    log = pm4py.convert_to_event_log(df)

    # designed process as a sequential reference model, built from one ideal trace
    ideal = pd.DataFrame([{"case:concept:name": "IDEAL", "concept:name": a,
                           "time:timestamp": pd.Timestamp("2026-01-01", tz="UTC") + pd.Timedelta(hours=i)}
                          for i, a in enumerate(EXPECTED)])
    ref_net, ref_im, ref_fm = pm4py.discover_petri_net_inductive(pm4py.convert_to_event_log(ideal))
    ref = pm4py.fitness_token_based_replay(log, ref_net, ref_im, ref_fm)

    # discovered model (what the factory really does), noise threshold 0.2
    net, im, fm = pm4py.discover_petri_net_inductive(log, noise_threshold=0.2)
    disc = pm4py.fitness_token_based_replay(log, net, im, fm)
    return {
        "designed": {"logFitness": ref["log_fitness"], "pctFitTraces": ref["perc_fit_traces"]},
        "discovered": {"logFitness": disc["log_fitness"], "pctFitTraces": disc["perc_fit_traces"],
                       "places": len(net.places), "transitions": len(net.transitions)},
        "cases": len(log),
        "pm4pyVersion": pm4py.__version__,
    }
