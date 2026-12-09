"""What do the outside sources add? Run after build.py. Uses the held-out weeks; takes under a minute.

Ranked accuracy: each method starts its top 12 QB/TE and top 24 RB/WR per week; share of calls that were right.
"""
import pandas as pd
from sklearn.metrics import roc_auc_score

import gbm, sources

d = pd.read_parquet("built.parquet")
tr, ev = d.split == "train", d.split == "eval"
e = d[ev].copy(); gold = e.label
y = (d.label == "START").astype(int)
print("Share of player-weeks each source covers, by season:"); print(sources.coverage(d).to_string())
print(f"\nHeld-out test: {len(e)} players, {int(e.season.iloc[0])} weeks {e.week.min()}-{e.week.max()}\n")


def show(name, score, auc=True):
    calls = gbm.ranked_calls(e, score)
    a = f"AUC {roc_auc_score(gold == 'START', score):.3f}" if auc else ""
    print(f"  {name:<46} accuracy {(calls == gold).mean():6.1%}   {a}")


show("Best recent average", e.l4_ppg.fillna(e.prev_szn_ppg).fillna(0).values)
for name, col, score in (("Sleeper projection alone", "slp_proj", e.slp_proj.fillna(0).values),
                         ("ESPN projection alone", "espn_proj", e.espn_proj.fillna(0).values),
                         ("FantasyPros consensus alone", "ecr", (-e.ecr.fillna(999)).values)):
    if e[col].notna().mean() < 0.2:
        print(f"  {name:<46} no data for these weeks")
    else:
        show(name, score)
for label, market in (("Gradient boosting, nflverse only (as v2)", False), ("Gradient boosting + outside sources (as v3)", True)):
    X = gbm.features(d, market=market)
    show(label, gbm.predict(gbm.fit(X[tr], y[tr]), X[ev]))
