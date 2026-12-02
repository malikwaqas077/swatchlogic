from fastapi.testclient import TestClient

import swatchlogic.api as api
from swatchlogic.quote import Brief


def test_model_beats_costing_sheet(engine):
    m = engine.models.metrics
    assert m["mape_model"] < m["mape_standard"]
    assert abs(m["bias_model"]) < abs(m["bias_standard"])


def test_mining_finds_the_hidden_boucle_problem(engine):
    s = engine.suggestions()
    hit = [x for x in s if "boucle" in x["what"] and "fused" in x["what"]]
    assert hit and hit[0]["kind"] == "block" and hit[0]["rule"]["fix"] == {"finish": "overlocked"}
    assert not hit[0]["covered_by"]
    velvet = [x for x in s if "velvet" in x["what"] and "pinked" in x["what"]]
    assert not velvet or velvet[0]["covered_by"] == ["R10"]


def test_approving_a_rule_changes_the_next_quote(engine):
    b = Brief("C03", "swatch_book", "boucle", 24, 150, repeat_w=80, repeat_h=80)
    assert engine.quote(b, log=False).ctx["finish"] == "fused"
    sug = next(x for x in engine.suggestions() if "boucle" in x["what"] and "fused" in x["what"])
    engine.decide(sug, "approved", "Finishing supervisor", "test")
    q = engine.quote(b, log=False)
    assert q.ctx["finish"] == "overlocked" and q.autofixed and not q.blocked
    engine.reset_decisions()
    assert engine.quote(b, log=False).ctx["finish"] == "fused"


def test_quote_price_respects_margin_floor(engine):
    q = engine.quote(Brief("C10", "hanging_card", "linen_blend", 8, 400), log=False)
    assert not q.blocked and q.price * (1 - 0.18) >= q.cost_basis - 1e-6
    assert q.similar is not None and len(q.similar) == 5


def test_api(engine, monkeypatch):
    monkeypatch.setattr(api, "engine", lambda: engine)
    c = TestClient(api.app)
    assert c.get("/health").json()["status"] == "ok"
    assert any(r["id"] == "R10" for r in c.get("/rules").json())
    r = c.post("/quote", json=dict(customer_id="C05", product="swatch_book", fabric="velvet", designs=30, qty=120,
                                   finish="pinked"))
    assert r.status_code == 200 and r.json()["blocked"] is True
    r = c.post("/quote", json=dict(customer_id="C05", product="swatch_book", fabric="velvet", designs=30, qty=120))
    assert r.status_code == 200 and r.json()["price"] > 0
    assert c.post("/quote", json=dict(customer_id="NOPE", product="swatch_book", fabric="velvet", designs=3,
                                      qty=1)).status_code == 404
