"""Write Unsloth Decision-model files (state / questions / gold) from built.parquet."""
import json, os, random
import numpy as np
import pandas as pd

CUT = {"QB": 12, "RB": 24, "WR": 24, "TE": 12}
QUESTIONS = {
    "decision": {
        "type": "choice",
        "instructions": "In a 12-team PPR league, should this player be in your starting lineup this week?",
        "criteria": {
            "START": "likely to finish as a weekly starter at his position (top 12 QB/TE, top 24 RB/WR)",
            "SIT": "likely to finish outside starter range, or not play",
        },
    },
    "tier": {
        "type": "score",
        "instructions": "How will this player finish at his position this week?",
        "criteria": ["outside starter range or did not play", "low-end starter", "top-tier starter"],
    },
}


def tier_of(d):
    return [0 if (not p or r > CUT[pos]) else (2 if r <= CUT[pos] / 2 else 1)
            for p, r, pos in zip(d.played, d.pos_rank, d.position)]


def state_of(text):
    return "\n".join(l for l in text.split("\n") if not l.startswith("Decision:"))


if __name__ == "__main__":
    d = pd.read_parquet("built.parquet")
    d["tier"] = tier_of(d)
    # simple baseline: start the top-N players by recent form at each position that week
    d["form_rank"] = d.groupby(["season", "week", "position"]).form_ppg.rank(ascending=False, method="first")
    d["baseline"] = np.where(d.form_rank <= d.position.map(CUT), "START", "SIT")
    qs = json.dumps(QUESTIONS)

    def rows(s):
        return [{"state": state_of(t), "questions": qs, "gold": json.dumps({"decision": l, "tier": int(ti)})}
                for t, l, ti in zip(s.text, s.label, s.tier)]

    def write(path, recs):
        with open(path, "w") as fh:
            fh.writelines(json.dumps(r) + "\n" for r in recs)

    tr, ev = d[d.split == "train"], d[d.split == "eval"]
    write("startsit_train_decision.jsonl", rows(tr))
    write("startsit_eval_decision.jsonl", rows(ev))
    if "text_v2" in ev:   # the same held-out players on the older card, so a v2 model is tested on what it was trained on
        write("startsit_eval_decision_v2.jsonl", rows(ev.assign(text=ev.text_v2)))
    if "text_v1" in ev:
        write("startsit_eval_decision_v1.jsonl", rows(ev.assign(text=ev.text_v1)))
    if "text_v4" in ev:   # v4 card (practice days): train file adds the midweek copies build.py wrote
        mid = pd.read_parquet("built_v4_midweek.parquet") if os.path.exists("built_v4_midweek.parquet") else d.iloc[:0]
        if len(mid):
            mid["tier"] = tier_of(mid)
        write("startsit_train_decision_v4.jsonl", rows(pd.concat([tr, mid]).assign(text=lambda s: s.text_v4)))
        write("startsit_eval_decision_v4.jsonl", rows(ev.assign(text=ev.text_v4)))
        print("v4 train", len(tr) + len(mid), f"({len(mid)} midweek copies)", "eval", len(ev))
    small = ev.sample(300, random_state=7)
    write("startsit_eval_small_decision.jsonl", rows(small))

    # file for eval_api.py: same rows plus the outcome details and the baseline call
    api = [{"player": x.full_name, "position": x.position, "season": int(x.season), "week": int(x.week),
            "state": state_of(x.text), "gold": x.label, "gold_tier": int(x.tier), "baseline": x.baseline,
            "actual_ppr": round(float(x.ppr), 1), "actual_finish": (f"{x.position}{int(x.pos_rank)}" if x.played else "DNP")}
           for x in small.itertuples()]
    write("startsit_eval_small_api.jsonl", api)
    print("train", len(tr), "eval", len(ev), "small", len(small), "START share small", (small.label == "START").mean().round(3))
