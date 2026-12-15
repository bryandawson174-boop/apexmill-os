# ApexMill OS v5: architecture and decisions

## Decisions (from the project interview, 15 Dec 2026)
Python backend kept behind the existing web UI · course demo · Google Gemini · demo login with roles ·
free online host (Render) · simulated factory + CSV/Excel upload · one factory, no ERP/MES.

## Data flow
```
browser (web/app.js, render only)
   │  JSON over /api/*  (signed session cookie)
FastAPI (server/main.py) ── SQLite (scenarios, reviews, chat, usage, audit)
   │
apexmill/engine.py  ← single source of truth: simulate → mine → conform → classify
apexmill/analytics.py (KPIs, what-if)   apexmill/copilot.py → Gemini API (key from env only)
apexmill/pm4py_check.py (PM4Py)          apexmill/gepa_run.py → DSPy GEPA (subprocess)
```

## What changed from v4 (the single-file web app)
1. **One engine.** The JavaScript simulation, mining and classification code was removed from the browser.
   The Python port uses the same seeded RNG and is bit-identical: seed 7 still gives 2,419 events,
   152 inspections and 24 plain-check failures (pinned in tests).
2. **Start and end times.** Every simulated event has `start` and `ts`. Work steps have processing time,
   while customer, supplier, scheduling and pickup steps are instant milestones, so their gap is waiting.
   The inspection-bench queue is waiting before Final Inspection.
3. **Cost model correction.** v4 charged the QC hourly rate for the whole gap before an inspection,
   including the queue. v5 charges processing time only. Effects:
   - Estimated cost (seed 7) falls from ₹1.06 Cr to ₹95.5 L.
   - The what-if saving for "second bench + micrometers + cooling" falls from ₹38.2 L/yr (an artefact of
     charging queue time) to ₹2.6 L/yr.
   
   v4's 10.5-month payback for that combination is therefore not supported. v5 reports about 153 months.
4. **Real AI copilot.** Gemini function calling over 11 tools. No answer is produced without a key;
   tool failures are passed back to the model and shown, never hidden.
5. **GEPA** is runnable from the UI (manager) or the command line. It records results only after a completed run,
   and aborts without recording if most model calls fail.

## Security
- `GEMINI_API_KEY` is read from the environment only and never sent to the browser (tested).
- Sessions use signed, httpOnly cookies. `SECRET_KEY` comes from the environment.
- Role checks happen on the server for every write.
- Uploads are capped at 15 MB / 200k rows and parsed on the server. The original file is not modified.

## Known limitations
- Demo users are fictional and their passwords are public on the login page. This is not real authentication.
- On Render free the SQLite file and GEPA results reset when the service restarts or redeploys.
- Datasets are held in server memory per session (max 200 sessions).
- Utilisation assumes 24 h/day availability; there is no finite-capacity scheduling model.
- Throughput is demand-driven in the simulator, so capacity changes appear as lead-time changes.
- PM4Py cross-check runs on the whole dataset (filters not applied).
- The GEPA dataset is small (120 simulated readings by default), so small accuracy differences are noise.
