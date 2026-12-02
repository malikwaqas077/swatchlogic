"""SwatchLogic dashboard.   streamlit run app.py"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from swatchlogic.catalogue import FABRICS, FINISHES, PRODUCTS
from swatchlogic.data import SCHEMA
from swatchlogic.engine import Engine
from swatchlogic.learn import losing_jobs
from swatchlogic.optimise import Infeasible, tradeoff
from swatchlogic.quote import Brief
from swatchlogic.rules import RuleError, safe_eval

st.set_page_config(page_title="SwatchLogic", page_icon="🧵", layout="wide")
st.markdown("""<style>
.block-container {padding-top: 1.6rem; padding-bottom: 2rem;}
.chip {display:inline-block;padding:2px 10px;border-radius:999px;font-size:0.78rem;font-weight:600;margin-right:6px}
.k-set {background:#e0e7ff;color:#3730a3} .k-block {background:#fee2e2;color:#991b1b}
.k-warn {background:#fef3c7;color:#92400e} .k-price {background:#ede9fe;color:#5b21b6}
.rule {padding:6px 0;border-bottom:1px solid rgba(128,128,128,.18)}
.big {font-size:2rem;font-weight:700;line-height:1.1}
.muted {opacity:.7;font-size:.85rem}
</style>""", unsafe_allow_html=True)

KIND_LABEL = {"set": "derive", "block": "hard rule", "warn": "sign-off", "price": "price"}
PALETTE = ["#c7d2fe", "#fbcfe8", "#bbf7d0", "#fde68a", "#bae6fd", "#ddd6fe", "#fecaca", "#a7f3d0", "#fed7aa"]


@st.cache_resource(show_spinner="Training on six years of quotes and jobs…")
def get_engine() -> Engine:
    return Engine()


E = get_engine()
M = E.models.metrics

st.title("SwatchLogic")
st.caption("Smart design and quoting for sample books, swatch cards and display products · a demonstrator by "
           "Waqas Ahmad for the University of Suffolk × Pike Textiles KTP · all data synthetic")

tabs = st.tabs(["1 · Quote", "2 · Design trade-off", "3 · Knowledge base", "4 · Learning from history",
                "5 · Data & API"])


def chip(kind):
    return f"<span class='chip k-{kind}'>{KIND_LABEL[kind]}</span>"


def card_figure(d: dict, repeat_w: int, repeat_h: int) -> go.Figure:
    W, H, hd = d["card_w"], d["card_h"], d["header_mm"]
    fig = go.Figure()
    fig.add_shape(type="rect", x0=0, y0=0, x1=W, y1=H, line=dict(color="#475569", width=2), fillcolor="#f8fafc")
    fig.add_shape(type="rect", x0=0, y0=H - hd, x1=W, y1=H, line=dict(width=0), fillcolor="#334155")
    fig.add_annotation(x=W / 2, y=H - hd / 2, text="printed header", showarrow=False, font=dict(color="white", size=11))
    gap = 8
    k = 0
    for r in range(d["rows"]):
        for c in range(d["cols"]):
            if k >= min(d["per_card"], d["designs"]):
                break
            x0 = gap + c * (d["swatch_w"] + gap)
            y1 = H - hd - gap - r * (d["swatch_h"] + gap)
            fig.add_shape(type="rect", x0=x0, y0=y1 - d["swatch_h"], x1=x0 + d["swatch_w"], y1=y1,
                          line=dict(color="#64748b", width=1), fillcolor=PALETTE[k % len(PALETTE)])
            if k == 0:
                fig.add_shape(type="rect", x0=x0, y0=y1 - min(repeat_h, d["swatch_h"]),
                              x1=x0 + min(repeat_w, d["swatch_w"]), y1=y1,
                              line=dict(color="#0f172a", width=1.5, dash="dot"))
            k += 1
    fig.update_xaxes(visible=False, range=[-10, W + 10])
    fig.update_yaxes(visible=False, range=[-10, H + 10], scaleanchor="x")
    fig.update_layout(height=380, margin=dict(l=0, r=0, t=10, b=0), plot_bgcolor="rgba(0,0,0,0)",
                      paper_bgcolor="rgba(0,0,0,0)")
    return fig


# ============================================================== 1 · Quote
with tabs[0]:
    left, right = st.columns([1, 2.1], gap="large")
    with left:
        st.subheader("Customer brief")
        cust = st.selectbox("Customer", sorted(E.tiers), index=2,
                            format_func=lambda c: f"{c} · {E.tiers[c]}")
        product = st.selectbox("Product", list(PRODUCTS), index=2, format_func=lambda p: PRODUCTS[p]["label"])
        fabs = [f for f in FABRICS if FABRICS[f]["wall"] == (product == "pattern_book")] or list(FABRICS)
        fabric = st.selectbox("Material", fabs, index=fabs.index("boucle") if "boucle" in fabs else 0,
                              format_func=lambda f: FABRICS[f]["label"])
        finish = st.selectbox("Edge finish", ["auto"] + list(FINISHES),
                              format_func=lambda f: "Let the rules decide" if f == "auto" else FINISHES[f]["label"])
        c1, c2 = st.columns(2)
        designs = c1.number_input("Designs in the range", 1, 200, 24)
        qty = c2.number_input("Quantity", 1, 100000, 150)
        c3, c4 = st.columns(2)
        rw = c3.number_input("Pattern repeat W (mm)", 10, 1500, 80 if product != "pattern_book" else 530)
        rh = c4.number_input("Pattern repeat H (mm)", 10, 1500, 80 if product != "pattern_book" else 640)
        lead = st.slider("Lead time (working days)", 3, 60, 20)
        size_value = st.slider("Value of a bigger swatch (£ per cm, per design)", 0.0, 0.10, 0.03, 0.01)
        min_win = st.slider("Pricing policy: minimum win chance", 0.30, 0.80, 0.55, 0.05)
    brief = Brief(cust, product, fabric, int(designs), int(qty), int(lead), int(rw), int(rh), finish, size_value,
                  min_win)
    q = E.quote(brief, log=False)

    with right:
        st.subheader("Rules applied")
        html = "".join(f"<div class='rule'>{chip(f.rule.kind)}<b>{f.rule.id}</b> {f.rule.title}"
                       f"{' · <i>' + f.detail + '</i>' if f.detail else ''}"
                       f"{'  <span class=muted>(mined, approved)</span>' if f.rule.origin == 'mined' else ''}</div>"
                       for f in q.fired if not (f.rule.kind == 'price' and not f.rule.adjust.get('pct')
                                                and not f.rule.adjust.get('per_swatch')))
        titles = {r.id: r.title for r in E.rules}
        html += "".join(f"<div class='rule'><span class='chip k-block'>corrected</span><b>{rid}</b> "
                        f"{titles.get(rid, '')} · <i>{', '.join(f'{k} = {v}' for k, v in fx.items())}</i>"
                        f"  <span class=muted>(mined, approved)</span></div>" for rid, fx in q.autofixed)
        st.markdown(html, unsafe_allow_html=True)
        if q.blocked:
            st.error(q.error or "This brief breaks a hard rule, so it cannot be quoted as specified.")
            for f in q.fired:
                if f.rule.kind == "block":
                    st.markdown(f"**{f.rule.id} {f.rule.title}.** {f.detail}"
                                + (f"  \nSuggested fix: `{json.dumps(f.rule.fix)}`" if f.rule.fix else ""))
        else:
            d = q.design
            k1, k2, k3, k4 = st.columns(4)
            k1.markdown(f"<div class='muted'>Price per item</div><div class='big'>£{q.price:,.2f}</div>",
                        unsafe_allow_html=True)
            k2.markdown(f"<div class='muted'>Order value</div><div class='big'>£{q.price * qty:,.0f}</div>",
                        unsafe_allow_html=True)
            k3.markdown(f"<div class='muted'>Expected margin</div><div class='big'>"
                        f"{1 - q.cost_basis / q.price:.0%}</div>", unsafe_allow_html=True)
            k4.markdown(f"<div class='muted'>Win chance</div><div class='big'>{q.win_prob:.0%}</div>",
                        unsafe_allow_html=True)
            for x in q.exceptions:
                st.warning(x, icon="⚠️")
            a, b = st.columns([1.15, 1])
            with a:
                st.markdown(f"**Design** · card 1 of {d['cards']} · {d['card_w']} x {d['card_h']} mm · "
                            f"{d['binding'].replace('_', ' ')} · {d['weight_kg']:.2f} kg")
                st.plotly_chart(card_figure(d, rw, rh), width="stretch", config={"displayModeBar": False})
                st.caption(f"Dotted box: one pattern repeat. Swatches {d['swatch_w']} x {d['swatch_h']} mm show "
                           f"{d['repeat_shown']:.0%} of it. CP-SAT solved in {d['solve_s']} s ({d['status']}).")
            with b:
                cost = {k: v for k, v in d["cost"].items() if k not in ("total", "labour_min", "fabric_m_job")}
                cdf = pd.DataFrame({"part": [k.replace("_", " ") for k in cost], "gbp": list(cost.values())})
                fig = go.Figure(go.Bar(y=cdf["part"], x=cdf["gbp"], orientation="h", marker_color="#6366f1"))
                fig.add_vline(x=0)
                fig.update_layout(height=250, margin=dict(l=0, r=10, t=30, b=0),
                                  title=dict(text=f"Standard cost £{q.std_cost:,.2f} · learned £{q.model_cost:,.2f}",
                                             font=dict(size=14)))
                st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
                cv = q.curve
                fig = go.Figure()
                fig.add_trace(go.Scatter(x=cv["markup"] * 100, y=cv["win_prob"] * 100, name="win chance %",
                                         line=dict(color="#0ea5e9")))
                fig.add_trace(go.Scatter(x=cv["markup"] * 100, y=cv["expected_margin"] / cv["expected_margin"].max()
                                         * 100, name="expected margin (index)", line=dict(color="#a855f7")))
                fig.add_vline(x=(q.price / q.cost_basis - 1) * 100, line_dash="dot")
                fig.update_layout(height=230, margin=dict(l=0, r=0, t=30, b=0), xaxis_title="markup %",
                                  legend=dict(orientation="h", y=-0.35), title=dict(text="Price decision",
                                                                                    font=dict(size=14)))
                st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
            st.markdown("**Why this quote**")
            st.markdown("\n".join(f"- {x}" for x in q.explanation))
            st.markdown("**Most similar past jobs**")
            sim = q.similar[["quote_id", "quoted_on", "customer_id", "product", "fabric", "finish", "designs", "qty",
                             "quoted_unit", "actual_cost_unit", "margin", "remake"]].copy()
            sim["quoted_on"] = sim["quoted_on"].dt.date
            st.dataframe(sim, hide_index=True, width="stretch",
                         column_config={"margin": st.column_config.NumberColumn(format="percent"),
                                        "quoted_unit": st.column_config.NumberColumn("quoted £", format="%.2f"),
                                        "actual_cost_unit": st.column_config.NumberColumn("actual £", format="%.2f")})

# ====================================================== 2 · Design trade-off
with tabs[1]:
    st.subheader("What does a bigger swatch cost?")
    st.markdown("The optimiser is re-run at different values of swatch size. Each point is a complete, rule-compliant "
                "design: card format, grid, number of cards and binding all change together.")
    if q.blocked or not q.design:
        st.info("Fix the brief on the Quote tab first.")
    else:
        tb = dict(product=q.ctx["product"], fabric=fabric, finish=q.ctx["finish"], designs=int(designs), qty=int(qty),
                  repeat_w=int(rw), repeat_h=int(rh), min_repeat_fraction=q.ctx["min_repeat_fraction"])
        t = pd.DataFrame(tradeoff(tb))
        if len(t):
            t = t.drop_duplicates(subset=["swatch", "cards", "card", "binding"])
            fig = go.Figure(go.Scatter(x=t["area_cm2"], y=t["unit_cost"], mode="lines+markers+text",
                                       text=t["swatch"] + " mm", textposition="top left",
                                       marker=dict(size=11, color="#6366f1")))
            fig.update_layout(height=380, xaxis_title="swatch area (cm²)", yaxis_title="standard cost per item (£)",
                              margin=dict(l=0, r=0, t=10, b=0))
            st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
            st.dataframe(t.rename(columns={"size_value": "£ per cm"}), hide_index=True, width="stretch")
        st.markdown("**Constraints the optimiser enforces:** swatches and gaps fit under the header · every design "
                    "has a swatch and no card is empty · each swatch shows the minimum share of the pattern repeat "
                    "(100% for premium customers, rule R06) · the binding can carry the number of cards and the "
                    "weight · aspect ratio between 1:2 and 2:1 · fabric is charged by the strip actually cut from "
                    "the roll.")

# ======================================================== 3 · Knowledge base
with tabs[2]:
    st.subheader("Rules: tacit knowledge, written down")
    rules = pd.DataFrame([dict(id=r.id, kind=KIND_LABEL[r.kind], stage=r.stage, title=r.title, when=r.when,
                               source=r.source, added=r.added, origin=r.origin) for r in E.rules])
    st.dataframe(rules, hide_index=True, width="stretch", height=300)
    with st.expander("Try a condition against the current brief"):
        expr = st.text_input("Condition", "fabric_fray >= 3 and finish != 'overlocked'")
        try:
            st.write("→", safe_eval(expr, q.ctx))
        except RuleError as e:
            st.error(str(e))
    st.subheader("Suggested rules, mined from completed jobs")
    st.markdown("Segments of past jobs with remake rates or cost overruns well above the norm. Nothing enters the "
                "rule base until someone with the authority approves it, and every decision is logged.")
    sugg = E.suggestions()
    for s in sugg:
        status = s["decision"] or ("confirms " + ", ".join(s["covered_by"]) if s["covered_by"] else "new")
        with st.container(border=True):
            c1, c2 = st.columns([3, 1.3])
            with c1:
                st.markdown(f"{chip(s['kind'])}**{s['id']} · {s['what']}** &nbsp; "
                            f"<span class='muted'>{status}</span>", unsafe_allow_html=True)
                st.markdown(f"{s['rule']['message']} Seen {s['recent_n']} times in the last 12 months "
                            f"(last {s['last_seen']}).")
                st.code(f"when: {s['rule']['when']}", language="yaml")
            with c2:
                st.metric("remake rate", f"{s['remake_rate']:.0%}", f"{s['remake_rate'] - s['base_remake']:+.0%} vs all",
                          delta_color="inverse")
                st.metric("cost vs standard", f"{s['overrun']:+.0%}")
                if not s["decision"] and not s["covered_by"]:
                    b1, b2 = st.columns(2)
                    if b1.button("Approve", key=f"ap{s['id']}", type="primary"):
                        E.decide(s, "approved", "Finishing supervisor", "Matches shop-floor experience")
                        st.rerun()
                    if b2.button("Reject", key=f"rj{s['id']}"):
                        E.decide(s, "rejected", "Production manager", "Not enough evidence yet")
                        st.rerun()
    log = pd.read_sql("SELECT decided_on, rule_id, decision, by_role, reason FROM rule_decisions ORDER BY id DESC",
                      E.con)
    if len(log):
        st.markdown("**Decision log**")
        st.dataframe(log, hide_index=True, width="stretch")
        if st.button("Reset decisions (demo)"):
            E.reset_decisions()
            st.rerun()

# =================================================== 4 · Learning from history
with tabs[3]:
    st.subheader("Can the history price jobs better than the costing sheet?")
    c = st.columns(4)
    c[0].metric("Cost error, costing sheet", f"{M['mape_standard']:.1%}")
    c[1].metric("Cost error, learned model", f"{M['mape_model']:.1%}",
                f"{M['mape_model'] - M['mape_standard']:+.1%}", delta_color="inverse")
    c[2].metric("Bias, costing sheet", f"{M['bias_standard']:+.1%}")
    c[3].metric("Bias, learned model", f"{M['bias_model']:+.1%}")
    st.caption(f"Trained on {M['train_jobs']} jobs quoted up to {M['cutoff']}, tested on the {M['test_jobs']} jobs "
               "quoted after it (a forward test, as it would be used). Mean absolute percentage error per item.")
    a, b = st.columns(2)
    with a:
        tf = M["test_frame"]
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=tf["actual"], y=tf["standard"], mode="markers", name="costing sheet",
                                 marker=dict(color="#f97316", size=6, opacity=.6)))
        fig.add_trace(go.Scatter(x=tf["actual"], y=tf["model"], mode="markers", name="learned",
                                 marker=dict(color="#6366f1", size=6, opacity=.6)))
        mx = float(tf["actual"].max())
        fig.add_trace(go.Scatter(x=[0, mx], y=[0, mx], mode="lines", line=dict(color="#94a3b8", dash="dot"),
                                 showlegend=False))
        fig.update_xaxes(type="log", title="actual cost per item (£)")
        fig.update_yaxes(type="log", title="estimate (£)")
        fig.update_layout(height=380, margin=dict(l=0, r=0, t=10, b=0), legend=dict(orientation="h", y=1.08))
        st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
    with b:
        imp = E.models.importance.head(8)[::-1]
        fig = go.Figure(go.Bar(x=imp["importance"], y=imp["feature"], orientation="h", marker_color="#6366f1"))
        fig.update_layout(height=380, margin=dict(l=0, r=0, t=30, b=0),
                          title=dict(text="What drives the gap between sheet and reality", font=dict(size=14)))
        st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
    hard = tf[tf["hard_case"]]
    st.markdown(f"On the **{len(hard)} hardest recent jobs** (remakes, fraying fabrics) the sheet was off by "
                f"**{np.mean(abs(hard.standard - hard.actual) / hard.actual):.0%}** on average and the learned "
                f"model by **{np.mean(abs(hard.model - hard.actual) / hard.actual):.0%}**.")
    st.subheader("Exceptions: jobs that lost money")
    lj = losing_jobs(E.models.history)
    lj["quoted_on"] = lj["quoted_on"].dt.date
    st.dataframe(lj, hide_index=True, width="stretch",
                 column_config={"margin": st.column_config.NumberColumn(format="percent")})

# ======================================================== 5 · Data & API
with tabs[4]:
    a, b = st.columns(2)
    with a:
        st.subheader("Data model (SQLite)")
        counts = {t: E.con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                  for t in ("customers", "quotes", "jobs", "rule_decisions", "quote_log")}
        st.dataframe(pd.DataFrame({"table": list(counts), "rows": list(counts.values())}), hide_index=True)
        st.code(SCHEMA.strip(), language="sql")
    with b:
        st.subheader("REST API (FastAPI)")
        st.markdown("A CRM, web form or ERP can ask for a quote in real time:")
        st.code("uvicorn swatchlogic.api:app --port 8000\n\nPOST /quote\n" + json.dumps(
            dict(customer_id=cust, product=product, fabric=fabric, designs=int(designs), qty=int(qty),
                 lead_days=int(lead), repeat_w=int(rw), repeat_h=int(rh)), indent=2), language="bash")
        st.markdown("Response (live, for the brief on the Quote tab):")
        st.json(q.summary(), expanded=1)
