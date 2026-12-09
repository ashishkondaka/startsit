"""Build startsit_eval_full_api.jsonl (all held-out 2026 players) for eval_api.py.

export.py writes the API-format file only for a 300-player sample, and it needs built.parquet.
This derives the same fields from startsit_eval_decision.jsonl, which holds every held-out card.
The baseline ("best recent average") is computed exactly as export.py does: rank players at each
position and week by form (last-4 PPR/g, or last season's PPR/g if no games yet) and START the top 12 QB/TE,
top 24 RB/WR. actual_ppr / actual_finish are not in that file, so they are left blank.
"""
import json, re
from collections import defaultdict

from export import CUT

import sys
SRC, OUT = (sys.argv[1:3] if len(sys.argv) >= 3 else ("startsit_eval_decision.jsonl", "startsit_eval_full_api.jsonl"))

rows = []
for line in open(SRC):
    r = json.loads(line)
    s = r["state"]
    m = re.match(r"Player: (.+) \((QB|RB|WR|TE), [^)]+\) \| (\d{4}) Week (\d+)", s)
    l4 = re.search(r"Recent form: ([\d.]+) PPR/g last 4", s)
    prev = re.search(r"; \d{4}: ([\d.]+) PPR/g\.", s)
    form = float(l4[1]) if l4 else (float(prev[1]) if prev else float("nan"))
    gold = json.loads(r["gold"])
    rows.append({"player": m[1], "position": m[2], "season": int(m[3]), "week": int(m[4]), "state": s,
                 "gold": gold["decision"], "gold_tier": gold["tier"], "form": form,
                 "actual_ppr": "", "actual_finish": ""})

groups = defaultdict(list)
for r in rows:
    groups[(r["season"], r["week"], r["position"])].append(r)
for (_, _, pos), g in groups.items():
    # same order as pandas rank(ascending=False, method="first") on rows sorted by form descending
    for k, r in enumerate(sorted(g, key=lambda r: -r["form"] if r["form"] == r["form"] else float("inf")), 1):
        r["baseline"] = "START" if k <= CUT[pos] else "SIT"

with open(OUT, "w") as fh:
    for r in rows:
        r.pop("form")
        fh.write(json.dumps(r) + "\n")
print(f"wrote {len(rows)} players to {OUT}")
