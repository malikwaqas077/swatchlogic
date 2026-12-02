"""Save a screenshot of each dashboard tab.   python scripts/screenshots.py OUT_DIR [port]"""
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

OUT = Path(sys.argv[1])
PORT = sys.argv[2] if len(sys.argv) > 2 else "8630"
OUT.mkdir(parents=True, exist_ok=True)
TABS = ["1 · Quote", "2 · Design trade-off", "3 · Knowledge base", "4 · Learning from history", "5 · Data & API"]

with sync_playwright() as p:
    b = p.chromium.launch(channel="msedge")
    page = b.new_page(viewport={"width": 1440, "height": 900})
    page.goto(f"http://localhost:{PORT}")
    page.get_by_text("Rules applied").wait_for(timeout=240_000)
    page.wait_for_timeout(3000)
    for i, t in enumerate(TABS):
        page.get_by_role("tab", name=t).click()
        page.wait_for_timeout(3500)
        page.screenshot(path=str(OUT / f"tab{i}.png"), full_page=True)
    b.close()
print("saved", OUT)
