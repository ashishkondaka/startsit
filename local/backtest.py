"""Which features2 groups actually help gradient boosting? Season-by-season backtest on built.parquet.

Folds: train on every season before Y, test on all of season Y (2023, 2024, 2025), plus the usual held-out
2026 weeks 9+ (trained on everything before). Each fold compares:
  old        the original inputs (every features2 group left out)
  new        every features2 group
  +group     original inputs plus one group      -group     everything except one group
Scores: ranked accuracy (START the top 12 QB/TE, top 24 RB/WR each week, as a 12-team league would) and AUC.
new vs old is tested with McNemar (ranked calls) and a week-level bootstrap of the AUC difference.

    python backtest.py
"""
import math

import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

import features2 as f2
import gbm

d = pd.read_parquet("built.parquet")
y = (d.label == "START").astype(int)
G = list(f2.GROUPS)
CONFIGS = {"old": G, "new": []}
CONFIGS.update({f"+{g}": [h for h in G if h != g] for g in G})
CONFIGS.update({f"-{g}": [g] for g in G})

folds = [(f"{s}", d.season < s, d.season == s) for s in (2023, 2024, 2025)]
folds.append(("2026 wk9+", d.split == "train", d.split == "eval"))

preds = {}
for name, drop in CONFIGS.items():
    X = gbm.features(d, drop=drop)
    p = pd.Series(np.nan, index=d.index)
    for fname, tr, te in folds:
        p[te] = gbm.predict(gbm.fit(X[tr], y[tr]), X[te])
    preds[name] = p
    print(f"  fitted {name}", flush=True)

test = pd.concat([te for _, _, te in folds], axis=1).any(axis=1)
e = d[test]
gold = e.label.values
form = e.l4_ppg.fillna(e.prev_szn_ppg).fillna(0).values
fold_of = pd.Series("", index=d.index)
for fname, _, te in folds:
    fold_of[te] = fname
fold_of = fold_of[test]


def ranked(p):
    return gbm.ranked_calls(e, p)


calls = {k: ranked(v[test].values) for k, v in preds.items()}
base = ranked(form)

rows = []
for name in ["baseline"] + list(CONFIGS):
    c = base if name == "baseline" else calls[name]
    p = form if name == "baseline" else preds[name][test].values
    r = {"config": name}
    for fname, _, _ in folds:
        m = (fold_of == fname).values
        r[f"acc {fname}"] = (c[m] == gold[m]).mean()
    r["acc all"] = (c == gold).mean()
    r["AUC all"] = roc_auc_score(gold == "START", p)
    rows.append(r)
res = pd.DataFrame(rows).set_index("config")
pd.set_option("display.width", 200)
print(f"\n{len(e)} test players across {len(folds)} folds\n")
print((res * 100).round(1).to_string())


def compare(a, b):
    ca, cb = calls[a] == gold, calls[b] == gold
    x, z = int((ca & ~cb).sum()), int((~ca & cb).sum())
    pv = math.erfc(abs(x - z) / math.sqrt(x + z) / math.sqrt(2)) if x + z else 1.0
    weeks = (e.season.astype(str) + "-" + e.week.astype(str)).values
    uw = np.unique(weeks)
    idx = {w: np.where(weeks == w)[0] for w in uw}
    pa, pb, yy = preds[a][test].values, preds[b][test].values, (gold == "START")
    rng = np.random.default_rng(0)
    diffs = []
    for _ in range(1000):
        i = np.concatenate([idx[w] for w in rng.choice(uw, len(uw))])
        diffs.append(roc_auc_score(yy[i], pa[i]) - roc_auc_score(yy[i], pb[i]))
    lo, hi = np.percentile(diffs, [2.5, 97.5])
    print(f"  {a:>11} vs {b:<11} ranked: {a} right {x}, {b} right {z} (McNemar p={pv:.3f}) | "
          f"AUC diff {np.mean(diffs):+.4f} [95% CI {lo:+.4f}, {hi:+.4f}]")


print("\nPaired tests over all test players:")
compare("new", "old")
for g in G:
    compare(f"+{g}", "old")
