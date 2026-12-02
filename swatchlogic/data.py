"""Synthetic history: six years of quotes and completed jobs in SQLite.

The generator hides a few effects that the standard costing sheet does not know
about. They stand in for the tacit knowledge that experienced staff carry and the
KTP has to make explicit:

  * boucle (fused or pinked) and chenille (fused) fray in handling and are often remade
  * pinked velvet and chenille shed pile (common until rule R10 banned it in June 2023)
  * ring-bound swatch books over 40 cards take far longer to collate
  * screw-post pattern books over 40 pages split at the spine and get rebuilt
  * overlocking heavy fabrics (over 400 gsm) is slow on the machines
  * short runs need far more set-up than the sheet allows
  * long runs get faster as the team learns the job
  * two customers send more work back for rework

None of these appear in ``costing.py``. ``learn.py`` and ``mine.py`` have to find them.

    python -m swatchlogic.data            # writes data/swatchlogic.db
"""
from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from pathlib import Path

import numpy as np

from .catalogue import FABRICS, FINISHES, LABOUR_RATE, PRODUCTS
from .costing import standard_cost
from .optimise import Infeasible, design

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "data" / "swatchlogic.db"
START, END = date(2021, 1, 4), date(2026, 10, 30)
R10_DATE = date(2023, 6, 12)
FUSSY = {"C07", "C19"}

SCHEMA = """
CREATE TABLE customers (
    customer_id TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    sector      TEXT NOT NULL,
    tier        TEXT NOT NULL CHECK (tier IN ('trade','contract','premium'))
);
CREATE TABLE quotes (
    quote_id      INTEGER PRIMARY KEY,
    quoted_on     TEXT NOT NULL,
    customer_id   TEXT NOT NULL REFERENCES customers(customer_id),
    product       TEXT NOT NULL,
    fabric        TEXT NOT NULL,
    finish        TEXT NOT NULL,
    designs       INTEGER NOT NULL CHECK (designs > 0),
    qty           INTEGER NOT NULL CHECK (qty > 0),
    lead_days     INTEGER NOT NULL,
    repeat_w      INTEGER NOT NULL,
    repeat_h      INTEGER NOT NULL,
    card_w        INTEGER NOT NULL,
    card_h        INTEGER NOT NULL,
    cards         INTEGER NOT NULL,
    per_card      INTEGER NOT NULL,
    swatch_w      INTEGER NOT NULL,
    swatch_h      INTEGER NOT NULL,
    binding       TEXT NOT NULL,
    weight_kg     REAL NOT NULL,
    std_cost_unit REAL NOT NULL,
    quoted_unit   REAL NOT NULL,
    won           INTEGER NOT NULL CHECK (won IN (0,1))
);
CREATE TABLE jobs (
    quote_id         INTEGER PRIMARY KEY REFERENCES quotes(quote_id),
    completed_on     TEXT NOT NULL,
    actual_cost_unit REAL NOT NULL,
    labour_min_unit  REAL NOT NULL,
    remake           INTEGER NOT NULL CHECK (remake IN (0,1))
);
CREATE TABLE rule_decisions (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    decided_on TEXT NOT NULL,
    rule_id    TEXT NOT NULL,
    decision   TEXT NOT NULL CHECK (decision IN ('approved','rejected')),
    by_role    TEXT NOT NULL,
    reason     TEXT NOT NULL,
    rule_yaml  TEXT NOT NULL
);
CREATE TABLE quote_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    created_on  TEXT NOT NULL,
    brief_json  TEXT NOT NULL,
    result_json TEXT NOT NULL
);
CREATE INDEX ix_quotes_date ON quotes(quoted_on);
CREATE INDEX ix_quotes_spec ON quotes(product, fabric, finish);
"""

SECTORS = ["Interiors retailer", "Contract furnisher", "Wallcovering brand", "Hospitality designer", "Fabric house"]


def _auto_finish(fabric: str) -> str:
    F = FABRICS[fabric]
    if F["wall"] or fabric == "faux_leather":
        return "guillotine"
    if F["pile"]:
        return "overlocked"
    return "fused" if F["fray"] >= 2 else "pinked"


def _allowed(fabric: str, finish: str, on: date) -> bool:
    F = FABRICS[fabric]
    if F["wall"]:
        return finish == "guillotine"
    if finish == "guillotine" and fabric != "faux_leather":
        return False
    if fabric == "faux_leather" and finish == "overlocked":
        return False
    if F["pile"] and finish == "pinked" and on >= R10_DATE:
        return False
    return True


def true_cost(d: dict, std: dict, customer: str, rng) -> tuple[float, float, bool]:
    """Hidden 'real world' cost of one item: returns (cost, labour minutes, remake)."""
    F = FABRICS[d["fabric"]]
    finishing = std["edge_finishing"]
    if F["fray"] >= 3 and d["finish"] in ("fused", "pinked"):
        finishing *= 1.6
    if F["gsm"] > 400 and d["finish"] == "overlocked":
        finishing *= 1.5
    collation = std["collation"]
    if d["product"] == "swatch_book" and d["binding"] == "ring" and d["cards"] > 40:
        collation *= 2.2
    labour_scale = 0.88 if d["qty"] > 400 else 1.0
    p_remake = 0.03
    if F["pile"] and d["finish"] == "pinked":
        p_remake = 0.35
    elif d["fabric"] == "boucle" and d["finish"] in ("fused", "pinked"):
        p_remake = 0.26 if d["finish"] == "fused" else 0.20     # loose loops pull out of an unsewn edge
    elif d["fabric"] == "chenille" and d["finish"] == "fused":
        p_remake = 0.18
    if d["product"] == "pattern_book" and d["binding"] == "screw_post" and d["cards"] > 40:
        p_remake = max(p_remake, 0.22)
    remake = bool(rng.random() < p_remake)
    setup = std["setup"] * (75 / 45 if d["qty"] < 50 else 1.0)
    labour = (finishing + std["mounting"] + collation) * labour_scale + setup
    cost = std["fabric"] + std["board_and_print"] + std["binding"] + labour
    if remake:
        cost += 0.55 * (std["fabric"] + finishing + std["mounting"])
    if customer in FUSSY:
        cost *= 1.08
    cost *= float(np.exp(rng.normal(0, 0.035)))
    return round(cost, 4), round(labour / LABOUR_RATE, 2), remake


