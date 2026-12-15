"""Apex Intelligence: a Gemini copilot that answers ONLY through tools over the loaded data.

The API key is read from the server environment (GEMINI_API_KEY). It is never sent to the browser.
If no key is configured, `ask` raises NotConfigured and the app says so; it never fakes an answer.
"""
from __future__ import annotations

import json
import os
import time

from .engine import classify, LOOP_GROUPS
from .analytics import LEVERS, whatif

MODELS = ["gemini-3.5-flash-lite", "gemini-3.5-flash", "gemini-3.8-flash"]
DEFAULT_MODEL = os.getenv("APEXMILL_DEFAULT_MODEL", MODELS[0])  # fastest, least often overloaded
MAX_STEPS = 6

SYSTEM = """You are Apex Intelligence, the analyst inside ApexMill OS, a process-mining app for a CNC shaft line
(Ø25.000 ± 0.020 mm, EN8 steel).
Rules:
- Use the tools to get every number. Never invent data, findings, savings or improvements.
- If the tools do not contain the answer, say what is missing.
- The data source is given by get_data_source. If it is the simulated factory, say results come from simulated data.
- Costs, ROI and payback use fictional assumed rates; say so when you quote money.
- What-if results are model predictions, not measured results, and the simulator is not a validated digital twin.
- The QC classifier is a rule-based guard band, not a validated metrology system.
- Answer in plain English for a factory manager: the answer first, then 2-4 evidence bullets with numbers,
  then 1-3 recommended actions. Keep it under 180 words."""


class NotConfigured(Exception):
    pass


def tool_specs():
    lever_keys = [l["k"] for l in LEVERS]
    return [
        {"name": "get_data_source", "description": "Which dataset is loaded (simulated or imported), order and event counts, active filters.",
         "parameters": {"type": "object", "properties": {}}},
        {"name": "get_kpis", "description": "Executive KPIs: orders, throughput, lead time, on-time %, utilisation, first-pass yield, rework, scrap, rejection, delay days, estimated cost; with definitions.",
         "parameters": {"type": "object", "properties": {}}},
        {"name": "get_bottlenecks", "description": "Transitions with the most total waiting time, and waiting vs processing time before each activity.",
         "parameters": {"type": "object", "properties": {"top": {"type": "integer", "description": "how many (default 6)"}}}},
        {"name": "get_loops", "description": "Hours and orders lost in unplanned loops (false-positive re-measurement, rework, scrap, quotation revisions, breakdowns, rejected material).",
         "parameters": {"type": "object", "properties": {}}},
        {"name": "get_machines", "description": "Per machine: utilisation, breakdowns, downtime, MTBF, MTTR.",
         "parameters": {"type": "object", "properties": {}}},
        {"name": "get_suppliers", "description": "Per supplier: deliveries, % within 48 h, average delivery hours, rejected batches.",
         "parameters": {"type": "object", "properties": {}}},
        {"name": "get_quality", "description": "Inspection results: plain tolerance check vs ApexMill guard band, false positives, gauge capability.",
         "parameters": {"type": "object", "properties": {}}},
        {"name": "get_conformance", "description": "Share of orders following the designed process, deviation types and counts.",
         "parameters": {"type": "object", "properties": {}}},
        {"name": "get_order", "description": "Facts and event history of one order.",
         "parameters": {"type": "object", "properties": {"order_id": {"type": "string"}}, "required": ["order_id"]}},
        {"name": "run_whatif", "description": "Simulate process changes on the simulated factory and compare with baseline (lead time, on-time, loop hours, cost, ROI). Only works on the simulated factory. Levers: " +
         "; ".join(f"{l['k']} = {l['t']}" for l in LEVERS),
         "parameters": {"type": "object", "properties": {"levers": {"type": "array", "items": {"type": "string", "enum": lever_keys}}}, "required": ["levers"]}},
        {"name": "classify_reading", "description": "Classify one inspection reading with the rule-based guard band.",
         "parameters": {"type": "object", "properties": {"gauge": {"type": "string", "enum": ["Vernier caliper", "Micrometer", "CMM"]},
                                                         "temp_c": {"type": "number"}, "measured_mm": {"type": "number"},
                                                         "note": {"type": "string"}},
                        "required": ["gauge", "temp_c", "measured_mm"]}},
    ]


def _r(x, d=2):
    return round(x, d) if isinstance(x, float) else x


