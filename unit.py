#!/usr/bin/env python3
"""'Can I add a unit to this house?' A free agent for real estate agents. Windsor, Ontario only.
   1 MAP      (code)  finds the lot on the city's own map: zone, lot size, buildings, exceptions.
   2 BY-LAW   (code)  pulls the rules for that zone from the official zoning by-law PDF; every quote is re-checked word for word.
   3 ANALYST  (AI)    answers the buyer's question in plain words, using only those quoted rules.
   4 CHECKER  (a second AI model + a code check) confirms every cited section and page really is in the by-law report.
   Information only. Not legal, planning or investment advice.

   Live page:  python3 unit.py --web      then open http://localhost:8765
   Terminal:   python3 unit.py "123 MAIN ST" "Can my buyer add a basement suite and a backyard home?"
   Needs one key from openrouter.ai:   export OPENROUTER_API_KEY=...
"""
import json, os, re, sys, time, urllib.parse, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import check                                    # map + by-law reader, no AI inside

def key():
    k = os.environ.get("OPENROUTER_API_KEY")
    if not k: sys.exit("Set OPENROUTER_API_KEY first (get one at openrouter.ai).")
    return k

def ask(name, **fill):
    """Send one agent its job. Returns (text, cost in dollars)."""
    a = AGENTS[name]
    body = {"model": a["model"], "max_tokens": 4000, "reasoning": {"effort": "low"},
            "messages": [{"role": "user", "content": a["job"].format(**fill)}]}
    req = urllib.request.Request("https://openrouter.ai/api/v1/chat/completions", json.dumps(body).encode(),
                                 {"Authorization": "Bearer " + key(), "Content-Type": "application/json", "X-Title": "add-a-unit"})
    d = json.load(urllib.request.urlopen(req, timeout=300))
    return (d["choices"][0]["message"].get("content") or "").strip(), float(d.get("usage", {}).get("cost") or 0)

# The city's main parcel layer was empty on 29 Dec 2026. Fall back to the city's second copy of the same parcels.
ALT = "https://mappmycity.ca/arcgis/rest/services/OpenDataServices/PropertyParcels/MapServer/4"
_at = check.at
def at(layer, geom, kind="esriGeometryPoint", geo=False):
    out = _at(layer, geom, kind, geo)
    if not out and layer == check.PARCELS + "4":
        out = _at(ALT, geom, kind, geo)
        for f in out: f["attributes"].setdefault("legal_description", f["attributes"].get("LEGAL1") or "")
    return out
check.at = at

AGENTS = {
    "analyst": {"model": "openai/gpt-6.1-terra", "web": False,
        "job": "You are the ANALYST helping a real estate agent answer a buyer. Use ONLY the REPORT below (lot facts from the city map and quoted rules from the zoning by-law). Never add a rule, number or promise that is not in it. Plain, simple English.\nReply only as JSON:\n{{\"short_answer\": \"2-3 sentences, starting with Likely yes / Likely no / Cannot tell, and why\",\n \"confirmed\": [{{\"point\": \"one plain sentence\", \"section\": \"by-law section exactly as written in the report, e.g. 5.99.80.1.1.a\", \"page\": 77}}],\n \"watch_out\": [{{\"point\": \"a limit or condition that could block or shrink the plan\", \"section\": \"...\", \"page\": 0}}],\n \"not_known\": [\"things the report says were not checked or are unclear\"],\n \"ask_city\": [\"exact questions the buyer should ask the city before spending money\"]}}\n4 to 6 confirmed points, 2 to 4 watch_out, 2 to 4 not_known, 3 to 4 ask_city. Every confirmed and watch_out point needs the section and PDF page of the quote it comes from. {fix}\n\nBUYER'S QUESTION: {task}\n\nREPORT:\n{report}"},
    "auditor": {"model": "x-ai/grok-4.7", "web": False,
        "job": "You are the CHECKER. Reply only as JSON: {{\"score\": 1-10, \"problem\": \"biggest problem in one line, or none\"}}. Read the ANSWER against the REPORT. Give 8 or more only if: every point is supported by a quote in the report; no number is changed; it does not promise the plan is legal or will be approved; unknown things are stated as unknown; it answers the buyer's question.\n\nBUYER'S QUESTION: {task}\n\nREPORT:\n{report}\n\nANSWER:\n{draft}"},
}

