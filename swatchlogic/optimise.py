"""Constraint-based design of a sample product (Google OR-Tools CP-SAT).

Given a brief (product, fabric, number of designs, pattern repeat, edge finish)
choose the card format, swatch size, grid, number of cards and binding that
minimise cost, while the customer still sees enough of each pattern.

Hard constraints
  * swatches and gaps fit on the chosen card, under the printed header
  * every design gets one swatch; no card is left completely empty
  * each swatch shows at least ``min_repeat_fraction`` of the pattern repeat
  * the binding can hold the number of cards and the finished weight
  * swatch aspect ratio between 1:2 and 2:1
Objective
  unit cost  -  size_value x shorter swatch side   (size_value is what the customer
  will pay per extra cm of swatch, per design; 0 gives the cheapest compliant design.
  Cost grows with area while the value grows with length, so the optimum is interior.)
"""
from __future__ import annotations

import math
import time

from ortools.sat.python import cp_model

from .catalogue import (BINDINGS, BOARD_PRICE_M2, COLLATE_MIN_PER_CARD, FABRICS, FINISHES, GAP_MM,
                        HEADER_PRINT, KERF_MM, LABOUR_RATE, MOUNT_MIN_PER_SWATCH, PRODUCTS, fabric_price_m2)
from .costing import item_weight_kg, n_across, standard_cost

U = 10 ** 8            # integer units per GBP inside the model
STEP = 5               # swatch sizes in 5 mm steps


class Infeasible(Exception):
    pass


