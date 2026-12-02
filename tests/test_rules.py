import pytest

from swatchlogic.rules import RuleError, load_rules, run_rules, safe_eval
from swatchlogic.quote import Brief, context


def test_safe_eval_basics():
    ctx = {"a": 3, "fabric": "velvet", "pile": True}
    assert safe_eval("a > 2 and fabric in ['velvet', 'chenille']", ctx)
    assert safe_eval("max(a, 10) - 1", ctx) == 9
    assert safe_eval("'x' if pile else 'y'", ctx) == "x"


@pytest.mark.parametrize("expr", ["__import__('os')", "a.__class__", "open('f')", "[x for x in a]", "lambda: 1"])
def test_safe_eval_rejects_code(expr):
    with pytest.raises(RuleError):
        safe_eval(expr, {"a": 1})


def test_unknown_field_is_an_error():
    with pytest.raises(RuleError):
        safe_eval("colour == 'red'", {})


def test_rule_file_loads_and_ids_unique():
    rules = load_rules()
    assert len({r.id for r in rules}) == len(rules) > 15


def _ctx(**kw):
    b = Brief("C01", kw.pop("product", "swatch_book"), kw.pop("fabric"), 24, 150, **kw)
    return context(b, "trade")


@pytest.mark.parametrize("fabric,finish", [("velvet", "overlocked"), ("vinyl_wallcovering", "guillotine"),
                                           ("faux_leather", "guillotine"), ("linen_blend", "fused"),
                                           ("cotton_print", "pinked")])
def test_finish_is_derived_in_order(fabric, finish):
    product = "pattern_book" if fabric == "vinyl_wallcovering" else "swatch_book"
    res = run_rules(load_rules(), _ctx(fabric=fabric, product=product), "pre")
    assert res.ctx["finish"] == finish and not res.blocked


def test_pinked_velvet_is_blocked_with_fix():
    res = run_rules(load_rules(), _ctx(fabric="velvet", finish="pinked"), "pre")
    assert res.blocked
    assert res.of_kind("block")[0].rule.fix == {"finish": "overlocked"}


def test_premium_needs_full_repeat():
    ctx = context(Brief("C01", "swatch_book", "linen_blend", 24, 150), "premium")
    assert run_rules(load_rules(), ctx, "pre").ctx["min_repeat_fraction"] == 1.0