def parse(s):
    return json.loads(re.search(r"\{.*\}", s, re.S).group(0))

def run(address, question):
    t0, cost = time.time(), 0.0
    yield {"agent": "map", "state": "working"}
    try:
        d = check.lookup(address)
    except SystemExit as ex:
        yield {"agent": "desk", "state": "error", "text": str(ex)}; return
    yield {"agent": "map", "state": "done", "address": d["address"], "zones": d["zones"], "area": round(d["area"]),
           "buildings": [round(x) for x in d["footprints"]], "exceptions": len(d["s20"]), "heritage": len(d["heritage"]), "coa": len(d["coa"])}
    yield {"agent": "bylaw", "state": "working"}
    r = check.build(d); report = "\n".join(r.lines)
    cites = {(s, n) for s, n, _ in r.quotes}
    yield {"agent": "bylaw", "state": "done", "matched": len(r.quotes), "withheld": r.withheld, "pdf": check.PDF_URL,
           "supported": any(z in check.ZONES for z in d["zones"])}
    fix, ans, score, bad = "", None, 0, []
    for rnd in range(1, 4):
        yield {"agent": "analyst", "state": "working", "round": rnd}
        raw, c = ask("analyst", task=question, report=report, fix=fix); cost += c
        try: ans = parse(raw)
        except Exception: fix = "Your last reply was not valid JSON."; continue
        yield {"agent": "analyst", "state": "done", "round": rnd}
        yield {"agent": "checker", "state": "working", "round": rnd}
        pts = ans.get("confirmed", []) + ans.get("watch_out", [])
        bad = [p for p in pts if (str(p.get("section", "")).lstrip("s."), p.get("page")) not in cites]
        v, c = ask("auditor", task=question, report=report, draft=json.dumps(ans, indent=1)); cost += c
        try: v = parse(v)
        except Exception: v = {"score": 0, "problem": "unreadable"}
        score = int(v["score"]); ok = score >= 8 and not bad
        prob = (f"{len(bad)} citation(s) are not in the by-law report: " + "; ".join(f"s.{p.get('section')} p.{p.get('page')}" for p in bad)) if bad else v.get("problem", "")
        yield {"agent": "checker", "state": "done", "round": rnd, "score": score, "passed": ok, "problem": prob, "cites": len(pts), "cites_ok": len(pts) - len(bad)}
        if ok: break
        fix = f"The checker rejected your last answer: {prob}. Use only section and page pairs that appear in the report."
    yield {"agent": "desk", "state": "final", "passed": score >= 8 and not bad, "answer": ans, "address": d["address"], "rounds": rnd,
           "seconds": round(time.time() - t0, 1), "cost": round(cost, 4)}

class Web(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        if u.path == "/run":
            q = urllib.parse.parse_qs(u.query)
            self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.send_header("Cache-Control", "no-cache"); self.end_headers()
            try:
                for e in run(q.get("address", [""])[0][:80], q.get("q", [""])[0][:300]):
                    self.wfile.write(f"data: {json.dumps(e)}\n\n".encode()); self.wfile.flush()
            except Exception as ex:
                self.wfile.write(f"data: {json.dumps({'agent': 'desk', 'state': 'error', 'text': str(ex)[:200]})}\n\n".encode())
            return
        body = (Path(__file__).parent / "unit.html").read_bytes()
        self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8"); self.end_headers(); self.wfile.write(body)

if __name__ == "__main__":
    if "--web" in sys.argv:
        key(); print("Open http://localhost:8765"); ThreadingHTTPServer(("127.0.0.1", 8765), Web).serve_forever()
    elif len(sys.argv) < 2: sys.exit(__doc__)
    else:
        q = sys.argv[2] if len(sys.argv) > 2 else "Can my buyer add a basement suite and a backyard home here?"
        for e in run(sys.argv[1], q): print(json.dumps(e, indent=1, ensure_ascii=False)[:3500], "\n")