def design(product: str, fabric: str, finish: str, designs: int, qty: int, repeat_w: int, repeat_h: int,
           min_repeat_fraction: float = 0.5, size_value: float = 0.0, time_limit: float = 5.0) -> dict:
    P, F = PRODUCTS[product], FABRICS[fabric]
    m = cp_model.CpModel()
    min_side = 100 if F["wall"] else 60
    lo_w = max(min_side, math.ceil(repeat_w * min_repeat_fraction))
    lo_h = max(min_side, math.ceil(repeat_h * min_repeat_fraction))
    max_w = max(fw for fw, _ in P["formats"]) - 2 * GAP_MM
    max_h = max(fh for _, fh in P["formats"]) - 2 * GAP_MM - P["header_mm"]
    if lo_w > max_w or lo_h > max_h:
        raise Infeasible(f"a {min_repeat_fraction:.0%} repeat ({lo_w} x {lo_h} mm) cannot fit on any "
                         f"{P['label'].lower()} format")

    wu = m.NewIntVar(math.ceil(lo_w / STEP), max_w // STEP, "wu")
    hu = m.NewIntVar(math.ceil(lo_h / STEP), max_h // STEP, "hu")
    w = m.NewIntVar(0, max_w, "w")
    h = m.NewIntVar(0, max_h, "h")
    m.Add(w == STEP * wu)
    m.Add(h == STEP * hu)
    m.Add(2 * w >= h)
    m.Add(2 * h >= w)

    cols = m.NewIntVar(1, 10, "cols")
    rows = m.NewIntVar(1, 10, "rows")
    cw = m.NewIntVar(0, 10 * max_w, "cw")
    rh = m.NewIntVar(0, 10 * max_h, "rh")
    m.AddMultiplicationEquality(cw, [cols, w])
    m.AddMultiplicationEquality(rh, [rows, h])
    per = m.NewIntVar(1, 100, "per")
    m.AddMultiplicationEquality(per, [rows, cols])
    cards = m.NewIntVar(P["min_cards"], P["max_cards"], "cards")
    cp = m.NewIntVar(0, 100 * P["max_cards"], "cp")
    m.AddMultiplicationEquality(cp, [cards, per])
    m.Add(cp >= designs)
    m.Add(cp <= designs + per - 1)

    fsel = [m.NewBoolVar(f"f{i}") for i in range(len(P["formats"]))]
    m.AddExactlyOne(fsel)
    cards_f = []
    for i, (fw, fh) in enumerate(P["formats"]):
        m.Add(cw + (cols + 1) * GAP_MM <= fw).OnlyEnforceIf(fsel[i])
        m.Add(rh + (rows + 1) * GAP_MM + P["header_mm"] <= fh).OnlyEnforceIf(fsel[i])
        c = m.NewIntVar(0, P["max_cards"], f"cards_f{i}")
        m.Add(c == cards).OnlyEnforceIf(fsel[i])
        m.Add(c == 0).OnlyEnforceIf(fsel[i].Not())
        cards_f.append(c)

    bsel = {b: m.NewBoolVar(b) for b in P["bindings"]}
    m.AddExactlyOne(bsel.values())
    area = m.NewIntVar(0, max_w * max_h, "area")
    m.AddMultiplicationEquality(area, [w, h])
    # weight in grams (board + fabric), integer-rounded coefficients
    board_g = [round(fw * fh * P["board_gsm"] / 1e6) for fw, fh in P["formats"]]
    weight_g = m.NewIntVar(0, 10 ** 7, "weight_g")
    m.Add(weight_g * 10 ** 6 >= sum(bg * 10 ** 6 * c for bg, c in zip(board_g, cards_f))
          + F["gsm"] * designs * area)
    for b, sel in bsel.items():
        m.Add(cards <= BINDINGS[b]["max_cards"]).OnlyEnforceIf(sel)
        m.Add(weight_g <= int(BINDINGS[b]["max_kg"] * 1000)).OnlyEnforceIf(sel)

    # fabric actually consumed: the roll is cut in strips of n_across swatches
    nacross = m.NewIntVar(1, F["roll_mm"], "n_across")
    m.AddDivisionEquality(nacross, F["roll_mm"], w + KERF_MM)
    charged_w = m.NewIntVar(1, F["roll_mm"], "charged_w")
    m.AddDivisionEquality(charged_w, F["roll_mm"], nacross)
    charged = m.NewIntVar(0, F["roll_mm"] * (max_h + KERF_MM), "charged")
    hk = m.NewIntVar(0, max_h + KERF_MM, "hk")
    m.Add(hk == h + KERF_MM)
    m.AddMultiplicationEquality(charged, [charged_w, hk])

    card_cost = [round((fw * fh / 1e6 * BOARD_PRICE_M2 + HEADER_PRINT + COLLATE_MIN_PER_CARD * LABOUR_RATE) * U)
                 for fw, fh in P["formats"]]
    bind_cost = {b: round((BINDINGS[b]["cost"] + BINDINGS[b]["minutes"] * LABOUR_RATE) * U) for b in bsel}
    fab_coef = round(fabric_price_m2(fabric) * U / 1e6 * designs)      # per mm2 charged, all designs
    bonus_coef = round(size_value * U / 10 * designs)                  # per mm of the shorter side, all designs
    short = m.NewIntVar(0, max(max_w, max_h), "short")
    m.AddMinEquality(short, [w, h])
    labour_const = round(designs * (FINISHES[finish]["minutes"] + MOUNT_MIN_PER_SWATCH) * LABOUR_RATE * U)
    m.Minimize(sum(c * x for c, x in zip(card_cost, cards_f))
               + sum(bind_cost[b] * s for b, s in bsel.items())
               + fab_coef * charged - bonus_coef * short + labour_const)

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = time_limit
    solver.parameters.num_workers = 8
    t0 = time.perf_counter()
    status = solver.Solve(m)
    secs = time.perf_counter() - t0
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        raise Infeasible("no card format, grid and binding satisfies every constraint for this brief")

    fi = next(i for i, s in enumerate(fsel) if solver.Value(s))
    card_w, card_h = P["formats"][fi]
    out = dict(
        product=product, fabric=fabric, finish=finish, designs=designs, qty=qty,
        card_w=card_w, card_h=card_h, cards=solver.Value(cards), cols=solver.Value(cols), rows=solver.Value(rows),
        per_card=solver.Value(per), swatch_w=solver.Value(w), swatch_h=solver.Value(h),
        binding=next(b for b, s in bsel.items() if solver.Value(s)),
        header_mm=P["header_mm"], status="optimal" if status == cp_model.OPTIMAL else "feasible",
        solve_s=round(secs, 2),
    )
    out["weight_kg"] = round(item_weight_kg(product, card_w, card_h, out["cards"], fabric, out["swatch_w"],
                                            out["swatch_h"], designs), 3)
    out["n_across"] = n_across(fabric, out["swatch_w"])
    out["repeat_shown"] = round(min(out["swatch_w"] / max(repeat_w, 1), out["swatch_h"] / max(repeat_h, 1)), 2)
    out["cost"] = standard_cost(out)
    return out


def tradeoff(brief: dict, values=(0.0, 0.01, 0.02, 0.03, 0.035, 0.04, 0.045, 0.05, 0.06, 0.07, 0.08, 0.1)) -> list[dict]:
    """Re-solve at several size values to show what bigger swatches cost."""
    rows = []
    for v in values:
        try:
            d = design(**brief, size_value=v, time_limit=3.0)
        except Infeasible:
            continue
        rows.append(dict(size_value=v, unit_cost=d["cost"]["total"], swatch=f"{d['swatch_w']} x {d['swatch_h']}",
                         area_cm2=d["swatch_w"] * d["swatch_h"] / 100, cards=d["cards"],
                         card=f"{d['card_w']} x {d['card_h']}", binding=d["binding"]))
    return rows
