"""Materials, products, card formats, finishes and bindings.

Everything here is invented for the demonstrator. A real deployment would load
these tables from the business's own price lists and production standards.
"""

LABOUR_RATE = 0.40          # GBP per minute, fully loaded (about 24 GBP/hour)
BOARD_PRICE_M2 = 2.20       # GBP per m2 of board
HEADER_PRINT = 0.25         # GBP per printed card header
KERF_MM = 6                 # allowance between swatches when cutting from the roll
GAP_MM = 8                  # gap between swatches on a card
SETUP_MIN = 45              # one-off set-up minutes per job

FABRICS = {
    # code: label, weight (g/m2), price per linear metre, roll width (mm), edge behaviour
    "cotton_print":      dict(label="Printed cotton",       gsm=180, price_m=6.5,  roll_mm=1400, pile=False, fray=1, sheer=False, wall=False),
    "linen_blend":       dict(label="Linen blend",          gsm=260, price_m=9.0,  roll_mm=1400, pile=False, fray=2, sheer=False, wall=False),
    "velvet":            dict(label="Cotton velvet",        gsm=420, price_m=14.0, roll_mm=1400, pile=True,  fray=2, sheer=False, wall=False),
    "chenille":          dict(label="Chenille",             gsm=450, price_m=12.0, roll_mm=1400, pile=True,  fray=3, sheer=False, wall=False),
    "boucle":            dict(label="Boucle",               gsm=520, price_m=16.0, roll_mm=1400, pile=False, fray=3, sheer=False, wall=False),
    "faux_leather":      dict(label="Faux leather",         gsm=600, price_m=11.0, roll_mm=1370, pile=False, fray=0, sheer=False, wall=False),
    "sheer_voile":       dict(label="Sheer voile",          gsm=90,  price_m=5.5,  roll_mm=3000, pile=False, fray=2, sheer=True,  wall=False),
    "outdoor_acrylic":   dict(label="Outdoor acrylic",      gsm=300, price_m=10.0, roll_mm=1400, pile=False, fray=1, sheer=False, wall=False),
    "wallpaper_nonwoven": dict(label="Non-woven wallpaper", gsm=150, price_m=3.5,  roll_mm=530,  pile=False, fray=0, sheer=False, wall=True),
    "vinyl_wallcovering": dict(label="Vinyl wallcovering",  gsm=320, price_m=5.0,  roll_mm=530,  pile=False, fray=0, sheer=False, wall=True),
}

FINISHES = {
    # minutes of edge finishing per swatch
    "pinked":     dict(label="Pinked edge",            minutes=0.20),
    "fused":      dict(label="Straight cut, fused",    minutes=0.35),
    "overlocked": dict(label="Overlocked edge",        minutes=0.70),
    "guillotine": dict(label="Guillotine cut",         minutes=0.10),
}
MOUNT_MIN_PER_SWATCH = 0.15
COLLATE_MIN_PER_CARD = 0.40

BINDINGS = {
    # cost per item, assembly minutes, maximum cards, maximum item weight (kg)
    "hanger":      dict(label="Hanger strip",   cost=0.15, minutes=0.3, max_cards=1,  max_kg=1.2),
    "wire_o":      dict(label="Wire-O",         cost=0.70, minutes=1.2, max_cards=30, max_kg=2.0),
    "screw_post":  dict(label="Screw post",     cost=0.90, minutes=1.5, max_cards=40, max_kg=3.0),
    "ring":        dict(label="Ring binder",    cost=1.20, minutes=1.0, max_cards=60, max_kg=4.5),
    "perfect":     dict(label="Perfect bound",  cost=1.50, minutes=2.0, max_cards=80, max_kg=10.0),
}

PRODUCTS = {
    "header_card": dict(label="Header card", min_cards=1, max_cards=1,
                        formats=[(150, 200), (200, 250)], bindings=["hanger"], header_mm=40, board_gsm=750),
    "hanging_card": dict(label="Hanging card", min_cards=1, max_cards=1,
                         formats=[(210, 297), (300, 420), (350, 500)], bindings=["hanger"], header_mm=60, board_gsm=750),
    "swatch_book": dict(label="Swatch book", min_cards=2, max_cards=60,
                        formats=[(210, 297), (250, 250), (230, 330), (300, 300)],
                        bindings=["wire_o", "screw_post", "ring"], header_mm=30, board_gsm=750),
    "pattern_book": dict(label="Wallcovering pattern book", min_cards=4, max_cards=80,
                         formats=[(530, 420), (530, 600)], bindings=["screw_post", "perfect"], header_mm=30, board_gsm=300),
}

TIERS = ["trade", "contract", "premium"]


def fabric_price_m2(code: str) -> float:
    f = FABRICS[code]
    return f["price_m"] / (f["roll_mm"] / 1000)