def run_tool(name: str, args: dict, ctx: dict) -> dict:
    """ctx: {'S','A','src','sim','params','filters'} for the current session."""
    S, A = ctx.get("S"), ctx.get("A")
    if name == "classify_reading":
        r = classify(args["gauge"], float(args["temp_c"]), float(args["measured_mm"]), args.get("note", ""))
        return {k: _r(v, 4) for k, v in r.items()}
    if name == "run_whatif":
        if not ctx.get("sim"):
            return {"error": "What-if needs the simulated factory; the loaded data is an imported log."}
        w = whatif(ctx["params"], args.get("levers", []), each=False)
        pick = lambda m: {k: _r(m[k]) for k in ("lead", "p90", "ontime", "loops", "fp", "rework", "scrap", "cost")}
        return {"note": "Simulated prediction, same random draws in both runs; costs use assumed rates.",
                "levers": w["levers"], "baseline": pick(w["base"]), "proposed": pick(w["proposed"]),
                "investment_inr": w["invest"], "saving_per_year_inr": _r(w["savePerYear"], 0),
                "payback_months": _r(w["paybackMonths"], 1) if w["paybackMonths"] else None, "roi_pct": _r(w["roi"], 0) if w["roi"] is not None else None}
    if S is None or A is None:
        return {"error": "No data loaded (or no orders match the current filters)."}
    k = A["k"]
    if name == "get_data_source":
        return {"source": ctx.get("src"), "simulated": ctx.get("sim"), "orders": len(S["cases"]), "events": S["nEvents"],
                "inspection_readings": len(S.get("q") or []), "filters": {a: b for a, b in (ctx.get("filters") or {}).items() if b},
                "has_start_times": S.get("lifecycle", False)}
    if name == "get_kpis":
        return {"orders": k["orders"], "throughput_orders_per_week": _r(k["throughput"]), "avg_lead_time_days": _r(k["lead"]),
                "on_time_delivery_pct": _r(k["onTime"]), "late_orders": k["late"],
                "total_delay_days_summed_over_all_late_orders": _r(k["delay"]),
                "avg_delay_days_per_late_order": _r(k["delay"] / k["late"]) if k["late"] else 0,
                "machine_utilisation_pct": _r(k["util"]), "first_pass_yield_pct": _r(k["fpy"]), "rework_pct_of_inspected": _r(k["rework"]),
                "scrap_pct_of_inspected": _r(k["scrap"]), "inspection_rejection_pct": _r(k["reject"]),
                "good_parts_wrongly_rejected": k["fp"], "estimated_cost_inr_assumed_rates": _r(k["cost"], 0),
                "promise_days_assumed": 7}
    if name == "get_bottlenecks":
        top = int(args.get("top") or 6)
        E = sorted(S["E"], key=lambda e: -e["total"])[:top]
        return {"transitions": [{"from": e["from"], "to": e["to"], "orders": e["count"], "avg_h": _r(e["mean"]), "total_h": _r(e["total"], 0)} for e in E],
                "before_activity": [{"activity": w["act"], "avg_wait_h": _r(w["meanWait"]), "avg_processing_h": _r(w["meanProc"])} for w in S["W"][:top]],
                "start_times_available": S.get("lifecycle", False)}
    if name == "get_loops":
        return {"loops": [{**l, "hours": _r(l["hours"], 0)} for l in S["loops"]]}
    if name == "get_machines":
        return {"machines": [{x: _r(m[x]) for x in ("name", "util", "jobs", "breakdowns", "downH", "mtbf", "mttr")} for m in A["machines"]]}
    if name == "get_suppliers":
        return {"suppliers": [{x: _r(s[x]) for x in ("name", "n", "onTime", "late", "avgDel", "rej")} for s in A["suppliers"]]}
    if name == "get_quality":
        q = S.get("q") or []
        g = lambda r: r["truth"] == "GOOD_PART"
        return {"readings": len(q), "plain_check": {"good_parts_failed": sum(1 for r in q if r["naive"] == "FAIL" and g(r)),
                                                    "defects_caught": sum(1 for r in q if r["naive"] == "FAIL" and not g(r)),
                                                    "defects_missed": sum(1 for r in q if r["naive"] == "PASS" and not g(r))},
                "apexmill_guard_band": {"good_parts_failed": sum(1 for r in q if r["label"] == "TRUE_DEFECT" and g(r)),
                                        "defects_caught": sum(1 for r in q if r["label"] != "PASS" and not g(r)),
                                        "defects_missed": sum(1 for r in q if r["label"] == "PASS" and not g(r)),
                                        "cmm_rechecks": sum(1 for r in q if r["label"] == "REMEASURE_CMM")},
                "false_positives_on_warm_parts": A["fpsWarm"],
                "gauges": [{x: _r(v, 4) for x, v in gg.items()} for gg in A["gauges"]],
                "fpy_pct": _r(k["fpy"]), "rework_pct": _r(k["rework"]), "scrap_pct": _r(k["scrap"])}
    if name == "get_conformance":
        cnt = {}
        for c in S["cases"]:
            for d in c["dev"].split(", "):
                if d != "Follows expected process":
                    cnt[d] = cnt.get(d, 0) + 1
        fit = sum(1 for c in S["cases"] if c["fits"])
        return {"orders": len(S["cases"]), "fully_conforming": fit, "pct": _r(100 * fit / len(S["cases"])),
                "deviations": dict(sorted(cnt.items(), key=lambda x: -x[1])), "variants": len(S["V"])}
    if name == "get_order":
        oid = str(args.get("order_id", "")).strip().upper()
        c = next((c for c in A["C"] if c["id"].upper() == oid), None)
        if not c:
            return {"error": f"Order {oid} not found in the current (filtered) data."}
        return {"id": c["id"], "stage": c["stage"], "lead_days": _r(c["lead"]), "late_days": _r(c["late"]), "on_time": c["onTime"],
                "supplier": c["sup"], "lathe": c["lathe"], "deviation": c["dev"], "fitness": c["fitness"], "cost_inr_assumed": _r(c["cost"], 0),
                "events": [e["act"] for e in c["events"]]}
    return {"error": f"Unknown tool {name}"}


