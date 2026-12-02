"""REST API so a CRM, web form or ERP can request quotes in real time.

    uvicorn swatchlogic.api:app --port 8000
    curl -X POST localhost:8000/quote -H "content-type: application/json" \\
         -d '{"customer_id":"C03","product":"swatch_book","fabric":"boucle","designs":24,"qty":150}'
"""
from __future__ import annotations

from functools import lru_cache
from typing import Literal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from .catalogue import FABRICS, FINISHES, PRODUCTS
from .quote import Brief

app = FastAPI(title="SwatchLogic", version="0.1.0",
              description="Rule-checked, optimised and history-informed quotes for sample products")


@lru_cache(maxsize=1)
def engine():
    from .engine import Engine
    return Engine()


class BriefIn(BaseModel):
    customer_id: str = Field(examples=["C03"])
    product: Literal[tuple(PRODUCTS)]
    fabric: Literal[tuple(FABRICS)]
    designs: int = Field(gt=0, le=200)
    qty: int = Field(gt=0, le=100_000)
    lead_days: int = Field(20, ge=1, le=120)
    repeat_w: int = Field(100, gt=0, le=2000)
    repeat_h: int = Field(100, gt=0, le=2000)
    finish: Literal[("auto",) + tuple(FINISHES)] = "auto"
    size_value: float = Field(0.03, ge=0, le=0.5)
    min_win: float = Field(0.55, ge=0, le=0.95)


@app.get("/health")
def health():
    e = engine()
    return {"status": "ok", "rules": len(e.rules), "jobs_learned_from": e.models.metrics["train_jobs"]
            + e.models.metrics["test_jobs"]}


@app.get("/rules")
def rules():
    return [dict(id=r.id, title=r.title, kind=r.kind, stage=r.stage, when=r.when, source=r.source,
                 origin=r.origin, enabled=r.enabled) for r in engine().rules]


@app.post("/quote")
def quote(b: BriefIn):
    if b.customer_id not in engine().tiers:
        raise HTTPException(404, f"unknown customer {b.customer_id}")
    q = engine().quote(Brief(**b.model_dump()))
    return q.summary()
