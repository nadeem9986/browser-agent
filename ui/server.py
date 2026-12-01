"""Live web UI for browser-agent.   python -m ui.server   then open http://127.0.0.1:8800
Uses only the standard library plus the project's own packages. Same LLM_PROVIDER / key env vars as the CLI."""
import base64, functools, http.server, json, os, queue, threading, time
from playwright.sync_api import sync_playwright
from browser_agent.agent import Agent
from browser_agent.llm import chat

ROOT = os.path.dirname(os.path.abspath(__file__))
DEMO = os.path.join(ROOT, "..", "demo_site")
EVENTS, LOCK, STATE = [], threading.Condition(), {"running": False, "stop": False}

def push(ev):
    with LOCK:
        ev["i"] = len(EVENTS); ev["t"] = time.time(); EVENTS.append(ev); LOCK.notify_all()

def shot(page):
    try: return base64.b64encode(page.screenshot(type="jpeg", quality=60)).decode()
    except Exception: return None

def run_job(cfg):
    STATE.update(running=True, stop=False); EVENTS.clear()
    push({"kind": "start", "goal": cfg["goal"], "url": cfg["url"], "allow": cfg["allow"], "max_steps": cfg["max_steps"],
          "provider": os.getenv("LLM_PROVIDER", "pollinations"), "model": os.getenv("LLM_MODEL", "")})
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(headless=True); page = b.new_page(viewport={"width": 1100, "height": 700})
            def on_event(ev):
                if ev["kind"] == "observe":
                    o = ev["obs"]; ev["obs"] = {"url": o["url"], "title": o["title"], "text": o["text"][:600],
                                               "elements": o["elements"][:25], "n_elements": len(o["elements"])}
                    ev["shot"] = shot(page)
                elif ev["kind"] == "result": ev["shot"] = shot(page)
                push(ev)
            res = Agent(chat, page, cfg["max_steps"], cfg["allow"] or None, cfg["allow_risky"], log=lambda *_: None,
                        on_event=on_event, should_stop=lambda: STATE["stop"]).run(cfg["goal"], cfg["url"] or None)
            push({"kind": "end", "status": res["status"], "answer": res["answer"], "shot": shot(page)}); b.close()
    except Exception as e:
        push({"kind": "end", "status": "error", "answer": None, "error": f"{type(e).__name__}: {str(e)[:200]}"})
    finally:
        STATE["running"] = False

class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send(self, code, body, ctype="application/json"):
        b = body if isinstance(body, bytes) else body.encode()
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        if self.path in ("/", "/index.html"): return self.send(200, open(os.path.join(ROOT, "index.html"), "rb").read(), "text/html; charset=utf-8")
        if self.path.startswith("/events"):
            self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.send_header("Cache-Control", "no-cache"); self.end_headers()
            n = 0
            try:
                while True:
                    with LOCK:
                        if n >= len(EVENTS): LOCK.wait(timeout=15)
                        if n > len(EVENTS): n = 0        # a new run cleared the log
                        batch = EVENTS[n:]; n = len(EVENTS)
                    if not batch: self.wfile.write(b": ping\n\n")
                    for ev in batch: self.wfile.write(f"data: {json.dumps(ev)}\n\n".encode())
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError): pass
            return
        if self.path == "/state": return self.send(200, json.dumps({"running": STATE["running"], "provider": os.getenv("LLM_PROVIDER", "pollinations")}))
        self.send(404, "not found", "text/plain")
    def do_POST(self):
        cfg = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        if self.path == "/stop": STATE["stop"] = True; return self.send(200, "{}")
        if self.path == "/run":
            if STATE["running"]: return self.send(409, json.dumps({"error": "a run is already in progress"}))
            goal = (cfg.get("goal") or "").strip()
            if not goal: return self.send(400, json.dumps({"error": "goal is empty"}))
            job = {"goal": goal, "url": (cfg.get("url") or "").strip(), "allow": [d.strip() for d in (cfg.get("allow") or "").split(",") if d.strip()],
                   "max_steps": max(1, min(int(cfg.get("max_steps") or 12), 40)), "allow_risky": bool(cfg.get("allow_risky"))}
            STATE["running"] = True
            threading.Thread(target=run_job, args=(job,), daemon=True).start(); return self.send(200, "{}")
        self.send(404, "{}")

def main():
    port, demo_port = int(os.getenv("UI_PORT", "8800")), int(os.getenv("DEMO_PORT", "8765"))
    h = functools.partial(http.server.SimpleHTTPRequestHandler, directory=DEMO); h.log_message = lambda *a, **k: None
    try: threading.Thread(target=http.server.ThreadingHTTPServer(("127.0.0.1", demo_port), h).serve_forever, daemon=True).start()
    except OSError: pass   # demo store already running
    print(f"UI:        http://127.0.0.1:{port}\nDemo store: http://127.0.0.1:{demo_port}/index.html\nProvider:  {os.getenv('LLM_PROVIDER', 'pollinations')}")
    http.server.ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()

if __name__ == "__main__": main()
