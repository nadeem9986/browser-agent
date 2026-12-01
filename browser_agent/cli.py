"""python -m browser_agent.cli "goal" --url https://example.com [--allow example.com] [--show] [--max-steps 12]"""
import argparse, json, os
from playwright.sync_api import sync_playwright
from browser_agent.agent import Agent
from browser_agent.llm import chat

def main():
    a = argparse.ArgumentParser(); a.add_argument("goal"); a.add_argument("--url"); a.add_argument("--allow", action="append")
    a.add_argument("--max-steps", type=int, default=12); a.add_argument("--show", action="store_true", help="show the browser window")
    a.add_argument("--allow-risky", action="store_true"); a = a.parse_args()
    with sync_playwright() as p:
        b = p.chromium.launch(headless=not a.show); page = b.new_page()
        res = Agent(chat, page, a.max_steps, a.allow, a.allow_risky).run(a.goal, a.url); b.close()
    os.makedirs("runs", exist_ok=True); json.dump(res, open("runs/last.json", "w"), indent=1)
    print("\nstatus:", res["status"]); print("answer:", res["answer"])

if __name__ == "__main__":
    main()
