"""A small, explainable business-rule engine.

Rules live in YAML (``rules/rules.yaml``) so production staff can read them and
they are versioned in git. Each rule has a condition written as a plain
expression over the job context, a kind, and a source: who it came from and when.

Kinds
  set    derive a value (for example the default edge finish for a fabric)
  block  a hard rule: the job cannot be quoted as specified
  warn   a soft rule: allowed, but someone must sign it off
  price  a price adjustment (percentage, per swatch, per item) or a margin floor

Expressions are evaluated by a whitelisted AST walker, never by ``eval``.
"""
from __future__ import annotations

import ast
import operator
from dataclasses import dataclass, field
from pathlib import Path

import yaml

RULES_FILE = Path(__file__).resolve().parent / "rules" / "rules.yaml"

_BIN = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
        ast.Div: operator.truediv, ast.Mod: operator.mod}
_CMP = {ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt, ast.LtE: operator.le,
        ast.Gt: operator.gt, ast.GtE: operator.ge,
        ast.In: lambda a, b: a in b, ast.NotIn: lambda a, b: a not in b}
_FUNCS = {"min": min, "max": max, "round": round, "abs": abs}


class RuleError(ValueError):
    pass


def safe_eval(expr: str, ctx: dict):
    """Evaluate a rule expression against ``ctx`` using only whitelisted syntax."""
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as e:
        raise RuleError(f"cannot parse {expr!r}: {e.msg}") from e
    return _ev(tree.body, ctx, expr)


def _ev(n, ctx, src):
    if isinstance(n, ast.Constant):
        return n.value
    if isinstance(n, ast.Name):
        if n.id in ("True", "False", "None"):
            return {"True": True, "False": False, "None": None}[n.id]
        if n.id not in ctx:
            raise RuleError(f"unknown field {n.id!r} in {src!r}")
        return ctx[n.id]
    if isinstance(n, ast.BoolOp):
        vals = (_ev(v, ctx, src) for v in n.values)
        return all(vals) if isinstance(n.op, ast.And) else any(vals)
    if isinstance(n, ast.UnaryOp):
        v = _ev(n.operand, ctx, src)
        if isinstance(n.op, ast.Not):
            return not v
        if isinstance(n.op, ast.USub):
            return -v
    if isinstance(n, ast.BinOp) and type(n.op) in _BIN:
        return _BIN[type(n.op)](_ev(n.left, ctx, src), _ev(n.right, ctx, src))
    if isinstance(n, ast.Compare):
        left = _ev(n.left, ctx, src)
        for op, comp in zip(n.ops, n.comparators):
            right = _ev(comp, ctx, src)
            if type(op) not in _CMP or not _CMP[type(op)](left, right):
                return False
            left = right
        return True
    if isinstance(n, (ast.List, ast.Tuple, ast.Set)):
        return [_ev(e, ctx, src) for e in n.elts]
    if isinstance(n, ast.IfExp):
        return _ev(n.body, ctx, src) if _ev(n.test, ctx, src) else _ev(n.orelse, ctx, src)
    if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in _FUNCS and not n.keywords:
        return _FUNCS[n.func.id](*[_ev(a, ctx, src) for a in n.args])
    raise RuleError(f"syntax not allowed in rules: {ast.dump(n)[:60]} in {src!r}")


@dataclass
class Rule:
    id: str
    title: str
    kind: str
    when: str
    stage: str = "pre"
    message: str = ""
    set: dict = field(default_factory=dict)
    adjust: dict = field(default_factory=dict)
    fix: dict = field(default_factory=dict)
    source: str = ""
    added: str = ""
    enabled: bool = True
    origin: str = "captured"        # captured from staff, or mined from data and approved

    def __post_init__(self):
        if self.kind not in ("set", "block", "warn", "price"):
            raise RuleError(f"{self.id}: unknown kind {self.kind!r}")
        if self.stage not in ("pre", "post"):
            raise RuleError(f"{self.id}: unknown stage {self.stage!r}")
        ast.parse(self.when, mode="eval")


@dataclass
class Firing:
    rule: Rule
    detail: str


@dataclass
class RuleResult:
    ctx: dict
    fired: list = field(default_factory=list)

    def of_kind(self, kind):
        return [f for f in self.fired if f.rule.kind == kind]

    @property
    def blocked(self):
        return bool(self.of_kind("block"))


def load_rules(path: Path = RULES_FILE, extra: list[dict] | None = None) -> list[Rule]:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or []
    rules = [Rule(**r) for r in raw + list(extra or [])]
    ids = [r.id for r in rules]
    dup = {i for i in ids if ids.count(i) > 1}
    if dup:
        raise RuleError(f"duplicate rule ids: {sorted(dup)}")
    return rules


def run_rules(rules: list[Rule], ctx: dict, stage: str) -> RuleResult:
    """Apply the rules of one stage. ``set`` rules run first, in file order, so
    later checks see the derived values."""
    ctx = dict(ctx)
    res = RuleResult(ctx)
    active = [r for r in rules if r.enabled and r.stage == stage]
    for r in (x for x in active if x.kind == "set"):
        if safe_eval(r.when, ctx):
            changes = {k: safe_eval(str(v), ctx) for k, v in r.set.items()}
            ctx.update(changes)
            res.fired.append(Firing(r, ", ".join(f"{k} = {v}" for k, v in changes.items())))
    for r in (x for x in active if x.kind != "set"):
        if safe_eval(r.when, ctx):
            res.fired.append(Firing(r, r.message))
    res.ctx = ctx
    return res


def price_adjustments(fired: list[Firing], base_unit: float, swatches: int) -> tuple[float, list[tuple[str, float]], float]:
    """Return (adjusted unit price, itemised adjustments, margin floor)."""
    lines, floor = [], 0.0
    price = base_unit
    for f in fired:
        if f.rule.kind != "price":
            continue
        a = f.rule.adjust
        delta = 0.0
        if "pct" in a:
            delta += base_unit * a["pct"] / 100
        if "per_swatch" in a:
            delta += a["per_swatch"] * swatches
        if "per_item" in a:
            delta += a["per_item"]
        if "floor_margin" in a:
            floor = max(floor, a["floor_margin"])
        if delta:
            lines.append((f"{f.rule.id} {f.rule.title}", delta))
            price += delta
    return price, lines, floor


def rule_to_yaml(rule: dict) -> str:
    return yaml.safe_dump([rule], sort_keys=False, allow_unicode=True)
