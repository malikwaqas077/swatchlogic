"""Pattern recognition from historic quotes and jobs.

* Cost model: gradient-boosted trees learn the correction the standard costing
  sheet needs (actual / standard) from completed jobs. Trained on older jobs,
  tested on the most recent 12 months, as it would be used in practice.
* Similar jobs: nearest neighbours on the specification, so an estimator can see
  what comparable work cost and what we charged.
* Win model: logistic regression of quote outcome on price relative to expected
  cost, customer tier, product and lead time. Used to suggest a price.
* Exceptions: flags a new quote whose price, cost or specification is out of line
  with history, and lists past jobs that lost money.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor, IsolationForest
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LogisticRegression
from sklearn.neighbors import NearestNeighbors

from .catalogue import FABRICS

CAT = ["product", "fabric", "finish", "binding", "tier"]
NUM = ["designs", "log_qty", "cards", "swatch_w", "swatch_h", "lead_days", "fray", "gsm", "pile", "log_std"]
FRIENDLY = {"product": "product", "fabric": "fabric", "finish": "edge finish", "binding": "binding",
            "tier": "customer tier", "designs": "number of designs", "log_qty": "run length", "cards": "cards per item",
            "swatch_w": "swatch width", "swatch_h": "swatch height", "lead_days": "lead time", "fray": "fabric fray",
            "gsm": "fabric weight", "pile": "pile fabric", "log_std": "standard cost"}


def load_history(con) -> pd.DataFrame:
    df = pd.read_sql("""SELECT q.*, c.tier, c.sector, j.actual_cost_unit, j.labour_min_unit, j.remake, j.completed_on
                        FROM quotes q JOIN customers c USING (customer_id)
                        LEFT JOIN jobs j USING (quote_id)""", con)
    df["quoted_on"] = pd.to_datetime(df["quoted_on"])
    return add_features(df)


def add_features(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["fray"] = df["fabric"].map(lambda f: FABRICS[f]["fray"])
    df["gsm"] = df["fabric"].map(lambda f: FABRICS[f]["gsm"])
    df["pile"] = df["fabric"].map(lambda f: int(FABRICS[f]["pile"]))
    df["log_qty"] = np.log(df["qty"])
    df["log_std"] = np.log(df["std_cost_unit"])
    for c in CAT:
        df[c] = df[c].astype("category")
    return df


def _X(df: pd.DataFrame, cats: dict) -> pd.DataFrame:
    X = df[CAT + NUM].copy()
    for c in CAT:
        X[c] = pd.Categorical(X[c].astype(str), categories=cats[c])
    return X


@dataclass
class Models:
    cost: HistGradientBoostingRegressor
    cats: dict
    metrics: dict
    importance: pd.DataFrame
    win: LogisticRegression
    win_cols: list
    knn: NearestNeighbors
    knn_frame: pd.DataFrame
    knn_scale: pd.Series
    iso: IsolationForest
    history: pd.DataFrame

    # ---------------------------------------------------------------- cost
    def predict_cost(self, rows: pd.DataFrame) -> np.ndarray:
        ratio = np.exp(self.cost.predict(_X(rows, self.cats)))
        return rows["std_cost_unit"].to_numpy() * ratio

    # ---------------------------------------------------------- similar jobs
    def _knn_matrix(self, rows: pd.DataFrame) -> np.ndarray:
        return _knn_encode(rows, self.knn_frame.columns, self.knn_scale)

    def similar(self, row: pd.DataFrame, k: int = 5) -> pd.DataFrame:
        dist, idx = self.knn.kneighbors(self._knn_matrix(row), n_neighbors=k)
        hist = self.history[self.history.won == 1].iloc[idx[0]].copy()
        hist["distance"] = dist[0].round(2)
        hist["margin"] = (1 - hist["actual_cost_unit"] / hist["quoted_unit"]).round(3)
        return hist

    # ------------------------------------------------------------ win/price
    def _win_X(self, rows: pd.DataFrame, price: np.ndarray, cost: np.ndarray) -> pd.DataFrame:
        X = pd.DataFrame({"log_price_ratio": np.log(price / cost), "rush": (rows["lead_days"].to_numpy() < 10) * 1})
        for t in ("contract", "premium"):
            X[f"tier_{t}"] = (rows["tier"].astype(str).to_numpy() == t) * 1
        for p in ("hanging_card", "swatch_book", "pattern_book"):
            X[f"prod_{p}"] = (rows["product"].astype(str).to_numpy() == p) * 1
        return X[self.win_cols] if self.win_cols else X

    def win_prob(self, row: pd.DataFrame, prices: np.ndarray, cost: float) -> np.ndarray:
        rows = pd.concat([row] * len(prices), ignore_index=True)
        return self.win.predict_proba(self._win_X(rows, np.asarray(prices), np.full(len(prices), cost)))[:, 1]

    def price_curve(self, row: pd.DataFrame, cost: float, floor_margin: float = 0.0) -> pd.DataFrame:
        markups = np.round(np.arange(0.05, 0.905, 0.01), 2)
        prices = cost * (1 + markups)
        p = self.win_prob(row, prices, cost)
        qty = int(row["qty"].iloc[0])
        curve = pd.DataFrame({"markup": markups, "price": prices.round(2), "win_prob": p.round(3),
                              "expected_margin": (p * (prices - cost) * qty).round(0)})
        curve["allowed"] = (1 - cost / curve["price"]) >= floor_margin - 1e-9
        return curve

    # ------------------------------------------------------------ anomaly
    def novelty(self, row: pd.DataFrame) -> float:
        """0 = typical specification, 1 = unlike anything quoted before."""
        s = -self.iso.score_samples(self._knn_matrix(row))[0]
        ref = -self.iso.score_samples(self._knn_matrix(self.history))
        return float((ref < s).mean())


def _knn_encode(rows: pd.DataFrame, columns, scale: pd.Series | None):
    num = rows[["designs", "log_qty", "cards", "swatch_w", "swatch_h", "gsm", "fray"]].astype(float)
    if scale is not None:
        num = num / scale[num.columns]
    cats = pd.get_dummies(rows[["product", "fabric", "finish", "binding"]].astype(str)) * 1.5
    m = pd.concat([num.reset_index(drop=True), cats.reset_index(drop=True)], axis=1)
    if columns is not None:
        m = m.reindex(columns=columns, fill_value=0)
    return m.astype(float).to_numpy() if columns is not None else m.astype(float)


def train(con, test_months: int = 12, seed: int = 0) -> Models:
    hist = load_history(con)
    cats = {c: sorted(hist[c].astype(str).unique()) for c in CAT}
    done = hist[hist.won == 1].copy()
    done["y"] = np.log(done["actual_cost_unit"] / done["std_cost_unit"])
    cutoff = done["quoted_on"].max() - pd.DateOffset(months=test_months)
    tr, te = done[done.quoted_on <= cutoff], done[done.quoted_on > cutoff]

    def fit(frame):
        m = HistGradientBoostingRegressor(max_iter=300, learning_rate=0.05, max_leaf_nodes=15, min_samples_leaf=15,
                                          l2_regularization=1.0, categorical_features="from_dtype", random_state=seed)
        return m.fit(_X(frame, cats), frame["y"])

    held = fit(tr)
    pred_te = te["std_cost_unit"].to_numpy() * np.exp(held.predict(_X(te, cats)))
    actual = te["actual_cost_unit"].to_numpy()
    std = te["std_cost_unit"].to_numpy()

    def mape(p):
        return float(np.mean(np.abs(p - actual) / actual))

    flagged = (te["remake"] == 1) | ((te["fray"] >= 3) & te["finish"].astype(str).isin(["fused", "pinked"]))
    metrics = {
        "train_jobs": int(len(tr)), "test_jobs": int(len(te)), "cutoff": cutoff.date().isoformat(),
        "mape_standard": mape(std), "mape_model": mape(pred_te),
        "bias_standard": float(np.mean(std / actual - 1)), "bias_model": float(np.mean(pred_te / actual - 1)),
        "worst_decile_standard": float(np.quantile(np.abs(std - actual) / actual, 0.9)),
        "worst_decile_model": float(np.quantile(np.abs(pred_te - actual) / actual, 0.9)),
        "by_product": te.assign(err_std=np.abs(std - actual) / actual, err_model=np.abs(pred_te - actual) / actual)
                        .groupby("product", observed=True)[["err_std", "err_model"]].mean().round(4).reset_index()
                        .to_dict("records"),
        "test_frame": pd.DataFrame({"quote_id": te["quote_id"].to_numpy(), "actual": actual, "standard": std,
                                    "model": pred_te, "product": te["product"].astype(str).to_numpy(),
                                    "hard_case": flagged.to_numpy()}),
    }
    pi = permutation_importance(held, _X(te, cats), te["y"], n_repeats=8, random_state=seed)
    importance = (pd.DataFrame({"feature": [FRIENDLY[c] for c in CAT + NUM], "importance": pi.importances_mean})
                  .sort_values("importance", ascending=False).reset_index(drop=True))
    cost_model = fit(done)          # deploy on everything we have

    # win model on all quotes, priced against the model's expected cost
    hist["exp_cost"] = hist["std_cost_unit"].to_numpy() * np.exp(cost_model.predict(_X(hist, cats)))
    proto = Models(cost_model, cats, metrics, importance, None, [], None, None, None, None, hist)
    Xw = proto._win_X(hist, hist["quoted_unit"].to_numpy(), hist["exp_cost"].to_numpy())
    win = LogisticRegression(C=10.0, max_iter=2000).fit(Xw, hist["won"])
    metrics["win_rate"] = float(hist["won"].mean())

    knn_frame = _knn_encode(done, None, None)
    scale = done[["designs", "log_qty", "cards", "swatch_w", "swatch_h", "gsm", "fray"]].astype(float).std()
    knn_frame = _knn_encode(done, None, scale)
    knn = NearestNeighbors().fit(knn_frame.to_numpy())
    iso = IsolationForest(n_estimators=200, random_state=seed).fit(knn_frame.to_numpy())
    return Models(cost_model, cats, metrics, importance, win, list(Xw.columns), knn, knn_frame, scale, iso, hist)


def losing_jobs(hist: pd.DataFrame, n: int = 15) -> pd.DataFrame:
    done = hist[hist.won == 1].copy()
    done["margin"] = 1 - done["actual_cost_unit"] / done["quoted_unit"]
    cols = ["quote_id", "quoted_on", "customer_id", "product", "fabric", "finish", "binding", "cards", "qty",
            "quoted_unit", "actual_cost_unit", "margin", "remake"]
    return done.sort_values("margin")[cols].head(n)
