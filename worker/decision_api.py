"""Client for Unsloth Studio's local Decision API (standard library only)."""
import json, os, urllib.error, urllib.request

DEFAULT_URL = os.environ.get("UNSLOTH_URL", "http://localhost:8888/v1/systemone")

# Must match the questions the model was trained with (training/export.py).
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


class DecisionAPIError(RuntimeError):
    def __init__(self, code, body):
        super().__init__(f"Decision API {code}: {body[:300]}")
        self.code = code


def decide(state, model="default", url=DEFAULT_URL, key=None, timeout=300):
    """Return (p_start, expected_tier) for one player card."""
    body = json.dumps({"model": model, "state": state, "questions": QUESTIONS}).encode()
    headers = {"Content-Type": "application/json"}
    key = key or os.environ.get("UNSLOTH_API_KEY")
    if key:
        headers["Authorization"] = f"Bearer {key}"
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            ans = json.load(r)["answers"]
    except urllib.error.HTTPError as e:
        raise DecisionAPIError(e.code, e.read().decode(errors="replace")) from None
    except urllib.error.URLError as e:
        raise DecisionAPIError(0, str(e.reason)) from None
    p_start = float(ans["decision"]["probabilities"]["START"])
    tier = ans.get("tier", {}).get("score")
    return p_start, (float(tier) if tier is not None else None)
