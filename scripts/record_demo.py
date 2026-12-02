"""Record a captioned walkthrough of the SwatchLogic dashboard (Playwright + Edge).

    python -m streamlit run app.py --server.port 8630 --server.headless true
    python scripts/record_demo.py docs/SwatchLogic_Demo_Waqas_Ahmad.mp4
"""
import shutil
import subprocess
import sys
import time
from pathlib import Path

import imageio_ffmpeg
from playwright.sync_api import sync_playwright

URL = "http://localhost:8630"
OUT = Path(sys.argv[1]).resolve()
TMP = OUT.parent / "_video_tmp"
W, H = 1440, 900

OVERLAY_JS = """
([kind, title, sub]) => {
  let el = document.getElementById('sl-cap');
  if (!el) { el = document.createElement('div'); el.id = 'sl-cap'; document.body.appendChild(el); }
  if (kind === 'none') { el.style.display = 'none'; return; }
  if (kind === 'card') {
    el.style.cssText = 'display:flex;position:fixed;inset:0;z-index:2147483647;background:linear-gradient(135deg,#1e1b4b,#4338ca);' +
      'color:#fff;flex-direction:column;align-items:center;justify-content:center;text-align:center;padding:60px;' +
      'font-family:Segoe UI,Arial,sans-serif;';
    el.innerHTML = '<div style="font-size:52px;font-weight:700;margin-bottom:22px">' + title + '</div>' +
                   '<div style="font-size:26px;line-height:1.5;max-width:1150px;opacity:.93">' + sub + '</div>';
  } else {
    el.style.cssText = 'display:block;position:fixed;left:50%;bottom:24px;transform:translateX(-50%);z-index:2147483647;width:1150px;' +
      'background:rgba(30,27,75,.93);color:#fff;padding:16px 26px;border-radius:12px;max-width:1150px;' +
      'font-family:Segoe UI,Arial,sans-serif;box-shadow:0 8px 30px rgba(0,0,0,.35);';
    el.innerHTML = '<div style="font-size:15px;letter-spacing:.08em;text-transform:uppercase;color:#a5b4fc;margin-bottom:6px">' +
                   title + '</div><div style="font-size:22px;line-height:1.45">' + sub + '</div>';
  }
}
"""

SCROLL_JS = """(y) => { const m = document.querySelector('section.stMain') || document.querySelector('[data-testid="stMain"]')
  || document.scrollingElement; m.scrollTo({top: y, behavior: 'smooth'}); }"""


