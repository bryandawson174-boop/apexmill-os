"""CSV / Excel event-log import: read, guess the column mapping, validate, convert to events."""
from __future__ import annotations

import csv
import io
import re
from datetime import datetime, timezone

FIELDS = {"case": "Order / case ID", "act": "Activity", "ts": "Timestamp (end)", "start": "Start time",
          "res": "Resource", "sup": "Supplier"}
REQUIRED = ("case", "act", "ts")
GUESS = {"case": r"case|order", "act": r"activ|event|step|task|action",
         "start": r"start", "ts": r"time|date|when|^ts$|end|complete",
         "res": r"resource|user|employee|machine|operator|who|^by$", "sup": r"supplier|vendor"}
MAX_ROWS = 200_000


def read_table(name: str, data: bytes) -> list[list[str]]:
    """Return rows of strings. Supports .csv and .xlsx."""
    low = name.lower()
    if low.endswith(".xlsx") or low.endswith(".xlsm"):
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        ws = wb.worksheets[0]
        rows = []
        for row in ws.iter_rows(values_only=True):
            cells = []
            for v in row:
                if v is None:
                    cells.append("")
                elif isinstance(v, datetime):
                    cells.append(v.isoformat(sep=" "))
                else:
                    cells.append(str(v))
            rows.append(cells)
            if len(rows) > MAX_ROWS + 1:
                break
        return [r for r in rows if any(c.strip() for c in r)]
    if low.endswith(".csv") or low.endswith(".txt"):
        text = data.decode("utf-8-sig", errors="replace")
        rows = [r for r in csv.reader(io.StringIO(text)) if any(c.strip() for c in r)]
        return rows[: MAX_ROWS + 1]
    raise ValueError("Unsupported file type. Upload a .csv or .xlsx file.")


def guess_mapping(header: list[str]) -> dict:
    used, m = set(), {}
    for k in ("case", "act", "start", "ts", "res", "sup"):
        m[k] = -1
        for i, h in enumerate(header):
            if i in used:
                continue
            if re.search(GUESS[k], h.strip().lower()):
                m[k] = i
                used.add(i)
                break
    return m


TS_FORMATS = ["%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d",
              "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%d/%m/%Y", "%d-%m-%Y %H:%M", "%d-%m-%Y"]


def parse_ts(s: str):
    s = s.strip()
    if not s:
        return None
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        d = None
        for f in TS_FORMATS:
            try:
                d = datetime.strptime(s, f)
                break
            except ValueError:
                continue
        if d is None:
            return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.timestamp() * 1000


def validate(rows: list[list[str]], m: dict) -> dict:
    msgs, events = [], []
    if any(m.get(k, -1) < 0 for k in REQUIRED):
        return {"ok": False, "good": 0, "bad": 0, "events": [],
                "msgs": [["err", "Map the three required columns: order ID, activity and timestamp."]]}
    body = rows[1:]
    if len(body) > MAX_ROWS:
        msgs.append(["warn", f"Only the first {MAX_ROWS:,} rows were read."])
        body = body[:MAX_ROWS]
    miss = bad_ts = dup = bad_start = 0
    seen = set()
    get = lambda r, k: (r[m[k]] if 0 <= m.get(k, -1) < len(r) else "").strip()
    for r in body:
        c, a, t = get(r, "case"), get(r, "act"), get(r, "ts")
        if not c or not a or not t:
            miss += 1
            continue
        ts = parse_ts(t)
        if ts is None:
            bad_ts += 1
            continue
        start = ts
        if m.get("start", -1) >= 0 and get(r, "start"):
            s = parse_ts(get(r, "start"))
            if s is None or s > ts:
                bad_start += 1
            else:
                start = s
        key = (c, a, ts)
        if key in seen:
            dup += 1
            continue
        seen.add(key)
        events.append({"case": c, "act": a, "start": start, "ts": ts, "res": get(r, "res"),
                       "sup": get(r, "sup") or "—", "exp": False})
    per = {}
    for e in events:
        per[e["case"]] = per.get(e["case"], 0) + 1
    single = sum(1 for v in per.values() if v < 2)
    msgs.insert(0, ["ok" if events else "err", f"{len(events)} valid events across {len(per)} orders."])
    if miss:
        msgs.append(["warn", f"{miss} rows skipped: missing order ID, activity or timestamp."])
    if bad_ts:
        msgs.append(["warn", f"{bad_ts} rows skipped: timestamp could not be read (use e.g. 2026-10-01 09:00)."])
    if dup:
        msgs.append(["warn", f"{dup} duplicate rows removed (same order, activity and timestamp)."])
    if bad_start:
        msgs.append(["warn", f"{bad_start} start times ignored (unreadable or after the end time)."])
    if single:
        msgs.append(["warn", f"{single} orders have only one event; they appear in counts but not in the process map."])
    if m.get("res", -1) < 0:
        msgs.append(["info", "No resource column: machine and operator analytics will be empty."])
    if m.get("start", -1) < 0:
        msgs.append(["info", "No start-time column: waiting and processing time cannot be separated."])
    return {"ok": bool(events), "good": len(events), "bad": miss + bad_ts + dup, "events": events, "msgs": msgs}
