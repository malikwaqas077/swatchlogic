"""From a customer brief to an explained quote.

    brief ─► rules (pre) ─► CP-SAT design ─► rules (post) ─► standard cost
          ─► learned cost ─► price suggestion ─► similar jobs ─► exceptions
"""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from .catalogue import FABRICS
from .learn import Models, add_features
from .optimise import Infeasible, design
from .rules import Rule, price_adjustments, run_rules


@dataclass
class Brief:
    customer_id: str
    product: str
    fabric: str
    designs: int
    qty: int
    lead_days: int = 20
    repeat_w: int = 100
    repeat_h: int = 100
    finish: str = "auto"
    size_value: float = 0.03
    min_win: float = 0.55          # pricing policy: best expected margin with at least this win chance


@dataclass
class Quote:
    brief: Brief
    ctx: dict
    fired: list = field(default_factory=list)
    blocked: bool = False
    design: dict | None = None
    error: str = ""
    std_cost: float = 0.0
    model_cost: float = 0.0
    price: float = 0.0
    price_lines: list = field(default_factory=list)
    floor_margin: float = 0.0
    win_prob: float = 0.0
    curve: pd.DataFrame | None = None
    similar: pd.DataFrame | None = None
    exceptions: list = field(default_factory=list)
    explanation: list = field(default_factory=list)
    autofixed: list = field(default_factory=list)
    cost_basis: float = 0.0

    def summary(self) -> dict:
        d = self.design or {}
        return dict(blocked=self.blocked, error=self.error,
                    rules=[dict(id=f.rule.id, kind=f.rule.kind, title=f.rule.title, detail=f.detail) for f in self.fired],
                    design={k: d.get(k) for k in ("card_w", "card_h", "cards", "cols", "rows", "swatch_w", "swatch_h",
                                                  "binding", "weight_kg", "repeat_shown")} if d else None,
                    standard_cost=round(self.std_cost, 2), expected_cost=round(self.model_cost, 2),
                    price=round(self.price, 2), win_probability=round(self.win_prob, 3),
                    exceptions=self.exceptions, explanation=self.explanation)


def context(b: Brief, tier: str) -> dict:
    F = FABRICS[b.fabric]
    return dict(product=b.product, fabric=b.fabric, finish=b.finish, designs=b.designs, qty=b.qty,
                lead_days=b.lead_days, repeat_w=b.repeat_w, repeat_h=b.repeat_h, customer_tier=tier,
                customer_id=b.customer_id, fabric_pile=F["pile"], fabric_fray=F["fray"], fabric_sheer=F["sheer"],
                is_wallcovering=F["wall"], fabric_gsm=F["gsm"], min_repeat_fraction=0.5)


