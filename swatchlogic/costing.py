"""Standard costing: the estimator's spreadsheet, written as code.

This is the "known" model. The historic jobs show where it is wrong, which is
the gap the ML model in ``learn.py`` closes.
"""
from __future__ import annotations

import math

from .catalogue import (BINDINGS, BOARD_PRICE_M2, COLLATE_MIN_PER_CARD, FABRICS, FINISHES,
                        HEADER_PRINT, KERF_MM, LABOUR_RATE, MOUNT_MIN_PER_SWATCH, PRODUCTS, SETUP_MIN,
                        fabric_price_m2)


def n_across(fabric: str, swatch_w: int) -> int:
    return max(1, FABRICS[fabric]["roll_mm"] // (swatch_w + KERF_MM))


def fabric_metres(fabric: str, swatch_w: int, swatch_h: int, swatches: int) -> float:
    strips = math.ceil(swatches / n_across(fabric, swatch_w))
    return strips * (swatch_h + KERF_MM) / 1000


def item_weight_kg(product, card_w, card_h, cards, fabric, swatch_w, swatch_h, designs) -> float:
    board = cards * card_w * card_h * PRODUCTS[product]["board_gsm"] / 1e6
    cloth = designs * swatch_w * swatch_h * FABRICS[fabric]["gsm"] / 1e6
    return (board + cloth) / 1000


def standard_cost(d: dict) -> dict:
    """Unit cost breakdown (GBP per item) for a fully specified design ``d``.

    Needs: fabric, finish, designs, qty, cards, card_w, card_h, binding, swatch_w, swatch_h.
    """
    qty, D, cards = d["qty"], d["designs"], d["cards"]
    f = d["fabric"]
    metres = fabric_metres(f, d["swatch_w"], d["swatch_h"], D * qty)
    fabric = metres * FABRICS[f]["roll_mm"] / 1000 * fabric_price_m2(f) / qty
    board = cards * (d["card_w"] * d["card_h"] / 1e6 * BOARD_PRICE_M2 + HEADER_PRINT)
    b = BINDINGS[d["binding"]]
    lab_finish = D * FINISHES[d["finish"]]["minutes"] * LABOUR_RATE
    lab_mount = D * MOUNT_MIN_PER_SWATCH * LABOUR_RATE
    lab_collate = cards * COLLATE_MIN_PER_CARD * LABOUR_RATE + b["minutes"] * LABOUR_RATE
    setup = SETUP_MIN * LABOUR_RATE / qty
    parts = {
        "fabric": fabric, "board_and_print": board, "binding": b["cost"],
        "edge_finishing": lab_finish, "mounting": lab_mount, "collation": lab_collate, "setup": setup,
    }
    parts = {k: round(v, 4) for k, v in parts.items()}
    parts["total"] = round(sum(parts.values()), 4)
    parts["labour_min"] = round(D * (FINISHES[d["finish"]]["minutes"] + MOUNT_MIN_PER_SWATCH)
                                + cards * COLLATE_MIN_PER_CARD + b["minutes"] + SETUP_MIN / qty, 2)
    parts["fabric_m_job"] = round(metres, 2)
    return parts
