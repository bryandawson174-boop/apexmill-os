"""ApexMill OS server: FastAPI app that serves the web UI and the engine API.

Security notes
- The Gemini key is read from the environment and never sent to the browser.
- Demo users are fictional; passwords are hashed in memory and shown on the login page on purpose (demo only).
- Sessions are signed cookies (SECRET_KEY env; random per boot if unset).
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

from fastapi import Depends, FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from itsdangerous import BadSignature, URLSafeSerializer
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from apexmill import copilot  # noqa: E402
from apexmill.analytics import ASSUME, LEVERS, analyse, build, whatif  # noqa: E402
from apexmill.engine import DEFAULT_PARAMS, GAUGE, classify, classify_all, mine, simulate  # noqa: E402
from apexmill.importer import FIELDS, guess_mapping, read_table, validate  # noqa: E402

DATA = Path(os.getenv("APEXMILL_DATA", ROOT / "data"))
DATA.mkdir(exist_ok=True)
DB = DATA / "apexmill.db"
SECRET = os.getenv("SECRET_KEY") or secrets.token_hex(32)
signer = URLSafeSerializer(SECRET, salt="apexmill-session")
MAX_UPLOAD = 15 * 1024 * 1024

# ---------------- demo users (fictional) ----------------
def _h(pw):
    return hashlib.sha256(("apexmill:" + pw).encode()).hexdigest()

USERS = {
    "manager": {"name": "Priya (Plant Manager)", "role": "manager", "pw": _h("manager123")},
    "quality": {"name": "Ravi (Quality Engineer)", "role": "quality", "pw": _h("quality123")},
    "operator": {"name": "Arun (Operator)", "role": "operator", "pw": _h("operator123")},
}
PERMS = {
    "manager": {"view", "whatif", "save_scenario", "import", "review_qc", "ai", "admin", "gepa"},
    "quality": {"view", "whatif", "import", "review_qc", "ai"},
    "operator": {"view", "ai"},
}

# ---------------- database ----------------
_db_lock = threading.Lock()


def db():
    con = sqlite3.connect(DB, check_same_thread=False)
    con.row_factory = sqlite3.Row
    return con


def init_db():
    with _db_lock, db() as con:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY, ts REAL, user TEXT, role TEXT, action TEXT, detail TEXT);
        CREATE TABLE IF NOT EXISTS scenarios(id INTEGER PRIMARY KEY, ts REAL, user TEXT, name TEXT, params TEXT, levers TEXT, summary TEXT);
        CREATE TABLE IF NOT EXISTS chat(id INTEGER PRIMARY KEY, ts REAL, sid TEXT, user TEXT, role TEXT, text TEXT, tools TEXT);
        CREATE TABLE IF NOT EXISTS usage(id INTEGER PRIMARY KEY, ts REAL, user TEXT, model TEXT, input INTEGER, output INTEGER, seconds REAL, ok INTEGER);
        CREATE TABLE IF NOT EXISTS reviews(id INTEGER PRIMARY KEY, ts REAL, user TEXT, dataset TEXT, case_id TEXT, attempt INTEGER, verdict TEXT, decision TEXT, comment TEXT);
        CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT);
        """)


def audit(u, action, detail=""):
    with _db_lock, db() as con:
        con.execute("INSERT INTO audit(ts,user,role,action,detail) VALUES(?,?,?,?,?)",
                    (time.time(), u["user"], u["role"], action, detail[:500]))


def setting(k, default=None):
    with db() as con:
        r = con.execute("SELECT v FROM settings WHERE k=?", (k,)).fetchone()
    return r["v"] if r else default


init_db()

# ---------------- per-session datasets (in memory) ----------------
SESS: dict[str, dict] = {}
_sess_lock = threading.Lock()


