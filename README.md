# SwatchLogic

**Smart design and quoting for sample books, swatch cards and display products.** Walkthrough video: [docs/SwatchLogic_Demo_Waqas_Ahmad.mp4](docs/SwatchLogic_Demo_Waqas_Ahmad.mp4) · dashboard: `streamlit run app.py` · API: `uvicorn swatchlogic.api:app`

I built this demo myself for the University of Suffolk × Pike Textiles KTP
(Smart Design Software Engineer). All the data is synthetic. The company, customers, prices, production
standards and job history are invented. I have no knowledge of Pike's real processes. The point is to
show the approach the KTP describes, working end to end.

The KTP brief is about turning a manufacturer's knowledge into a working digital system. It names
rule-based systems, business-rule modelling, rule recommendation, exception detection, pattern
recognition from historic quotes and jobs, decision support, and constraint-based optimisation. SwatchLogic
puts each of these into a single quoting workflow:

```
customer brief ─► rule engine (pre) ─► CP-SAT design optimiser ─► rule engine (post) ─► standard cost
                     │ derive / block / warn                                                   │
                     ▼                                                                         ▼
               knowledge base (YAML,           learned cost from job history ◄── gradient-boosted trees
               every rule has a source)              │
                     ▲                               ▼
     approve / reject│                     price decision (win model + margin floor)
                     │                               │
        rule recommendations ◄── mining of ──        ▼
        (with evidence)          completed jobs   similar past jobs · exceptions · plain-English explanation
```

## What each part does

| Part | File | What it does |
|---|---|---|
| **Rule engine** | `swatchlogic/rules.py`, `rules/rules.yaml` | Business rules written as readable conditions (`fabric_pile and finish == 'pinked'`). Each rule has a kind: *derive* a value, *block* a hard violation and suggest a fix, *warn* when sign-off is needed, or adjust the *price*. Every rule records its source and date. Conditions run in a whitelisted AST evaluator, so a rule written by staff can never execute code. |
| **Design optimiser** | `swatchlogic/optimise.py` | Google OR-Tools CP-SAT picks the card format, swatch grid, swatch size, number of cards and binding. Swatches must fit under the printed header. Every design gets a swatch and no card is left empty. Each swatch must show the required share of the pattern repeat (all of it for premium customers). The binding must carry both the card count and the weight. Fabric is costed by the strip actually cut from the roll. A "value of a bigger swatch" setting traces the trade-off between cost and swatch size. |
| **Standard costing** | `swatchlogic/costing.py` | The estimator's spreadsheet as code: materials, board, binding, and labour by operation. |
| **Learning from history** | `swatchlogic/learn.py` | Gradient-boosted trees learn how far actual cost differs from the sheet, using completed jobs. Nearest neighbours find similar past jobs. A logistic win model links price to win chance. An isolation forest flags unusual specifications. |
| **Rule recommendation** | `swatchlogic/mine.py` | Scans segments of completed jobs for remake rates or cost overruns well above the norm. Remake rates use Wilson intervals; overruns use bootstrap intervals. Weaker findings that a stronger one already explains are dropped. Each surviving finding becomes a candidate rule with its evidence. A person approves or rejects it, and every decision is logged. |
| **Quote** | `swatchlogic/quote.py` | Runs the whole pipeline and explains each step in plain English. If the customer left a choice to us and an approved rule blocks the default, the quote applies the rule's own fix. |
| **Data model** | `swatchlogic/data.py` | SQLite tables: `customers`, `quotes`, `jobs`, `rule_decisions` (an audit trail) and `quote_log`, with keys and CHECK constraints. |
| **API** | `swatchlogic/api.py` | A FastAPI service: `POST /quote`, `GET /rules`, `GET /health`. A CRM, web form or ERP could request rule-checked quotes in real time. |
| **Dashboard** | `app.py` | Streamlit, with five tabs: quote, design trade-off, knowledge base, learning from history, and data and API. |

## Results (synthetic history: 2,481 quotes and 1,626 completed jobs, 2021–2026)

The generator hides a few effects that the costing sheet does not know about. They stand in for the tacit
knowledge that experienced staff hold: fused or pinked boucle frays and gets remade, pinked velvet sheds
pile, overlocking heavy fabrics is slow, ring-bound books over 40 cards are slow to collate, short runs need
more set-up, and two customers send work back. The question is whether the system finds these effects
from the data.

**1. Cost prediction, forward-tested.** The model was trained on jobs quoted up to Oct 2025 and tested on
the 291 jobs quoted after that, which it never saw:

| | costing sheet | learned model |
|---|---|---|
| mean absolute error per item | 10.1% | **6.2%** |
| bias | −6.8% (under-costs) | **+0.1%** |
| 90th-percentile error | 23.0% | **15.8%** |
| 43 hardest jobs (remakes, fraying fabrics) | 23.5% | **18.4%** |

**2. Rule recommendation.** Mining the completed jobs gives six findings:

| finding | evidence | outcome |
|---|---|---|
| velvet + pinked edge → block, use overlocked | 47% remade (8 of 17) vs 8% overall | **confirms R10**, which was added in June 2023. No such jobs since. |
| boucle + fused edge → block, use overlocked | 29% remade (45 of 154) vs 8% | **new**: the old default (R04 "fraying fabrics are fused") causes this |
| velvet + overlocked edge → price +20% | cost +23% vs standard over 201 jobs | new: overlocking heavy fabric is slower than the sheet assumes |
| chenille / velvet swatch books → price uplift | cost +25% | new |
| ring binding → price uplift | cost +21% over 41 jobs | new: slow collation on big books |

In the dashboard, approving the boucle finding changes the next boucle quote straight away. The rule's
own fix (an overlocked edge) is applied, and the decision appears in the audit log.

**3. Design trade-off.** For 24 boucle designs, swatches can range from 60 mm to 250 mm. Each point is a
complete, compliant design, so a sales conversation about swatch size can start from real prices.

## Run it

```bash
pip install -r requirements.txt
python -m swatchlogic.data          # optional: rebuild the synthetic history (about 1 minute)
streamlit run app.py
uvicorn swatchlogic.api:app --port 8000
python -m pytest -q                 # 32 tests: rules, optimiser constraints, learning, mining, API
```

## What a real KTP would add

* Structured knowledge-capture sessions with production, finishing, sales and despatch staff, so the rule
  base starts from what the people at Pike know, with each rule traced to a person and a date.
* The real quote and job records, with a data-quality pass before any model is trusted.
* An estimator-in-the-loop pilot: quotes are compared with the estimator's own, and disagreements are
  reviewed every week.
* Rule versioning and tests in CI, so a change to the rule base is reviewed like a code change.
* Integration with the existing quoting, ERP and CRM systems through the API.

## Licence

MIT
