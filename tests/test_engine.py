"""Engine and API tests. Run: python -m pytest -q"""
import os

os.environ.setdefault("COOKIE_SECURE", "0")
os.environ.setdefault("APEXMILL_DATA", "/tmp/apexmill-test-data")

import pytest
from fastapi.testclient import TestClient

from apexmill.analytics import build, whatif
from apexmill.engine import DEFAULT_PARAMS, EXPECTED, RNG, classify, classify_all, conform, simulate
from apexmill.importer import guess_mapping, validate


def test_rng_matches_javascript_mulberry32():
    # first values of mulberry32(7) computed with the original JavaScript implementation
    r = RNG(7)
    assert [r() for _ in range(3)] == [0.011704753153026104, 0.06195825757458806, 0.97690763277933]
    a, b = RNG(42), RNG(42)
    assert [a() for _ in range(50)] == [b() for _ in range(50)]


def test_simulation_is_deterministic_and_matches_reference():
    ev1, q1 = simulate({})
    ev2, q2 = simulate({})
    assert ev1 == ev2 and q1 == q2
    # reference counts from the JavaScript engine of the presented app (seed 7, 150 orders)
    assert len(ev1) == 2419 and len(q1) == 152
    assert sum(r["naive"] == "FAIL" for r in q1) == 24


def test_lifecycle_start_never_after_end():
    ev, _ = simulate({})
    assert all(e["start"] <= e["ts"] for e in ev)


def test_kpis_reference_values():
    ev, q = simulate({})
    S, A = build(ev, classify_all(q))
    k = A["k"]
    assert k["orders"] == 150
    assert round(k["lead"], 1) == 8.6
    assert round(k["onTime"]) == 81
    assert 0 < k["util"] < 100
    assert all(0 < m["util"] < 100 for m in A["machines"])


def test_conformance_perfect_trace():
    c = conform(EXPECTED)
    assert c["fits"] and c["fitness"] == 1.0


def test_conformance_skipped_inspection():
    acts = [a for a in EXPECTED if a not in ("Final Inspection", "Inspection Passed")]
    c = conform(acts)
    assert not c["fits"] and "SKIPPED" in c["dev"]


@pytest.mark.parametrize("g,t,m,note,label", [
    ("CMM", 20, 25.0061, "Nothing unusual.", "PASS"),
    ("Micrometer", 25, 25.0312, "Same reading at 3 positions, clearly out.", "TRUE_DEFECT"),
    ("Vernier caliper", 33, 25.0235, "part warm to touch. Small burr", "REMEASURE_CMM"),
])
def test_classifier_examples(g, t, m, note, label):
    assert classify(g, t, m, note)["label"] == label


def test_guard_band_beats_plain_check_on_false_positives():
    _, q = simulate({})
    q = classify_all(q)
    plain_fp = sum(r["naive"] == "FAIL" and r["truth"] == "GOOD_PART" for r in q)
    apex_fp = sum(r["label"] == "TRUE_DEFECT" and r["truth"] == "GOOD_PART" for r in q)
    assert apex_fp < plain_fp


def test_whatif_common_random_numbers():
    w = whatif(DEFAULT_PARAMS, [], each=False)
    assert w["base"] == w["proposed"]  # no levers -> identical runs
    w2 = whatif(DEFAULT_PARAMS, ["qwait"], each=False)
    assert w2["proposed"]["lead"] < w2["base"]["lead"]  # halving the inspection queue shortens lead time


def test_import_validation():
    rows = [["order_id", "activity", "start_time", "end_time", "resource"],
            ["A", "Start", "2026-10-01 08:00", "2026-10-01 09:00", "X"],
            ["A", "End", "2026-10-01 10:00", "2026-10-01 11:00", "X"],
            ["A", "End", "2026-10-01 10:00", "2026-10-01 11:00", "X"],  # duplicate
            ["B", "", "", "2026-10-01 09:00", ""],                       # missing activity
            ["C", "Start", "", "not a date", ""]]                       # bad timestamp
    m = guess_mapping(rows[0])
    assert m["case"] == 0 and m["act"] == 1 and m["start"] == 2 and m["ts"] == 3
    rep = validate(rows, m)
    assert rep["good"] == 2 and rep["bad"] == 3
    assert rep["events"][0]["start"] < rep["events"][0]["ts"]


