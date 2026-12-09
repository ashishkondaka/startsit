"""Write MODELS.md from the model_runs table: every model version, what it learned from, and how it tested.

Run by the cloud job after each refresh; the workflow commits the file when it changes.
"""
import os, sys

import db

HEAD = """# Model versions: data and accuracy

Every start/sit model that has been trained, what data it learned from, and how it did on weeks it had never seen.
This file is written automatically from the `model_runs` table after each test (`local/retrain.py`); don't edit it by hand.

**How to read it.** Each test uses held-out weeks: weeks no model in that test was trained on. Every model starts
its top 12 QB/TE and top 24 RB/WR per week; *accuracy* is the share of those start/sit calls that were right, and
*AUC* is how well it orders players (0.5 is a coin flip, 1.0 is perfect). Compare models **within the same test**:
different tests use different weeks and players, so numbers across tests aren't comparable. With a few hundred
players per test, gaps under about 3 points of accuracy are within noise.
"""


def main(path):
    runs = db.select("model_runs", "?select=*&order=tested_at.asc,id.asc")
    out = [HEAD, "## Versions and their data\n",
           "| Version | Learns from | Training cards | Trained through | Card |", "|---|---|---|---|---|"]
    seen = {}
    for r in runs:
        if r["version"] == "baseline":
            continue
        cur = seen.setdefault(r["version"], dict(r))
        for k in ("train_cards", "trained_through", "sources"):
            cur[k] = cur.get(k) or r.get(k)
    card = {1: "v1: form, usage, matchup, Vegas, injuries", 2: "v2: v1 + opportunity line", 3: "v3: v2 + projections and expert consensus"}
    for v, r in seen.items():
        out.append(f"| {v} | {r.get('sources') or ''} | {r['train_cards']:,} |" if r.get("train_cards") else f"| {v} | {r.get('sources') or ''} | |")
        out[-1] += f" {r.get('trained_through') or ''} | {card.get(r.get('card_format'), '')} |"
    tests = {}
    for r in runs:
        tests.setdefault((r["test_weeks"], r["test_players"], r["tested_at"][:10]), []).append(r)
    out.append("\n## Tests, newest first\n")
    for (weeks, n, day), rows in sorted(tests.items(), key=lambda kv: kv[0][2], reverse=True):
        out += [f"### {weeks}: {n} players (tested {day})\n", "| Model | Accuracy | AUC | In use after this test | Note |", "|---|---|---|---|---|"]
        for r in sorted(rows, key=lambda r: -r["accuracy"]):
            auc = f"{r['auc']:.3f}" if r.get("auc") is not None else ""
            out.append(f"| {r['version']} | {r['accuracy']:.1%} | {auc} | {'yes' if r.get('in_use') else ''} | {r.get('note') or ''} |")
        out.append("")
    text = "\n".join(out).rstrip() + "\n"
    if not os.path.exists(path) or open(path).read() != text:
        open(path, "w").write(text)
        print("MODELS.md updated")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "MODELS.md")
