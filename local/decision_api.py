"""Tiny client for Unsloth's local Decision API (standard library only)."""
import json, os, urllib.request, urllib.error

from export import QUESTIONS

DEFAULT_URL = os.environ.get("UNSLOTH_URL", "http://localhost:8888/v1/systemone")


def decide(state, model="default", url=DEFAULT_URL, timeout=120):
    """Return (p_start, expected_tier, raw_answers) for one player card."""
    body = json.dumps({"model": model, "state": state, "questions": QUESTIONS}).encode()
    headers = {"Content-Type": "application/json"}
    key = os.environ.get("UNSLOTH_API_KEY")  # leave unset if you turned on keyless localhost access
    if key:
        headers["Authorization"] = f"Bearer {key}"
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            out = json.load(r)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Decision API {e.code}: {e.read().decode(errors='replace')[:300]}") from None
    ans = out["answers"]
    p_start = float(ans["decision"]["probabilities"]["START"])
    tier = ans.get("tier", {}).get("score")
    return p_start, (float(tier) if tier is not None else None), ans