def ask(message: str, history: list[dict], ctx: dict, model: str | None = None) -> dict:
    """Run one copilot turn; if the chosen model is overloaded (503/429), try the other models once each."""
    model = model or DEFAULT_MODEL
    order = [model] + [m for m in MODELS if m != model]
    last = None
    for m in order:
        try:
            out = _ask(message, history, ctx, m)
            if m != model:
                out["note"] = f"{model} was busy, so {m} answered."
            return out
        except NotConfigured:
            raise
        except Exception as e:
            if any(code in str(e) for code in ("503", "429", "UNAVAILABLE", "RESOURCE_EXHAUSTED")):
                print(f"[copilot] {m} busy: {str(e)[:120]}", flush=True)
                last = e
                continue
            raise
    raise last


def _ask(message: str, history: list[dict], ctx: dict, model: str | None = None) -> dict:
    """Run one copilot turn with one model. Returns {'text','tools','usage','model'}."""
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        raise NotConfigured("GEMINI_API_KEY is not set on the server.")
    from google import genai
    from google.genai import types

    model = model or DEFAULT_MODEL
    # hard limits so a slow or rate-limited provider returns an error instead of hanging the request
    client = genai.Client(api_key=key, http_options=types.HttpOptions(
        timeout=int(os.getenv("GEMINI_TIMEOUT_MS", "25000")),
        retry_options=types.HttpRetryOptions(attempts=1)))
    decls = [types.FunctionDeclaration(name=t["name"], description=t["description"], parameters_json_schema=t["parameters"])
             for t in tool_specs()]
    config = types.GenerateContentConfig(system_instruction=SYSTEM, tools=[types.Tool(function_declarations=decls)],
                                         automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
                                         temperature=0.2)
    contents = [types.Content(role="user" if h["role"] == "user" else "model", parts=[types.Part.from_text(text=h["text"])])
                for h in history[-10:]]
    contents.append(types.Content(role="user", parts=[types.Part.from_text(text=message)]))
    used, tin, tout = [], 0, 0
    t0 = time.time()
    for step in range(MAX_STEPS):
        if time.time() - t0 > 100:
            raise TimeoutError("The AI took longer than 100 seconds; try a narrower question.")
        print(f"[copilot] step {step} model={model}", flush=True)
        resp = client.models.generate_content(model=model, contents=contents, config=config)
        um = resp.usage_metadata
        if um:
            tin += um.prompt_token_count or 0
            tout += (um.candidates_token_count or 0) + (getattr(um, "thoughts_token_count", 0) or 0)
        calls = resp.function_calls or []
        if not calls:
            return {"text": (resp.text or "").strip() or "The model returned no answer.", "tools": used,
                    "usage": {"input": tin, "output": tout, "seconds": round(time.time() - t0, 1)}, "model": model}
        contents.append(resp.candidates[0].content)
        parts = []
        for fc in calls:
            args = dict(fc.args or {})
            try:
                result = run_tool(fc.name, args, ctx)
            except Exception as e:  # a tool failure is reported to the model, never hidden
                result = {"error": str(e)}
            used.append({"name": fc.name, "args": args, "ok": "error" not in result})
            parts.append(types.Part.from_function_response(name=fc.name, response={"result": json.loads(json.dumps(result, default=str))}))
        contents.append(types.Content(role="user", parts=parts))
    return {"text": "I needed too many steps to answer. Please ask a narrower question.", "tools": used,
            "usage": {"input": tin, "output": tout, "seconds": round(time.time() - t0, 1)}, "model": model}
