"""Rule recommendation: find tacit knowledge hiding in the job history.

Scan segments of completed jobs (single attributes and pairs) for unusually high
remake rates or cost overruns against the standard costing. Each strong finding
becomes a *candidate rule* in the same YAML form as the rule base, with its
evidence. A person approves or rejects it; nothing enters the rule base on its own.

A finding the current rule base already handles is reported as "confirms R..".
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .catalogue import FABRICS
from .rules import Rule, run_rules

ATTRS = ["product", "fabric", "finish", "binding", "cards_band", "qty_band", "customer_id"]
# segments a planner would recognise as a rule; arbitrary pairs mostly find confounding
SEGMENTS = [("product",), ("fabric",), ("finish",), ("binding",), ("qty_band",), ("customer_id",),
            ("fabric", "finish"), ("product", "fabric"), ("binding", "cards_band"), ("product", "qty_band"),
            ("customer_id", "product")]


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return 0.0, 1.0
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return float(c - h), float(c + h)


def _bands(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["cards_band"] = pd.cut(df["cards"], [0, 1, 20, 40, 1000], labels=["1", "2-20", "21-40", "over 40"]).astype(str)
    df["qty_band"] = pd.cut(df["qty"], [0, 50, 400, 10 ** 7], labels=["under 50", "50-400", "over 400"]).astype(str)
    for c in ATTRS:
        df[c] = df[c].astype(str)
    df["overrun"] = df["actual_cost_unit"] / df["std_cost_unit"] - 1
    return df


def scan(hist: pd.DataFrame, min_n: int = 15) -> pd.DataFrame:
    done = _bands(hist[hist.won == 1])
    base_remake = done["remake"].mean()
    base_over = done["overrun"].median()
    rows = []
    for attrs in SEGMENTS:
        if True:
            for key, g in done.groupby(list(attrs)):
                n = len(g)
                if n < min_n:
                    continue
                key = key if isinstance(key, tuple) else (key,)
                r = int(g["remake"].sum())
                lo, hi = wilson(r, n)
                boot = np.random.default_rng(0).choice(g["overrun"].to_numpy(), (400, n)).mean(axis=1)
                rows.append(dict(segment=dict(zip(attrs, key)), n=n, remakes=r, remake_rate=r / n, remake_lo=lo,
                                 overrun=g["overrun"].mean(), overrun_lo=float(np.quantile(boot, 0.025)),
                                 last_seen=g["quoted_on"].max(), recent_n=int((g["quoted_on"] > done["quoted_on"].max()
                                                                              - pd.DateOffset(months=12)).sum())))
    seg = pd.DataFrame(rows)
    seg["quality"] = (seg["remake_lo"] > 2 * base_remake) & (seg["remake_rate"] >= 0.12)
    seg["cost"] = seg["overrun_lo"] > base_over + 0.08
    seg = seg[seg["quality"] | seg["cost"]].copy()
    # keep a pair only if it beats the rest of BOTH parent segments, i.e. the
    # combination matters, not just one of its attributes
    keep = []
    for _, s in seg.iterrows():
        if len(s["segment"]) == 1:
            keep.append(True)
            continue
        ok = True
        for a, v in s["segment"].items():
            other = {b: w for b, w in s["segment"].items() if b != a}
            parent = done
            for b, w in other.items():
                parent = parent[parent[b] == w]
            rest = parent[parent[a] != v]
            if len(rest) < 8:
                continue
            better = ((s["quality"] and s["remake_rate"] >= 2 * rest["remake"].mean() + 0.05)
                      or (s["cost"] and s["overrun"] >= rest["overrun"].mean() + 0.06))
            ok &= bool(better)
        keep.append(ok)
    seg = seg[keep]
    # drop a single attribute that a kept pair explains
    pair_items = [set(s["segment"].items()) for _, s in seg.iterrows() if len(s["segment"]) == 2]
    seg = seg[[len(s["segment"]) == 2 or not any(set(s["segment"].items()) <= p for p in pair_items)
               for _, s in seg.iterrows()]]
    # explain-away: strongest finding first; a later segment must still stand
    # out once the jobs already explained by accepted findings are removed
    seg = pd.concat([seg[seg["quality"]].sort_values("remake_lo", ascending=False),
                     seg[~seg["quality"]].sort_values("overrun_lo", ascending=False)])
    taken_q = pd.Series(False, index=done.index)
    taken_all = pd.Series(False, index=done.index)
    accepted = []
    for i, s in seg.iterrows():
        mask = pd.Series(True, index=done.index)
        for a, v in s["segment"].items():
            mask &= done[a] == v
        rest = done[mask & ~(taken_q if s["quality"] else taken_all)]
        if len(rest) < min_n:
            continue
        if s["quality"]:
            lo, _ = wilson(int(rest["remake"].sum()), len(rest))
            if not (lo > 2 * base_remake and rest["remake"].mean() >= 0.12):
                continue
            taken_q |= mask
        else:
            o = rest["overrun"]
            if not (o.mean() - 1.96 * o.std(ddof=1) / np.sqrt(len(o)) > base_over + 0.08):
                continue
        taken_all |= mask
        accepted.append(i)
    seg = seg.loc[accepted].copy()
    seg["base_remake"], seg["base_overrun"] = base_remake, base_over
    return seg.reset_index(drop=True)


def _describe(seg: dict) -> str:
    parts = []
    for a, v in seg.items():
        if a == "fabric":
            parts.append(FABRICS[v]["label"].lower())
        elif a == "finish":
            parts.append(f"{v} edge")
        elif a == "cards_band":
            parts.append(f"{v} cards")
        elif a == "qty_band":
            parts.append(f"runs {v}")
        elif a == "customer_id":
            parts.append(f"customer {v}")
        else:
            parts.append(v.replace("_", " "))
    return " + ".join(parts)


def _condition(seg: dict) -> str:
    out = []
    for a, v in seg.items():
        if a == "cards_band":
            out.append({"1": "cards == 1", "2-20": "cards >= 2 and cards <= 20", "21-40": "cards >= 21 and cards <= 40",
                        "over 40": "cards > 40"}[v])
        elif a == "qty_band":
            out.append({"under 50": "qty < 50", "50-400": "qty >= 50 and qty <= 400", "over 400": "qty > 400"}[v])
        else:
            out.append(f"{'customer_id' if a == 'customer_id' else a} == '{v}'")
    return " and ".join(out)


def _example_ctx(hist: pd.DataFrame, seg: dict) -> dict | None:
    m = pd.Series(True, index=hist.index)
    h = _bands(hist)
    for a, v in seg.items():
        m &= h[a] == v
    if not m.any():
        return None
    r = hist[m].iloc[-1]
    F = FABRICS[str(r["fabric"])]
    return dict(product=str(r["product"]), fabric=str(r["fabric"]), finish=str(r["finish"]), designs=int(r["designs"]),
                qty=int(r["qty"]), lead_days=int(r["lead_days"]), repeat_w=int(r["repeat_w"]),
                repeat_h=int(r["repeat_h"]), customer_tier=str(r["tier"]), customer_id=str(r["customer_id"]),
                fabric_pile=F["pile"], fabric_fray=F["fray"], fabric_sheer=F["sheer"], is_wallcovering=F["wall"],
                fabric_gsm=F["gsm"], min_repeat_fraction=0.5, cards=int(r["cards"]), binding=str(r["binding"]),
                swatch_w=int(r["swatch_w"]), swatch_h=int(r["swatch_h"]), per_card=int(r["per_card"]),
                weight_kg=float(r["weight_kg"]))


def recommend(hist: pd.DataFrame, rules: list[Rule], min_n: int = 15) -> list[dict]:
    seg = scan(hist, min_n)
    done = _bands(hist[hist.won == 1])
    out, n = [], 0
    for _, s in seg.iterrows():
        segment = s["segment"]
        ctx = _example_ctx(hist, segment)
        covered = []
        if ctx:
            for stage in ("pre", "post"):
                fields = {"cards_band": "cards", "qty_band": "qty"}
                names = [fields.get(a, a) for a in segment]
                covered += [f.rule.id for f in run_rules(rules, ctx, stage).fired
                            if (f.rule.kind == "block" and s["quality"])
                            or (f.rule.kind == "price" and not s["quality"] and "pct" in f.rule.adjust
                                and any(nm in f.rule.when for nm in names))]
        n += 1
        rid = f"S{n:02d}"
        what = _describe(segment)
        cond = _condition(segment)
        stage = "post" if any(a in segment for a in ("binding", "cards_band")) else "pre"
        if s["quality"]:
            fix = {}
            if "fabric" in segment and "finish" in segment:
                alt = (done[(done.fabric == segment["fabric"]) & (done.finish != segment["finish"])]
                       .groupby("finish")["remake"].agg(["mean", "size"]))
                alt = alt[alt["size"] >= 8].sort_values("mean")
                if len(alt):
                    fix = {"finish": alt.index[0]}
            kind = "block" if fix else "warn"
            msg = (f"{s['remakes']} of {s['n']} past jobs ({s['remake_rate']:.0%}) were remade, against "
                   f"{s['base_remake']:.0%} across all jobs.")
            if fix:
                art = "an" if fix["finish"][0] in "aeiou" else "a"
                msg += f" Use {art} {fix['finish']} edge instead."
            rule = dict(id=rid, title=f"Remake risk: {what}", kind=kind, stage=stage, when=cond, message=msg,
                        fix=fix, source=f"Mined from {s['n']} completed jobs", origin="mined")
        else:
            pct = int(round((s["overrun"] - s["base_overrun"]) * 100))
            rule = dict(id=rid, title=f"Cost uplift: {what}", kind="price", stage=stage, when=cond,
                        adjust={"pct": pct}, message=f"Actual cost ran {s['overrun']:+.0%} over standard on "
                                                     f"{s['n']} jobs.", source=f"Mined from {s['n']} completed jobs",
                        origin="mined")
        out.append(dict(id=rid, what=what, kind=rule["kind"], n=int(s["n"]), remake_rate=float(s["remake_rate"]),
                        base_remake=float(s["base_remake"]), overrun=float(s["overrun"]),
                        recent_n=int(s["recent_n"]), last_seen=pd.Timestamp(s["last_seen"]).date().isoformat(),
                        covered_by=sorted(set(covered)), rule=rule))
    return out
