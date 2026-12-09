"""Gradient boosting vs the Unsloth model vs their average, on the same held-out players.

    python compare.py [--llm eval_full_predictions_default_.csv]

Needs eval_full_predictions_gbm.csv (from gbm.py, written by `bash startsit.sh rebuild`) and the Unsloth
model's full eval (`bash startsit.sh eval full`). Every method makes the same number of START calls
(top 12 QB/TE, top 24 RB/WR each week), so accuracy differences are a fair head-to-head.
"""
import argparse, math, os, sys

import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

from export import CUT

ap = argparse.ArgumentParser()
ap.add_argument("--gbm", default="eval_full_predictions_gbm.csv")
ap.add_argument("--llm", default="eval_full_predictions_default_.csv")
args = ap.parse_args()
for f, how in ((args.gbm, "bash startsit.sh rebuild"), (args.llm, "bash startsit.sh eval full")):
    if not os.path.exists(f):
        sys.exit(f"Missing {f}. Run:  {how}")

key = ["player", "season", "week"]
g = pd.read_csv(args.gbm)
l = pd.read_csv(args.llm)[key + ["p_start"]].rename(columns={"p_start": "p_llm"})
d = g.rename(columns={"p_start": "p_gbm"}).merge(l, on=key, how="inner")
if len(d) < len(g):
    print(f"Note: only {len(d)} of {len(g)} held-out players are in both files; comparing those.")
d["p_blend"] = (d.p_gbm + d.p_llm) / 2
gold = d.gold.eq("START")


def calls(p):
    r = d.assign(p=p).groupby(["season", "week", "position"]).p.rank(ascending=False, method="first")
    return (r <= d.position.map(CUT)).values


results = {"Best recent average": d.baseline.eq("START").values}
for name, col in (("Gradient boosting", "p_gbm"), ("Unsloth model", "p_llm"), ("Blend (average)", "p_blend")):
    results[name] = calls(d[col])
auc = {"Gradient boosting": "p_gbm", "Unsloth model": "p_llm", "Blend (average)": "p_blend"}

print(f"\n{len(d)} held-out players, {d.season.iloc[0]} weeks {d.week.min()}-{d.week.max()}, {gold.sum()} real STARTs\n")
print(f"  {'':<22}{'accuracy':>9}{'AUC':>8}   {'vs gradient boosting (where they disagree)'}")
for name, pred in results.items():
    acc = (pred == gold.values).mean()
    a = f"{roc_auc_score(gold, d[auc[name]]):.3f}" if name in auc else "  -  "
    vs = ""
    if name != "Gradient boosting":
        ref = results["Gradient boosting"] == gold.values; me = pred == gold.values
        b, c = (me & ~ref).sum(), (ref & ~me).sum()
        z = (b - c) / math.sqrt(b + c) if b + c else 0.0
        vs = f"right {b} vs {c} (p = {math.erfc(abs(z) / math.sqrt(2)):.2f})"
    print(f"  {name:<22}{acc:9.1%}{a:>8}   {vs}")

print("\nBy position (accuracy):")
print(f"  {'':<4}" + "".join(f"{n:>22}" for n in results))
for pos in CUT:
    m = (d.position == pos).values
    print(f"  {pos:<4}" + "".join(f"{(p[m] == gold.values[m]).mean():22.1%}" for p in results.values()))

best = max(auc, key=lambda n: roc_auc_score(gold, d[auc[n]]))
ranker = {"Gradient boosting": "gbm", "Unsloth model": "llm", "Blend (average)": "blend"}[best]
print(f"\nHighest AUC: {best}. To rank your weekly picks with it, set RANKER=\"{ranker}\" in config.env.")
print("With a few hundred test players, gaps under ~3 points of accuracy (p above 0.05) can be luck.")