def load_sim(params):
    p = {**DEFAULT_PARAMS, **params}
    ev, insp = simulate(p)
    return {"ev": ev, "q": classify_all(insp), "sim": True, "params": p,
            "src": f"Simulated factory · scenario {p['seed']}", "id": f"sim-{p['seed']}-{uuid.uuid4().hex[:6]}", "cache": {}}


def dataset(sid):
    with _sess_lock:
        if sid not in SESS:
            SESS[sid] = {"data": load_sim({}), "filters": {}, "upload": None}
            if len(SESS) > 200:  # keep memory bounded
                SESS.pop(next(iter(SESS)))
        return SESS[sid]


# ---------------- auth ----------------
app = FastAPI(title="ApexMill OS", docs_url="/api/docs", redoc_url=None)
from fastapi.middleware.gzip import GZipMiddleware  # noqa: E402
app.add_middleware(GZipMiddleware, minimum_size=2000)


def current_user(request: Request):
    tok = request.cookies.get("am_session")
    if not tok:
        raise HTTPException(401, "Please sign in.")
    try:
        data = signer.loads(tok)
    except BadSignature:
        raise HTTPException(401, "Session expired. Please sign in again.")
    if data.get("user") not in USERS:
        raise HTTPException(401, "Unknown user.")
    return {**data, "role": USERS[data["user"]]["role"], "name": USERS[data["user"]]["name"]}


def need(perm):
    def dep(u=Depends(current_user)):
        if perm not in PERMS[u["role"]]:
            raise HTTPException(403, f"Your role ({u['role']}) cannot do this.")
        return u
    return dep


class Login(BaseModel):
    user: str
    password: str


@app.post("/api/login")
def login(body: Login, response: Response):
    u = USERS.get(body.user.strip().lower())
    if not u or not hmac.compare_digest(u["pw"], _h(body.password)):
        raise HTTPException(401, "Wrong user or password.")
    sid = uuid.uuid4().hex
    tok = signer.dumps({"user": body.user.strip().lower(), "sid": sid})
    response.set_cookie("am_session", tok, httponly=True, samesite="lax", secure=os.getenv("COOKIE_SECURE", "1") == "1",
                        max_age=7 * 86400)
    audit({"user": body.user.strip().lower(), "role": u["role"]}, "login")
    return {"ok": True}


@app.post("/api/logout")
def logout(response: Response):
    response.delete_cookie("am_session")
    return {"ok": True}


@app.get("/api/me")
def me(request: Request):
    try:
        u = current_user(request)
    except HTTPException:
        return {"user": None}
    return {"user": u["user"], "name": u["name"], "role": u["role"], "perms": sorted(PERMS[u["role"]])}


@app.get("/api/config")
def config(u=Depends(current_user)):
    return {"assume": ASSUME, "levers": LEVERS, "gauges": GAUGE, "fields": FIELDS,
            "ai": {"configured": bool(os.getenv("GEMINI_API_KEY")), "model": setting("model", copilot.DEFAULT_MODEL),
                   "models": copilot.MODELS, "provider": "Google Gemini"}}


# ---------------- data + analysis ----------------
class ScenarioIn(BaseModel):
    n: int = Field(150, ge=40, le=400)
    dly: float = Field(0.2, ge=0, le=0.6)
    cal: float = Field(0.5, ge=0, le=1)
    warm: float = Field(0.4, ge=0, le=1)
    skip: float = Field(0.35, ge=0, le=1)
    seed: int = Field(7, ge=1, le=99999)


@app.post("/api/scenario")
def scenario(body: ScenarioIn, u=Depends(need("view"))):
    s = dataset(u["sid"])
    s["data"] = load_sim(body.model_dump())
    s["filters"] = {}
    audit(u, "load_scenario", json.dumps(body.model_dump()))
    return {"ok": True, "src": s["data"]["src"]}


class FiltersIn(BaseModel):
    filters: dict = {}