def _brief(rng, on: date, tier: str):
    product = rng.choice(list(PRODUCTS), p=[0.15, 0.25, 0.45, 0.15])
    if product == "pattern_book":
        fabric = rng.choice(["wallpaper_nonwoven", "vinyl_wallcovering"])
    else:
        fabs = [f for f in FABRICS if not FABRICS[f]["wall"]]
        fabric = rng.choice(fabs, p=[0.18, 0.15, 0.14, 0.10, 0.12, 0.08, 0.10, 0.13])
    finish = _auto_finish(fabric)
    if rng.random() < 0.3:
        options = [f for f in FINISHES if _allowed(fabric, f, on)]
        if FABRICS[fabric]["pile"] and on < R10_DATE and rng.random() < 0.5:
            options = ["pinked"]            # the cheap option was popular before R10
        finish = rng.choice(options)
    designs = {"header_card": 1, "hanging_card": int(rng.integers(4, 17)),
               "swatch_book": int(rng.integers(12, 91)), "pattern_book": int(rng.integers(20, 61))}[product]
    qty_med = {"header_card": 1500, "hanging_card": 400, "swatch_book": 150, "pattern_book": 120}[product]
    qty = max(10, int(rng.lognormal(np.log(qty_med), 0.6)))
    if FABRICS[fabric]["wall"]:
        repeat_w, repeat_h = 530, int(rng.choice([320, 530, 640]))
    else:
        repeat_w = int(rng.integers(30, 260))
        repeat_h = int(repeat_w * rng.uniform(0.8, 1.3))
    return dict(product=str(product), fabric=str(fabric), finish=str(finish), designs=designs, qty=qty,
                repeat_w=repeat_w, repeat_h=repeat_h,
                min_repeat_fraction=1.0 if tier == "premium" else 0.5)


def build(path: Path = DB_PATH, n_quotes: int = 2800, seed: int = 7, verbose: bool = True) -> Path:
    rng = np.random.default_rng(seed)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    customers = []
    for i in range(1, 41):
        tier = str(rng.choice(["trade", "contract", "premium"], p=[0.45, 0.35, 0.2]))
        customers.append((f"C{i:02d}", f"Customer {i:02d}", str(rng.choice(SECTORS)), tier))
    con.executemany("INSERT INTO customers VALUES (?,?,?,?)", customers)
    span = (END - START).days
    days = np.sort(rng.integers(0, span, n_quotes))
    qrows, jrows, design_cache = [], [], {}
    for qid, dd in enumerate(days, start=1):
        on = START + timedelta(days=int(dd))
        cid, _, _, tier = customers[int(rng.integers(0, len(customers)))]
        b = _brief(rng, on, tier)
        key = tuple(sorted(b.items()))
        try:
            if key not in design_cache:
                design_cache[key] = design(**b, size_value=float(rng.choice([0.0, 0.02, 0.03, 0.05])), time_limit=1.0)
            d = design_cache[key]
        except Infeasible:
            continue
        std = d["cost"]
        lead = int(rng.integers(5, 41))
        markup = float(np.clip(rng.normal(0.30, 0.10), 0.05, 0.70)) + (0.15 if lead < 10 else 0.0)
        quoted = round(std["total"] * (1 + markup), 2)
        cost, labour_min, remake = true_cost(d, std, cid, rng)
        market = cost * {"trade": 1.30, "contract": 1.38, "premium": 1.50}[tier] * (1.08 if lead < 10 else 1.0)
        p_win = 1 / (1 + np.exp(-7 * (1 - quoted / market) - 0.3))
        won = int(rng.random() < p_win)
        qrows.append((qid, on.isoformat(), cid, b["product"], b["fabric"], b["finish"], b["designs"], b["qty"], lead,
                      b["repeat_w"], b["repeat_h"], d["card_w"], d["card_h"], d["cards"], d["per_card"], d["swatch_w"],
                      d["swatch_h"], d["binding"], d["weight_kg"], std["total"], quoted, won))
        if won:
            done = on + timedelta(days=lead + int(rng.integers(0, 6)))
            jrows.append((qid, done.isoformat(), cost, labour_min, int(remake)))
        if verbose and qid % 500 == 0:
            print(f"  {qid} quotes")
    con.executemany(f"INSERT INTO quotes VALUES ({','.join('?' * 22)})", qrows)
    con.executemany("INSERT INTO jobs VALUES (?,?,?,?,?)", jrows)
    con.commit()
    con.close()
    if verbose:
        print(f"wrote {path}: {len(qrows)} quotes, {len(jrows)} completed jobs")
    return path


def connect(path: Path = DB_PATH) -> sqlite3.Connection:
    if not path.exists():
        build(path)
    con = sqlite3.connect(path, check_same_thread=False)
    con.row_factory = sqlite3.Row
    return con


if __name__ == "__main__":
    build()
