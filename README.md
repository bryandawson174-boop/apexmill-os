# ApexMill OS

Manufacturing process intelligence for a precision CNC shaft line (Ø25.000 ± 0.020 mm, EN8 steel).
Course project, BGU / KAL Applied AI Product Development, KCT.

**All factory data is simulated (fictional) unless you import your own log.** Costs, ROI and payback use
assumed rates listed on the Data page. The what-if simulator is a model, not a validated digital twin, and
the QC classifier is a rule-based guard band, not a validated metrology system.

## What it does

| Area | What is real |
|---|---|
| Process mining | Process map, variants, bottlenecks (waiting vs processing time), loop cost, from the event log |
| Conformance | Alignment against the 15-step designed process, plus a PM4Py token-replay cross-check |
| Quality | Thermal correction + measurement-uncertainty guard band + note keywords; engineer review of verdicts |
| What-if | Re-simulates the factory with process changes using the same random draws (fair comparison); ROI on assumed costs |
| Apex Intelligence | Google Gemini with function calling. It can only read the data through 11 tools, and every answer lists the tools it used. Off until `GEMINI_API_KEY` is set |
| GEPA | DSPy GEPA optimises an LLM classifier's prompt. Results appear only after a real run completes |
| Import | CSV or Excel, column mapping, server-side validation (missing values, bad timestamps, duplicates, start > end) |
| Roles | Demo users: manager, quality engineer, operator (fictional), with different permissions |
| Storage | SQLite: saved scenarios, QC reviews, chat history, AI usage, activity log |

## Run locally

```bash
pip install -r requirements.txt
export GEMINI_API_KEY=...        # optional, enables the AI copilot and GEPA
export COOKIE_SECURE=0           # allow login over http://localhost
uvicorn server.main:app --port 8000
# open http://localhost:8000  ·  demo logins: manager/manager123, quality/quality123, operator/operator123
```

Tests: `python -m pytest -q` (engine, import, roles, key never exposed, Gemini tool loop with a mocked client).

GEPA from the command line: `GEMINI_API_KEY=... python -m apexmill.gepa_run` (or the **Run GEPA now** button as manager).

## Deploy (Render, free)

1. New → Blueprint → pick this repository (uses `render.yaml`).
2. When asked, paste your Gemini key into **GEMINI_API_KEY**. It stays on the server.
3. Open the `.onrender.com` link. The free plan sleeps after inactivity; the first visit can take about a minute.
   The SQLite file resets when the service restarts.

## Layout

```
apexmill/engine.py      simulation, process mining, conformance, QC classifier (single source of truth)
apexmill/analytics.py   KPIs, machines, suppliers, quality, what-if + ROI, cost assumptions
apexmill/importer.py    CSV/Excel reading, column guessing, validation
apexmill/pm4py_check.py PM4Py Inductive Miner + token-based replay
apexmill/copilot.py     Gemini copilot: tools, function-calling loop, usage
apexmill/gepa_run.py    DSPy GEPA optimisation run
server/main.py          FastAPI: auth, roles, API, SQLite, serves the web UI
web/                    the web UI (renders API results only, no business logic)
tests/                  pytest suite + browser check
```

See `ARCHITECTURE.md` for design decisions and known limitations.