def _passes(c, F):
    if F.get("sup") and c["sup"] != F["sup"]:
        return False
    if F.get("mach") and c["lathe"] != F["mach"]:
        return False
    if F.get("op") and F["op"] not in c["ops"]:
        return False
    st = F.get("status")
    if st == "conform" and not c["fits"] or st == "deviate" and c["fits"]:
        return False
    if st == "late" and c["onTime"] is not False or st == "ontime" and c["onTime"] is not True:
        return False
    d = c["events"][0]["ts"]
    from datetime import datetime, timezone
    def ms(x):
        return datetime.fromisoformat(x).replace(tzinfo=timezone.utc).timestamp() * 1000
    try:
        if F.get("from") and d < ms(F["from"]):
            return False
        if F.get("to") and d > ms(F["to"]) + 864e5:
            return False
    except ValueError:
        pass
    return True


def current_analysis(s):
    """(S, A, full) for the session's dataset and filters. Cached per dataset+filters."""
    D, F = s["data"], s["filters"]
    key = json.dumps(F, sort_keys=True)
    if key in D["cache"]:
        return D["cache"][key]
    if "full" not in D["cache"]:
        S0, A0 = build(D["ev"], D["q"])
        D["cache"]["full"] = (S0, A0)
    S0, A0 = D["cache"]["full"]
    keep = {c["id"] for c in A0["C"] if _passes(c, F)}
    full = {"sups": sorted({c["sup"] for c in A0["C"]}), "macs": sorted({c["lathe"] for c in A0["C"]} - {"—"}),
            "ops": sorted({o for c in A0["C"] for o in c["ops"]}), "total": len(A0["C"]),
            "t0": min(c["events"][0]["ts"] for c in A0["C"]), "t1": max(c["events"][0]["ts"] for c in A0["C"])}
    ev = [e for e in D["ev"] if e["case"] in keep]
    if not ev:
        res = (None, None, full)
    elif len(keep) == len(A0["C"]):
        res = (S0, A0, full)
    else:
        S, A = build(ev, [r for r in D["q"] if r["case"] in keep])
        res = (S, A, full)
    if len(D["cache"]) > 30:
        D["cache"] = {"full": D["cache"]["full"]}
    D["cache"][key] = res
    return res


def _reviews(dataset_id):
    with db() as con:
        rows = con.execute("SELECT case_id,attempt,decision,user,comment,ts FROM reviews WHERE dataset=? ORDER BY ts",
                           (dataset_id,)).fetchall()
    return {f"{r['case_id']}#{r['attempt']}": dict(r) for r in rows}


@app.post("/api/analysis")
def analysis(body: FiltersIn, u=Depends(need("view"))):
    s = dataset(u["sid"])
    s["filters"] = {k: v for k, v in body.filters.items() if v and k in ("sup", "mach", "op", "status", "from", "to")}
    S, A, full = current_analysis(s)
    D = s["data"]
    meta = {"src": D["src"], "sim": D["sim"], "params": D.get("params"), "datasetId": D["id"], "full": full,
            "reviews": _reviews(D["id"])}
    if S is None:
        return JSONResponse({**meta, "S": None, "A": None})
    # cases carry their analytics facts (one copy of the events goes over the wire)
    cases = A["C"]
    S_out = {k: v for k, v in S.items() if k != "cases"}
    A_out = {k: v for k, v in A.items() if k != "C"}
    return JSONResponse({**meta, "S": {**S_out, "cases": cases}, "A": A_out})


class WhatIfIn(BaseModel):
    levers: list[str] = []


@app.post("/api/whatif")
def api_whatif(body: WhatIfIn, u=Depends(need("view"))):
    D = dataset(u["sid"])["data"]
    if not D["sim"]:
        raise HTTPException(400, "The what-if simulator needs the simulated factory. Imported logs cannot be re-simulated.")
    key = "whatif:" + ",".join(sorted(body.levers))
    if key not in D["cache"]:
        D["cache"][key] = whatif(D["params"], body.levers)
    return D["cache"][key]


class SaveScenarioIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    levers: list[str] = []


@app.post("/api/scenarios")
def save_scenario(body: SaveScenarioIn, u=Depends(need("save_scenario"))):
    D = dataset(u["sid"])["data"]
    if not D["sim"]:
        raise HTTPException(400, "Only simulated scenarios can be saved.")
    w = whatif(D["params"], body.levers, each=False)
    summary = {"leadBase": w["base"]["lead"], "leadNew": w["proposed"]["lead"], "onTimeBase": w["base"]["ontime"],
               "onTimeNew": w["proposed"]["ontime"], "invest": w["invest"], "savePerYear": w["savePerYear"],
               "paybackMonths": w["paybackMonths"]}
    with _db_lock, db() as con:
        con.execute("INSERT INTO scenarios(ts,user,name,params,levers,summary) VALUES(?,?,?,?,?,?)",
                    (time.time(), u["user"], body.name.strip(), json.dumps(D["params"]), json.dumps(body.levers), json.dumps(summary)))
    audit(u, "save_scenario", body.name)
    return {"ok": True}


@app.get("/api/scenarios")
def list_scenarios(u=Depends(need("view"))):
    with db() as con:
        rows = con.execute("SELECT * FROM scenarios ORDER BY ts DESC LIMIT 50").fetchall()
    return [{**dict(r), "params": json.loads(r["params"]), "levers": json.loads(r["levers"]), "summary": json.loads(r["summary"])} for r in rows]


@app.delete("/api/scenarios/{sid}")
def del_scenario(sid: int, u=Depends(need("save_scenario"))):
    with _db_lock, db() as con:
        con.execute("DELETE FROM scenarios WHERE id=?", (sid,))
    audit(u, "delete_scenario", str(sid))
    return {"ok": True}


# ---------------- QC ----------------
class CheckIn(BaseModel):
    gauge: str
    temp: float = Field(..., ge=-10, le=80)
    meas: float = Field(..., ge=24, le=26)
    note: str = Field("", max_length=1000)


@app.post("/api/qc/check")
def qc_check(body: CheckIn, u=Depends(need("view"))):
    if body.gauge not in GAUGE:
        raise HTTPException(400, "Unknown gauge.")
    return classify(body.gauge, body.temp, body.meas, body.note)


class ReviewIn(BaseModel):
    case: str
    attempt: int
    decision: str
    comment: str = Field("", max_length=300)


@app.post("/api/qc/review")
def qc_review(body: ReviewIn, u=Depends(need("review_qc"))):
    if body.decision not in ("AGREE", "OVERRIDE_GOOD", "OVERRIDE_DEFECT"):
        raise HTTPException(400, "Decision must be AGREE, OVERRIDE_GOOD or OVERRIDE_DEFECT.")
    D = dataset(u["sid"])["data"]
    r = next((x for x in D["q"] if x["case"] == body.case and x["attempt"] == body.attempt), None)
    if not r:
        raise HTTPException(404, "Reading not found.")
    with _db_lock, db() as con:
        con.execute("INSERT INTO reviews(ts,user,dataset,case_id,attempt,verdict,decision,comment) VALUES(?,?,?,?,?,?,?,?)",
                    (time.time(), u["user"], D["id"], body.case, body.attempt, r["label"], body.decision, body.comment))
    audit(u, "qc_review", f"{body.case}#{body.attempt} {r['label']} -> {body.decision}")
    return {"ok": True}


# ---------------- import ----------------
@app.post("/api/upload")
async def upload(file: UploadFile = File(...), u=Depends(need("import"))):
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "File is larger than 15 MB.")
    try:
        rows = read_table(file.filename or "upload.csv", data)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(400, f"Could not read the file: {type(e).__name__}")
    if len(rows) < 2:
        raise HTTPException(400, "The file needs a header row and at least one data row.")
    s = dataset(u["sid"])
    s["upload"] = {"name": file.filename, "rows": rows}
    m = guess_mapping(rows[0])
    return {"name": file.filename, "header": rows[0], "preview": rows[1:9], "nrows": len(rows) - 1, "mapping": m,
            "report": {k: v for k, v in validate(rows, m).items() if k != "events"}}


