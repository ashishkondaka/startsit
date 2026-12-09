"""Gradient-boosting start/sit model: trains on built.parquet in seconds, no Unsloth needed.

    python gbm.py            train, report on the held-out weeks, then refit on every finished week and save
                             gbm_model.pkl (used by live.py) and eval_full_predictions_gbm.csv (used by compare.py)

It reads the same numbers that go on the player cards (form, usage, opportunity, matchup, Vegas, injury),
so live.py can score this week's cards with exactly the inputs the model was trained on.
"""
import math, pickle, sys

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import roc_auc_score

from export import CUT
import features2 as f2

MODEL_FILE = "gbm_model.pkl"
SEEDS = range(5)  # average 5 differently seeded models: steadier rankings
POS = {"QB": 0, "RB": 1, "WR": 2, "TE": 3}
INJ = {"Questionable": 1, "Doubtful": 2}
# features2 groups left out of the model. backtest.py (2026-12-07, 8,799 players over 2023-2026) found no group that
# improves ranked accuracy or AUC (all + groups: AUC +0.0035, CI includes 0), so all are off and the model keeps the
# original inputs. To try them again: set this to () or a subset, rerun backtest.py, then gbm.py.
DROP_GROUPS = tuple(f2.GROUPS)
BASE = ["l4_ppg", "last_ppr", "szn_ppg", "games_prior", "prev_szn_ppg", "weeks_since_game",
        "team_spread", "implied", "total_line", "allowed_std", "dvp_rank"]


# Outside opinions (sources.py). Off by default: live.py's cards don't carry them yet, and a model trained with them
# would be scoring blanks. v3_report.py turns them on to measure what they add.
MARKET = ["slp_proj", "slp_rank", "espn_proj", "espn_rank", "ecr", "ecr_best", "ecr_worst"]


def features(df, drop=None, market=False):
    """Model inputs from a card's underlying columns (works on built.parquet rows and on live.py's cards).
    drop: features2 groups to leave out (default DROP_GROUPS); dropping all of them gives the original inputs."""
    drop = DROP_GROUPS if drop is None else drop
    skip = {c for g in drop for c in f2.GROUPS[g]}
    X = pd.DataFrame(index=df.index)
    X["pos"] = df.position.map(POS)
    X["home"] = df.is_home.astype(float)
    X["injury"] = df.report_status.map(INJ).fillna(0) if "report_status" in df else 0.0
    X["teammate_out"] = df.team_news.notna().astype(float) if "team_news" in df else 0.0
    for c in BASE + sorted(c for c in df.columns if c.startswith("l3_")) + f2.ALL_NEW:
        if c not in skip and c not in X:
            X[c] = pd.to_numeric(df[c], errors="coerce") if c in df else np.nan
    if market:
        for c in MARKET:
            X[c] = pd.to_numeric(df[c], errors="coerce") if c in df else np.nan
    return X


def fit(X, y):
    return [HistGradientBoostingClassifier(max_iter=300, learning_rate=0.05, random_state=s).fit(X, y) for s in SEEDS]


def predict(models, X):
    cols = models[0].feature_names_in_
    X = X.reindex(columns=cols)
    return np.mean([m.predict_proba(X)[:, 1] for m in models], axis=0)


def score(df):
    """P(START) for rows of a card table, using the saved model."""
    with open(MODEL_FILE, "rb") as fh:
        models = pickle.load(fh)
    return predict(models, features(df))


def ranked_calls(df, p):
    """START the top 12 QB/TE and top 24 RB/WR by p within each week (what a 12-team league starts)."""
    r = pd.Series(p, index=df.index).groupby([df.season, df.week, df.position]).rank(ascending=False, method="first")
    return np.where(r <= df.position.map(CUT), "START", "SIT")


if __name__ == "__main__":
    d = pd.read_parquet("built.parquet")
    X, y = features(d), (d.label == "START").astype(int)
    tr, ev = d.split == "train", d.split == "eval"

    models = fit(X[tr], y[tr])
    e = d[ev].copy()
    e["p"] = predict(models, X[ev])
    form = e.l4_ppg.fillna(e.prev_szn_ppg).fillna(0)
    e["model"], e["baseline"] = ranked_calls(e, e.p.values), ranked_calls(e, form.values)
    gold = e.label

    def line(name, pred):
        acc = (pred == gold).mean(); called = (pred == "START").sum(); tp = ((pred == "START") & (gold == "START")).sum()
        print(f"  {name:<28} acc {acc:6.1%} | START calls {called:4d} | right {tp / called:6.1%} | caught {tp / (gold == 'START').sum():6.1%}")

    print(f"\nHeld-out test: {len(e)} players, {e.season.iloc[0]} weeks {e.week.min()}-{e.week.max()} (trained on the {tr.sum()} earlier cards)")
    line("Best recent average (top-N)", e.baseline)
    line("Gradient boosting (top-N)", e.model)
    b = ((e.model == gold) & (e.baseline != gold)).sum(); c = ((e.baseline == gold) & (e.model != gold)).sum()
    z = (b - c) / math.sqrt(b + c) if b + c else 0
    print(f"  where they disagree: model right {b}, recent average right {c} (p = {math.erfc(abs(z) / math.sqrt(2)):.3f})")
    print(f"  AUC {roc_auc_score(gold == 'START', e.p):.3f} (recent average {roc_auc_score(gold == 'START', form):.3f})")
    for pos in POS:
        m = e.position == pos
        print(f"    {pos}: AUC {roc_auc_score(gold[m] == 'START', e.p[m]):.3f}, acc {(e.model[m] == gold[m]).mean():6.1%} vs recent average {(e.baseline[m] == gold[m]).mean():6.1%}")

    # same columns as eval_api.py's output, so compare.py can line them up with the LLM's predictions
    out = pd.DataFrame({"player": e.full_name, "position": e.position, "season": e.season, "week": e.week,
                        "gold": gold, "baseline": e.baseline, "p_start": e.p.round(4), "tier": "",
                        "actual_ppr": e.ppr.round(1), "actual_finish": np.where(e.played, e.position + e.pos_rank.fillna(0).astype(int).astype(str), "DNP")})
    out.to_csv("eval_full_predictions_gbm.csv", index=False)

    # the model used for live picks learns from every finished week, held-out weeks included
    final = fit(X, y)
    with open(MODEL_FILE, "wb") as fh:
        pickle.dump(final, fh)
    print(f"\nSaved {MODEL_FILE} (trained on all {len(d)} cards through {d.season.max()} week {d[d.season == d.season.max()].week.max()})",
          file=sys.stderr)
