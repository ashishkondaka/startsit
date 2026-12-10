"""v3 vs v2 vs best-recent-average on the same 573 held-out players (2026 wk 10-13). Reads only; prints a report."""
import json, math, re
import numpy as np, pandas as pd
from sklearn.metrics import roc_auc_score
from export import CUT
O = "eval_wk10-13_2026-12-09"
key = ["player", "season", "week"]
v3 = pd.read_csv(f"{O}/predictions_v3.csv"); v2 = pd.read_csv(f"{O}/predictions_v2.csv")
d = v3.rename(columns={"p_start": "p_v3"}).merge(v2[key + ["p_start", "gold", "baseline"]].rename(columns={"p_start": "p_v2", "gold": "gold2", "baseline": "base2"}), on=key, validate="1:1")
assert len(d) == 573 and (d.gold == d.gold2).all() and (d.baseline == d.base2).all()
# baseline form score, parsed from the card exactly as make_full_eval.py does
form = {}
for l in open("startsit_eval_full_api.jsonl"):
    r = json.loads(l); s = r["state"]
    l4 = re.search(r"Recent form: ([\d.]+) PPR/g last 4", s); prev = re.search(r"; \d{4}: ([\d.]+) PPR/g\.", s)
    form[(r["player"], r["season"], r["week"])] = float(l4[1]) if l4 else (float(prev[1]) if prev else np.nan)
d["form"] = [form[k] for k in zip(d.player, d.season, d.week)]
g = pd.read_csv("eval_full_predictions_gbm.csv")
d = d.merge(g[key + ["p_start"]].rename(columns={"p_start": "p_gbm"}), on=key, how="left")
y = d.gold.eq("START").values

def calls(p):
    r = d.assign(p=p).groupby(["season", "week", "position"]).p.rank(ascending=False, method="first")
    return (r <= d.position.map(CUT)).values
pred = {"baseline": d.baseline.eq("START").values, "v2": calls(d.p_v2), "v3": calls(d.p_v3), "gbm": calls(d.p_gbm), "blend v3+gbm": calls((d.p_v3 + d.p_gbm) / 2), "blend v2+gbm": calls((d.p_v2 + d.p_gbm) / 2)}
score = {"baseline": d.form.fillna(-1).values, "v2": d.p_v2.values, "v3": d.p_v3.values, "gbm": d.p_gbm.values, "blend v3+gbm": ((d.p_v3 + d.p_gbm) / 2).values, "blend v2+gbm": ((d.p_v2 + d.p_gbm) / 2).values}
print(f"{len(d)} players, weeks {d.week.min()}-{d.week.max()}, {y.sum()} real STARTs; gbm rows matched: {d.p_gbm.notna().sum()}; form missing: {d.form.isna().sum()}\n")
rng = np.random.default_rng(7); B = 10000; n = len(d)
idx = rng.integers(0, n, (B, n))
def boot(f):
    out = np.array([f(i) for i in idx]); return np.percentile(out, [2.5, 97.5]), out
print(f"{'':<14}{'ranked acc':>11}{'95% CI':>16}{'AUC':>8}{'95% CI':>16}{'acc@P>=.5':>11}")
for k in pred:
    ok = pred[k] == y
    ca, _ = boot(lambda i: ok[i].mean()); cu, _ = boot(lambda i: roc_auc_score(y[i], score[k][i]))
    a5 = f"{((score[k] >= .5) == y).mean():.1%}" if k != "baseline" else "-"
    print(f"{k:<14}{ok.mean():>11.1%}{f'{ca[0]:.1%}-{ca[1]:.1%}':>16}{roc_auc_score(y, score[k]):>8.3f}{f'{cu[0]:.3f}-{cu[1]:.3f}':>16}{a5:>11}")

def mcnemar(a, b):
    b01 = int((a & ~b).sum()); b10 = int((b & ~a).sum()); m = b01 + b10
    from math import comb
    p = min(1.0, 2 * sum(comb(m, i) for i in range(0, min(b01, b10) + 1)) / 2 ** m) if m else 1.0
    return b01, b10, p
print("\nPaired comparisons (ranked calls: McNemar exact; AUC and accuracy difference: paired bootstrap, 10,000 resamples of players)")
for a, b in (("v3", "v2"), ("v3", "baseline"), ("v2", "baseline"), ("v3", "gbm"), ("blend v3+gbm", "v3"), ("blend v3+gbm", "blend v2+gbm")):
    oa, ob = pred[a] == y, pred[b] == y
    w, l, p = mcnemar(oa, ob)
    ci, dist = boot(lambda i: roc_auc_score(y[i], score[a][i]) - roc_auc_score(y[i], score[b][i]))
    cia, da = boot(lambda i: oa[i].mean() - ob[i].mean())
    print(f"  {a} vs {b}: acc diff {oa.mean() - ob.mean():+.1%} (95% CI {cia[0]:+.1%} to {cia[1]:+.1%}); only-{a}-right {w}, only-{b}-right {l}, McNemar p={p:.3f}"
          f" | AUC diff {roc_auc_score(y, score[a]) - roc_auc_score(y, score[b]):+.3f} (95% CI {ci[0]:+.3f} to {ci[1]:+.3f}; P(diff<=0)={np.mean(dist <= 0):.4f})")
# threshold 0.5 McNemar v3 vs v2
w, l, p = mcnemar((d.p_v3.values >= .5) == y, (d.p_v2.values >= .5) == y)
print(f"\n  at P>=0.5: v3 {((d.p_v3.values >= .5) == y).mean():.1%} vs v2 {((d.p_v2.values >= .5) == y).mean():.1%}; only-v3-right {w}, only-v2-right {l}, McNemar p={p:.3f}")
print("\nBy week (ranked accuracy / AUC):")
for wk, s in d.groupby("week"):
    m = (d.week == wk).values
    print(f"  wk {wk}: n={m.sum():3d}  v3 {(pred['v3'][m] == y[m]).mean():.1%} / {roc_auc_score(y[m], score['v3'][m]):.3f}   v2 {(pred['v2'][m] == y[m]).mean():.1%} / {roc_auc_score(y[m], score['v2'][m]):.3f}   baseline {(pred['baseline'][m] == y[m]).mean():.1%} / {roc_auc_score(y[m], score['baseline'][m]):.3f}")
d.to_csv(f"{O}/combined_predictions.csv", index=False)
