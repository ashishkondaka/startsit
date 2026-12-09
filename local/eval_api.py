"""Measure the start/sit model on held-out 2026 players through the local Decision API.

Usage:
    export UNSLOTH_API_KEY=sk-unsloth-...      # skip if keyless localhost access is on
    python3 eval_api.py --model "clef-ft:unsloth_Qwen3.5-9B__project-startsittest-qwen35-9b_1796581261"

Compares the model with two simple strategies on the same players:
  always SIT            - never start anyone
  best recent average   - start the top 12 QB/TE and top 24 RB/WR by recent PPR average that week
"""
import argparse, csv, json, os, sys, time

from decision_api import decide, DEFAULT_URL

ap = argparse.ArgumentParser()
ap.add_argument("--file", default="startsit_eval_small_api.jsonl")
ap.add_argument("--model", default="default", help="model id shown in Unsloth's Decision API screen")
ap.add_argument("--url", default=DEFAULT_URL)
ap.add_argument("--out", default="eval_predictions.csv")
args = ap.parse_args()

rows = [json.loads(l) for l in open(args.file)]
done = {}
if os.path.exists(args.out):  # resume an interrupted run
    for r in csv.DictReader(open(args.out)):
        done[(r["player"], r["season"], r["week"])] = r

fields = ["player", "position", "season", "week", "gold", "baseline", "p_start", "tier", "actual_ppr", "actual_finish"]
new_file = not os.path.exists(args.out)
fh = open(args.out, "a", newline="")
w = csv.DictWriter(fh, fieldnames=fields)
if new_file:
    w.writeheader()

t0 = time.time()
for i, r in enumerate(rows, 1):
    key = (r["player"], str(r["season"]), str(r["week"]))
    if key in done:
        continue
    p, tier, _ = decide(r["state"], model=args.model, url=args.url)
    rec = {k: r[k] for k in ["player", "position", "season", "week", "gold", "baseline", "actual_ppr", "actual_finish"]}
    rec.update(p_start=round(p, 4), tier=None if tier is None else round(tier, 3))
    w.writerow(rec); fh.flush()
    done[key] = {k: str(v) for k, v in rec.items()}
    if i % 25 == 0:
        print(f"  {i}/{len(rows)}  ({(time.time() - t0) / max(1, i):.1f}s per player)", file=sys.stderr)
fh.close()

res = list(done.values())
gold = [r["gold"] for r in res]
p = [float(r["p_start"]) for r in res]
n = len(res)


def report(name, pred):
    acc = sum(a == b for a, b in zip(pred, gold)) / n
    tp = sum(a == "START" and b == "START" for a, b in zip(pred, gold))
    called = sum(a == "START" for a in pred)
    real = sum(b == "START" for b in gold)
    prec = tp / called if called else float("nan")
    rec = tp / real if real else float("nan")
    print(f"{name:<34} acc {acc:6.1%} | START calls {called:4d} | right {prec:6.1%} | caught {rec:6.1%} of real STARTs")


print(f"\n{n} held-out players, {sum(g == 'START' for g in gold)} real STARTs\n")
report("Always SIT", ["SIT"] * n)
report("Best recent average (top-N)", [r["baseline"] for r in res])
for th in (0.4, 0.5, 0.6, 0.7):
    report(f"Model, START if P >= {th:.0%}", ["START" if x >= th else "SIT" for x in p])

# ranking, as live.py now uses it: within each week and position, START the model's top 12 QB/TE, top 24 RB/WR
# (only meaningful when the file holds every candidate that week, e.g. startsit_eval_full_api.jsonl)
from collections import defaultdict
CUT = {"QB": 12, "RB": 24, "WR": 24, "TE": 12}
grp = defaultdict(list)
for i, r in enumerate(res):
    grp[(r["season"], r["week"], r["position"])].append(i)
full_weeks = "full" in os.path.basename(args.file)  # every candidate each week, so per-week ranking is fair
rank_pred = ["SIT"] * n
for (_, _, pos), idx in grp.items():
    for k, i in enumerate(sorted(idx, key=lambda i: -p[i]), 1):
        rank_pred[i] = "START" if k <= CUT[pos] else "SIT"
if full_weeks:
    print()
    report("Model, ranked (top-N per week/pos)", rank_pred)

# how well P(START) orders players: chance a real START gets a higher P than a real SIT (0.5 = coin flip)
def auc(ix):
    a = [p[i] for i in ix if gold[i] == "START"]; b = [p[i] for i in ix if gold[i] == "SIT"]
    if not a or not b:
        return float("nan")
    b.sort()
    import bisect
    return sum(bisect.bisect_left(b, x) + 0.5 * (bisect.bisect_right(b, x) - bisect.bisect_left(b, x)) for x in a) / len(a) / len(b)

print(f"\nRanking quality (AUC): {auc(range(n)):.3f} overall")
for pos in ("QB", "RB", "WR", "TE"):
    ix = [i for i in range(n) if res[i]["position"] == pos]
    base_acc = sum(res[i]["baseline"] == gold[i] for i in ix) / len(ix)
    mod_acc = sum((rank_pred if full_weeks else ["START" if x >= .4 else "SIT" for x in p])[i] == gold[i] for i in ix) / len(ix)
    print(f"  {pos}: {len(ix):4d} players, AUC {auc(ix):.3f} | accuracy model {mod_acc:6.1%} vs best recent average {base_acc:6.1%}")

# calibration: when the model says 70%, does it happen ~70% of the time?
brier = sum((x - (g == "START")) ** 2 for x, g in zip(p, gold)) / n
print(f"\nBrier score {brier:.3f}  (lower is better; always guessing the base rate scores "
      f"{(lambda b: b * (1 - b))(sum(g == 'START' for g in gold) / n):.3f})")
print("\nCalibration (model's P(START) bucket -> how often it was really a START):")
for lo in (0, .2, .4, .6, .8):
    b = [g == "START" for x, g in zip(p, gold) if lo <= x < lo + .2 or (lo == .8 and x == 1)]
    if b:
        print(f"  {lo:.0%}-{lo + .2:.0%}: {len(b):4d} players, {sum(b) / len(b):6.1%} were STARTs")
print(f"\nPer-player predictions saved to {args.out}")