def make_quote(b: Brief, rules: list[Rule], models: Models, tiers: dict) -> Quote:
    tier = tiers.get(b.customer_id, "trade")
    q = Quote(b, context(b, tier))
    pre = run_rules(rules, q.ctx, "pre")
    blocks = pre.of_kind("block")
    if blocks and b.finish == "auto" and all(f.rule.fix for f in blocks):
        # the customer left the finish to us, so apply the rule's own fix
        fixes = {k: v for f in blocks for k, v in f.rule.fix.items()}
        retry = run_rules(rules, {**q.ctx, **fixes}, "pre")
        if not retry.blocked:
            q.autofixed = [(f.rule.id, fixes) for f in blocks]
            retry.fired = [f for f in pre.fired if f.rule.kind == "set"] + retry.fired
            pre = retry
    q.ctx, q.fired = pre.ctx, list(pre.fired)
    if pre.blocked:
        q.blocked = True
        q.explanation.append("The brief breaks a hard rule, so no price is given. The suggested fix is shown with each rule.")
        return q
    try:
        d = design(q.ctx["product"], q.ctx["fabric"], q.ctx["finish"], b.designs, b.qty, b.repeat_w, b.repeat_h,
                   q.ctx["min_repeat_fraction"], b.size_value)
    except Infeasible as e:
        q.blocked, q.error = True, str(e)
        return q
    q.design = d
    post = run_rules(rules, {**q.ctx, **{k: d[k] for k in ("cards", "binding", "swatch_w", "swatch_h", "per_card",
                                                            "weight_kg")}}, "post")
    q.ctx = post.ctx
    q.fired += post.fired
    if post.blocked:
        q.blocked = True
        return q

    q.std_cost = d["cost"]["total"]
    row = add_features(pd.DataFrame([{**d, "tier": tier, "lead_days": b.lead_days, "std_cost_unit": q.std_cost,
                                      "customer_id": b.customer_id}]))
    q.model_cost = float(models.predict_cost(row)[0])
    # price rules (surcharges, extra materials) add to the cost basis; the
    # markup on top is chosen from the win model, never below the margin floor
    base_cost, q.price_lines, q.floor_margin = price_adjustments(q.fired, max(q.model_cost, q.std_cost), b.designs)
    q.cost_basis = base_cost
    q.curve = models.price_curve(row, base_cost, q.floor_margin)
    ok = q.curve[q.curve["allowed"]]
    target = ok[ok["win_prob"] >= b.min_win]
    best = (target.loc[target["expected_margin"].idxmax()] if len(target)
            else ok.loc[ok["win_prob"].idxmax()])
    q.price = float(best["price"])
    q.win_prob = float(best["win_prob"])
    q.similar = models.similar(row)

    # exceptions -------------------------------------------------------------
    gap = q.model_cost / q.std_cost - 1
    if abs(gap) > 0.10:
        q.exceptions.append(f"Standard costing looks {'low' if gap > 0 else 'high'} for this job: past jobs like it "
                            f"cost {gap:+.0%} against the sheet. The price uses the learned cost.")
    sim_price = q.similar["quoted_unit"].median()
    if abs(q.price / sim_price - 1) > 0.35:
        q.exceptions.append(f"Price is {q.price / sim_price - 1:+.0%} against the five most similar past jobs "
                            f"(median £{sim_price:,.2f}). Check the specification before sending.")
    if q.similar["remake"].mean() >= 0.4:
        q.exceptions.append(f"{int(q.similar['remake'].sum())} of the 5 most similar past jobs were remade.")
    nov = models.novelty(row)
    if nov > 0.97:
        q.exceptions.append(f"Unusual specification: less typical than {nov:.0%} of past quotes. Ask production to "
                            "review before committing.")

    # plain-English explanation ----------------------------------------------
    sets = [f for f in q.fired if f.rule.kind == "set"]
    if sets:
        q.explanation.append("Derived: " + "; ".join(f"{f.detail} ({f.rule.id})" for f in sets) + ".")
    for rid, fx in q.autofixed:
        q.explanation.append(f"Corrected by {rid}: " + ", ".join(f"{k} = {v}" for k, v in fx.items())
                             + " (the customer left this to us).")
    q.explanation.append(
        f"Design: {d['cards']} x {d['card_w']}x{d['card_h']} mm card(s), {d['per_card']} swatch(es) per card at "
        f"{d['swatch_w']}x{d['swatch_h']} mm, {d['binding'].replace('_', ' ')}. Each swatch shows "
        f"{d['repeat_shown']:.0%} of the pattern repeat; item weight {d['weight_kg']:.2f} kg.")
    q.explanation.append(f"Cost: sheet £{q.std_cost:,.2f}, expected from history £{q.model_cost:,.2f} per item.")
    for name, delta in q.price_lines:
        q.explanation.append(f"Adjustment {name}: +£{delta:,.2f} per item.")
    q.explanation.append(f"Price: £{q.price:,.2f} per item ({q.price / base_cost - 1:.0%} on a cost basis of "
                         f"£{base_cost:,.2f}), estimated win chance {q.win_prob:.0%}.")
    return q