def main():
    TMP.mkdir(exist_ok=True)
    with sync_playwright() as p:
        b = p.chromium.launch(channel="msedge")
        ctx = b.new_context(viewport={"width": W, "height": H}, record_video_dir=str(TMP),
                            record_video_size={"width": W, "height": H})
        page = ctx.new_page()
        t0 = time.monotonic()
        page.goto(URL)
        page.get_by_text("Rules applied").wait_for(timeout=240_000)
        page.wait_for_timeout(2500)

        def cap(kind, title="", sub="", hold=0):
            page.evaluate(OVERLAY_JS, [kind, title, sub])
            if hold:
                page.wait_for_timeout(hold)

        def tab(name):
            page.get_by_role("tab", name=name).click()
            page.wait_for_timeout(2500)

        def scroll(y, wait=1500):
            page.evaluate(SCROLL_JS, y)
            page.wait_for_timeout(wait)

        def pick(label, option):
            page.get_by_label(label).click()
            page.wait_for_timeout(500)
            page.get_by_role("option", name=option).click()
            page.wait_for_timeout(3500)

        t_card = time.monotonic() - t0
        cap("card", "SwatchLogic",
            "Smart design and quoting for sample books, swatch cards and display products"
            "<br><br><span style='font-size:22px'>A working demonstrator by <b>Waqas Ahmad</b><br>"
            "for the University of Suffolk × Pike Textiles KTP: Smart Design Software Engineer"
            "<br><br>All data synthetic · an invented sample-book maker with six years of quotes and jobs</span>",
            7000)

        cap("bar", "The problem",
            "Quoting a sample book depends on knowledge that lives in people's heads: which edge suits which fabric, "
            "what really takes time, what gets sent back. SwatchLogic turns that into rules, an optimiser and models.",
            9000)
        cap("bar", "1 · A customer brief goes in",
            "24 boucle designs, 150 swatch books, edge finish left to us. Rule R04 picks a fused edge, the way the "
            "costing sheet always has.", 8000)
        cap("bar", "Design by constraint optimisation",
            "OR-Tools CP-SAT chooses the card format, grid, swatch size and binding: everything fits under the header, "
            "each swatch shows enough of the pattern repeat, and the binding can carry the weight.", 9500)
        scroll(450)
        cap("bar", "History disagrees with the costing sheet",
            "A gradient-boosted model trained on past jobs expects this job to cost about a third more than the "
            "sheet says, and two of the five most similar past jobs were remade. Both are flagged as exceptions.",
            9500)
        scroll(1000)
        cap("bar", "Explained, not a black box",
            "Every quote lists the rules that fired, the design, both costs and the price decision, with the most "
            "similar past jobs underneath as evidence.", 8000)
        scroll(0, 800)

        pick("Edge finish", "Pinked edge")
        pick("Material", "Cotton velvet")
        cap("bar", "Hard rules stop bad specifications",
            "Pinked velvet sheds pile. Rule R10, captured from the finishing supervisor, blocks the quote and "
            "suggests the fix: an overlocked edge.", 8500)
        pick("Material", "Boucle")
        pick("Edge finish", "Let the rules decide")

        tab("2 · Design trade-off")
        cap("bar", "What does a bigger swatch cost?",
            "The optimiser is re-run at different values of swatch size. Each point is a complete, compliant design, "
            "so sales can show the customer the real price of a larger swatch.", 9000)

        tab("3 · Knowledge base")
        cap("bar", "3 · Rules with a source",
            "Each rule is a readable YAML condition with who it came from and when. Expressions run in a whitelisted "
            "evaluator, so staff-authored rules can never execute code.", 8500)
        scroll(650)
        cap("bar", "Rule recommendation from the job history",
            "Mining six years of jobs re-discovers the velvet rule already in place, and finds a new one: fused "
            "boucle was remade 29% of the time against 8% overall.", 9500)
        page.get_by_role("button", name="Approve").nth(0).click()
        page.wait_for_timeout(4000)
        cap("bar", "A person decides",
            "Nothing enters the rule base without approval. The decision is logged with role and reason, and the "
            "rule is live immediately.", 7500)

        tab("1 · Quote")
        scroll(0, 1000)
        cap("bar", "The same brief, re-quoted",
            "The approved rule overrides the old default: boucle now gets an overlocked edge. Knowledge captured once "
            "applies to every future quote.", 9000)

        tab("4 · Learning from history")
        cap("bar", "4 · Better than the costing sheet",
            "Forward-tested on the most recent 12 months, which the model never saw: cost error falls from 10.1% to "
            "6.2%, and the sheet's 7% under-costing bias disappears.", 9500)
        scroll(700)
        cap("bar", "Exceptions in the history",
            "Loss-making jobs are listed for review. Most were remakes, the same pattern the rule miner turned into "
            "rules.", 7500)

        tab("5 · Data & API")
        cap("bar", "5 · Ready to integrate",
            "A normalised SQLite data model, and a FastAPI service so a CRM, web form or ERP can request rule-checked "
            "quotes in real time. 32 automated tests run in CI.", 8500)
        page.get_by_role("tab", name="3 · Knowledge base").click()
        page.wait_for_timeout(1500)
        reset = page.get_by_role("button", name="Reset decisions (demo)")
        if reset.count():
            reset.click()
            page.wait_for_timeout(1500)

        cap("card", "github.com/malikwaqas077/swatchlogic",
            "Python · OR-Tools CP-SAT · scikit-learn · rule engine · SQLite · FastAPI · Streamlit · pytest · CI"
            "<br><br><span style='font-size:22px'>Next, in a real KTP: knowledge-capture sessions with Pike's "
            "production and sales teams, real quote and job records, and an estimator-in-the-loop pilot"
            "<br><br>Waqas Ahmad · malikwaqas077@gmail.com</span>", 8500)
        video = page.video
        ctx.close()
        src = Path(video.path())
        b.close()

    ff = imageio_ffmpeg.get_ffmpeg_exe()
    subprocess.run([ff, "-y", "-loglevel", "error", "-ss", f"{max(t_card - 0.3, 0):.2f}", "-i", str(src),
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "23", "-preset", "medium",
                    "-movflags", "+faststart", str(OUT)], check=True)
    shutil.rmtree(TMP, ignore_errors=True)
    print("wrote", OUT, OUT.stat().st_size // 1024, "KB")


if __name__ == "__main__":
    main()