@pytest.fixture()
def client():
    from server.main import app
    return TestClient(app)


def login(c, u):
    assert c.post("/api/login", json={"user": u, "password": u + "123"}).status_code == 200


def test_api_requires_login(client):
    assert client.post("/api/analysis", json={}).status_code == 401
    assert client.post("/api/login", json={"user": "manager", "password": "wrong"}).status_code == 401


def test_api_analysis_and_roles(client):
    login(client, "operator")
    j = client.post("/api/analysis", json={"filters": {"sup": "Kovai Metals"}}).json()
    assert all(c["sup"] == "Kovai Metals" for c in j["S"]["cases"])
    assert client.post("/api/scenarios", json={"name": "x", "levers": []}).status_code == 403
    assert client.post("/api/qc/review", json={"case": "ORD-1001", "attempt": 1, "decision": "AGREE"}).status_code == 403


def test_api_never_exposes_key(client, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "SECRET-TEST-KEY-123")
    login(client, "manager")
    for path in ("/api/config", "/api/me", "/api/gepa", "/api/admin"):
        assert "SECRET-TEST-KEY-123" not in client.get(path).text
    assert "SECRET-TEST-KEY-123" not in client.get("/").text


def test_api_copilot_without_key_is_honest(client, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    login(client, "manager")
    r = client.post("/api/copilot", json={"message": "Why are orders late?"})
    assert r.status_code == 503 and "not connected" in r.json()["detail"]


def test_copilot_tools_use_real_data():
    from apexmill.copilot import run_tool
    ev, q = simulate({})
    S, A = build(ev, classify_all(q))
    ctx = {"S": S, "A": A, "src": "test", "sim": True, "params": DEFAULT_PARAMS, "filters": {}}
    k = run_tool("get_kpis", {}, ctx)["kpis"]
    assert k["orders"] == 150 and round(k["lead"], 1) == 8.6
    assert run_tool("get_order", {"order_id": "ORD-1001"}, ctx)["id"] == "ORD-1001"
    assert "error" in run_tool("get_order", {"order_id": "NOPE"}, ctx)
    w = run_tool("run_whatif", {"levers": ["qwait"]}, ctx)
    assert w["proposed"]["lead"] < w["baseline"]["lead"]


def test_copilot_loop_with_mocked_gemini(monkeypatch):
    """Runs the real function-calling loop against a fake Gemini client (no network)."""
    from google.genai import types
    from apexmill import copilot
    calls = []

    class FakeModels:
        def generate_content(self, model, contents, config):
            calls.append(contents)
            um = types.GenerateContentResponseUsageMetadata(prompt_token_count=100, candidates_token_count=20)
            if len(calls) == 1:
                part = types.Part.from_function_call(name="get_kpis", args={})
            else:
                # the tool result must have been sent back to the model
                fr = contents[-1].parts[0].function_response
                assert fr.name == "get_kpis" and fr.response["result"]["kpis"]["orders"] == 150
                part = types.Part.from_text(text="Lead time is 8.6 days (simulated data).")
            return types.GenerateContentResponse(candidates=[types.Candidate(content=types.Content(role="model", parts=[part]))],
                                                 usage_metadata=um)

    class FakeClient:
        def __init__(self, api_key, http_options=None):
            assert api_key == "k"
            self.models = FakeModels()

    import google.genai
    monkeypatch.setattr(google.genai, "Client", FakeClient)
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    ev, q = simulate({})
    S, A = build(ev, classify_all(q))
    out = copilot.ask("How long do orders take?", [], {"S": S, "A": A, "src": "t", "sim": True, "params": DEFAULT_PARAMS, "filters": {}})
    assert out["text"].startswith("Lead time") and out["tools"] == [{"name": "get_kpis", "args": {}, "ok": True}]
    assert out["usage"]["input"] == 200
