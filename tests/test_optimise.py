import pytest

from swatchlogic.catalogue import BINDINGS, GAP_MM
from swatchlogic.optimise import Infeasible, design

CASES = [
    dict(product="swatch_book", fabric="velvet", finish="overlocked", designs=36, qty=200, repeat_w=64, repeat_h=64),
    dict(product="swatch_book", fabric="cotton_print", finish="pinked", designs=40, qty=500, repeat_w=150,
         repeat_h=150, min_repeat_fraction=1.0),
    dict(product="pattern_book", fabric="vinyl_wallcovering", finish="guillotine", designs=40, qty=120,
         repeat_w=530, repeat_h=640),
    dict(product="hanging_card", fabric="linen_blend", finish="fused", designs=8, qty=300, repeat_w=90, repeat_h=90),
    dict(product="header_card", fabric="boucle", finish="overlocked", designs=1, qty=1000, repeat_w=40, repeat_h=40),
]


@pytest.mark.parametrize("brief", CASES)
@pytest.mark.parametrize("size_value", [0.0, 0.05])
def test_design_respects_every_constraint(brief, size_value):
    d = design(**brief, size_value=size_value)
    frac = brief.get("min_repeat_fraction", 0.5)
    assert d["cols"] * d["swatch_w"] + (d["cols"] + 1) * GAP_MM <= d["card_w"]
    assert d["rows"] * d["swatch_h"] + (d["rows"] + 1) * GAP_MM + d["header_mm"] <= d["card_h"]
    assert d["cards"] * d["per_card"] >= brief["designs"] > (d["cards"] - 1) * d["per_card"]
    assert d["swatch_w"] >= brief["repeat_w"] * frac - 5 and d["swatch_h"] >= brief["repeat_h"] * frac - 5
    assert d["cards"] <= BINDINGS[d["binding"]]["max_cards"]
    assert d["weight_kg"] <= BINDINGS[d["binding"]]["max_kg"]


def test_bigger_swatch_costs_more():
    b = CASES[0]
    small, big = design(**b, size_value=0.0), design(**b, size_value=0.1)
    assert big["swatch_w"] * big["swatch_h"] > small["swatch_w"] * small["swatch_h"]
    assert big["cost"]["total"] > small["cost"]["total"]


def test_impossible_repeat_is_reported():
    with pytest.raises(Infeasible):
        design("header_card", "cotton_print", "pinked", 1, 100, 400, 400, min_repeat_fraction=1.0)