class MappingIn(BaseModel):
    mapping: dict
    commit: bool = False


@app.post("/api/import")
def do_import(body: MappingIn, u=Depends(need("import"))):
    s = dataset(u["sid"])
    up = s.get("upload")
    if not up:
        raise HTTPException(400, "Upload a file first.")
    m = {k: int(v) for k, v in body.mapping.items() if k in FIELDS}
    rep = validate(up["rows"], m)
    if body.commit:
        if not rep["ok"]:
            raise HTTPException(400, "No valid events to import.")
        s["data"] = {"ev": rep["events"], "q": [], "sim": False, "params": None, "src": "Imported · " + up["name"],
                     "id": "imp-" + uuid.uuid4().hex[:8], "cache": {}}
        s["filters"] = {}
        audit(u, "import", f"{up['name']}: {rep['good']} events")
    return {k: v for k, v in rep.items() if k != "events"}


@app.get("/api/sample.csv")
def sample_csv(u=Depends(need("view"))):
    from datetime import datetime, timezone
    ev, _ = simulate({"n": 12, "seed": 3})
    lines = ["order_id,activity,start_time,end_time,resource,supplier"]
    f = lambda t: datetime.fromtimestamp(t / 1000, timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    for e in ev:
        lines.append(f"{e['case']},{e['act']},{f(e['start'])},{f(e['ts'])},{e['res']},{e['sup']}")
    return Response("\n".join(lines) + "\n", media_type="text/csv",
                    headers={"Content-Disposition": "attachment; filename=apexmill-sample-event-log.csv"})


# ---------------- PM4Py cross-check ----------------
@app.get("/api/pm4py")
def api_pm4py(u=Depends(need("view"))):
    D = dataset(u["sid"])["data"]
    if "pm4py" not in D["cache"]:
        try:
            from apexmill.pm4py_check import pm4py_report
            D["cache"]["pm4py"] = {"ok": True, **pm4py_report(D["ev"])}
        except Exception as e:
            D["cache"]["pm4py"] = {"ok": False, "error": f"{type(e).__name__}: {str(e)[:200]}"}
    return D["cache"]["pm4py"]


# ---------------- AI copilot ----------------
class AskIn(BaseModel):
    message: str = Field(..., min_length=1, max_length=1000)


@app.post("/api/copilot")
def api_copilot(body: AskIn, u=Depends(need("ai"))):
    s = dataset(u["sid"])
    S, A, _ = current_analysis(s)
    D = s["data"]
    ctx = {"S": S, "A": A, "src": D["src"], "sim": D["sim"], "params": D.get("params"), "filters": s["filters"]}
    with db() as con:
        hist = [dict(r) for r in con.execute("SELECT role,text FROM chat WHERE sid=? ORDER BY id DESC LIMIT 10", (u["sid"],)).fetchall()][::-1]
    model = setting("model", copilot.DEFAULT_MODEL)
    try:
        out = copilot.ask(body.message, hist, ctx, model=model)
    except copilot.NotConfigured as e:
        raise HTTPException(503, f"AI is not connected: {e}")
    except Exception as e:
        print(f"[copilot] ERROR {type(e).__name__}: {str(e)[:500]}", flush=True)
        with _db_lock, db() as con:
            con.execute("INSERT INTO usage(ts,user,model,input,output,seconds,ok) VALUES(?,?,?,?,?,?,0)", (time.time(), u["user"], model, 0, 0, 0))
        raise HTTPException(502, f"The AI provider returned an error: {type(e).__name__}: {str(e)[:240]}")
    with _db_lock, db() as con:
        con.execute("INSERT INTO chat(ts,sid,user,role,text,tools) VALUES(?,?,?,?,?,?)", (time.time(), u["sid"], u["user"], "user", body.message, ""))
        con.execute("INSERT INTO chat(ts,sid,user,role,text,tools) VALUES(?,?,?,?,?,?)",
                    (time.time(), u["sid"], u["user"], "model", out["text"], json.dumps(out["tools"])))
        con.execute("INSERT INTO usage(ts,user,model,input,output,seconds,ok) VALUES(?,?,?,?,?,?,1)",
                    (time.time(), u["user"], out["model"], out["usage"]["input"], out["usage"]["output"], out["usage"]["seconds"]))
    audit(u, "ai_question", body.message[:120])
    return out


@app.get("/api/copilot/history")
def copilot_history(u=Depends(need("ai"))):
    with db() as con:
        rows = con.execute("SELECT role,text,tools,ts FROM chat WHERE sid=? ORDER BY id", (u["sid"],)).fetchall()
    return [{**dict(r), "tools": json.loads(r["tools"]) if r["tools"] else []} for r in rows]


@app.delete("/api/copilot/history")
def copilot_clear(u=Depends(need("ai"))):
    with _db_lock, db() as con:
        con.execute("DELETE FROM chat WHERE sid=?", (u["sid"],))
    return {"ok": True}


class ModelIn(BaseModel):
    model: str


@app.post("/api/settings/model")
def set_model(body: ModelIn, u=Depends(need("admin"))):
    if body.model not in copilot.MODELS:
        raise HTTPException(400, "Unknown model.")
    with _db_lock, db() as con:
        con.execute("INSERT OR REPLACE INTO settings(k,v) VALUES('model',?)", (body.model,))
    audit(u, "set_model", body.model)
    return {"ok": True}


@app.get("/api/admin")
def admin(u=Depends(need("admin"))):
    with db() as con:
        au = [dict(r) for r in con.execute("SELECT ts,user,role,action,detail FROM audit ORDER BY id DESC LIMIT 100")]
        us = [dict(r) for r in con.execute("SELECT model,COUNT(*) calls,SUM(ok) ok,SUM(input) input,SUM(output) output,AVG(seconds) avg_s FROM usage GROUP BY model")]
    return {"audit": au, "usage": us}


# ---------------- GEPA ----------------
GEPA_PROC = {"p": None}


@app.get("/api/gepa")
def gepa_status(u=Depends(need("view"))):
    res = DATA / "gepa_results.json"
    prog = DATA / "gepa_progress.log"
    p = GEPA_PROC["p"]
    return {"running": bool(p and p.poll() is None),
            "result": json.loads(res.read_text()) if res.exists() else None,
            "log": prog.read_text()[-3000:] if prog.exists() else "",
            "configured": bool(os.getenv("GEMINI_API_KEY"))}


@app.post("/api/gepa/run")
def gepa_run(u=Depends(need("gepa"))):
    if not os.getenv("GEMINI_API_KEY"):
        raise HTTPException(503, "GEMINI_API_KEY is not set on the server, so GEPA cannot run.")
    p = GEPA_PROC["p"]
    if p and p.poll() is None:
        raise HTTPException(409, "A GEPA run is already in progress.")
    env = {**os.environ, "GEMINI_MODEL": setting("model", copilot.DEFAULT_MODEL), "APEXMILL_DATA": str(DATA)}
    GEPA_PROC["p"] = subprocess.Popen([sys.executable, "-m", "apexmill.gepa_run"], cwd=str(ROOT), env=env,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    audit(u, "gepa_run_started")
    return {"ok": True}


@app.get("/api/health")
def health():
    return {"ok": True}


# ---------------- web UI ----------------
WEB = ROOT / "web"


@app.get("/")
def index():
    return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})


app.mount("/static", StaticFiles(directory=WEB), name="static")
