import json, os, threading, http.server, functools
import pytest
from playwright.sync_api import sync_playwright
from browser_agent.agent import Agent, parse_action

SITE = os.path.join(os.path.dirname(__file__), "..", "demo_site")

@pytest.fixture(scope="module")
def server():
    h = functools.partial(http.server.SimpleHTTPRequestHandler, directory=SITE)
    h.log_message = lambda *a, **k: None
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), h); threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_port}"; s.shutdown()

@pytest.fixture(scope="module")
def page():
    with sync_playwright() as p:
        b = p.chromium.launch(); yield b.new_page(); b.close()

def scripted(actions):
    it = iter(actions)
    return lambda msgs: json.dumps(next(it))

def test_parse_action():
    assert parse_action('ok {"action":"scroll"} ok')["action"] == "scroll"
    with pytest.raises(ValueError): parse_action('{"action":"explode"}')

def test_finds_price(server, page):
    # ids: 1 = search input, 2 = Search button; after searching, 3 = first result link
    llm = scripted([{"action": "type", "id": 1, "text": "langgraph"}, {"action": "click", "id": 2},
                    {"action": "click", "id": 3}, {"action": "done", "answer": "$39", "evidence": "Learning LangGraph"}])
    res = Agent(llm, page, log=lambda *_: None).run("price of the LangGraph book", server + "/index.html")
    assert res["status"] == "done" and res["answer"] == "$39"
    assert page.url.startswith(server + "/book.html") and "Learning LangGraph" in page.inner_text("h1")

def test_risky_click_blocked(server, page):
    page.goto(server + "/book.html?t=X&p=1")
    obs = page.evaluate(__import__("browser_agent.agent", fromlist=["OBSERVE_JS"]).OBSERVE_JS)
    buy = next(e for e in obs["elements"] if "Buy now" in e["label"])
    assert Agent(None, page).act({"action": "click", "id": buy["id"]}, obs).startswith("BLOCKED")

def test_domain_allowlist(server, page):
    ag = Agent(None, page, allowed_domains=["example.org"])
    assert ag.run("x", server + "/index.html")["status"] == "blocked"

def test_max_steps(server, page):
    res = Agent(scripted([{"action": "scroll"}] * 3), page, max_steps=3, log=lambda *_: None).run("x", server + "/index.html")
    assert res["status"] == "max_steps"

def test_bad_reply_is_survivable(server, page):
    it = iter(["garbage", json.dumps({"action": "done", "answer": "ok", "evidence": "Books Demo Store"})])
    res = Agent(lambda m: next(it), page, log=lambda *_: None).run("x", server + "/index.html")
    assert res["status"] == "done"


def test_llm_failure_stops_cleanly(server, page):
    def boom(msgs): raise RuntimeError("provider down")
    res = Agent(boom, page, 3, ["127.0.0.1"], log=lambda *_: None).run("anything", server + "/index.html")
    assert res["status"] == "llm_error" and res["answer"] is None


def test_answer_from_memory_is_rejected(server, page):
    """A 'done' whose evidence is not a quote from the current page is refused, so the agent cannot answer from model memory."""
    llm = scripted([{"action": "done", "answer": "$99", "evidence": "the price is ninety nine"}] * 3)
    res = Agent(llm, page, 3, log=lambda *_: None).run("price of the LangGraph book", server + "/index.html")
    assert res["status"] == "max_steps" and res["answer"] is None
    assert all("REJECTED" in t["result"] for t in res["trace"])


def test_parse_action_accepts_id_aliases():
    assert parse_action('{"action":"click","element_id":4}')["id"] == 4
