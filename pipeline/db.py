"""Minimal Supabase (PostgREST) client using only the standard library."""
import json, os, urllib.error, urllib.request

URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
KEY = os.environ.get("SUPABASE_SECRET_KEY", "")


def _req(method, path, body=None, params="", prefer=None):
    if not URL or not KEY:
        raise RuntimeError("Set SUPABASE_URL and SUPABASE_SECRET_KEY")
    headers = {"apikey": KEY, "Authorization": f"Bearer {KEY}", "Content-Type": "application/json"}
    if prefer:
        headers["Prefer"] = prefer
    data = json.dumps(body, default=str).encode() if body is not None else None
    req = urllib.request.Request(f"{URL}/rest/v1/{path}{params}", data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            txt = r.read().decode()
            return json.loads(txt) if txt else None
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Supabase {method} {path} -> {e.code}: {e.read().decode(errors='replace')[:500]}") from None


def upsert(table, rows, on_conflict, chunk=500):
    for i in range(0, len(rows), chunk):
        _req("POST", table, rows[i:i + chunk], f"?on_conflict={on_conflict}",
             prefer="resolution=merge-duplicates,return=minimal")


def insert(table, row):
    return _req("POST", table, row, prefer="return=representation")


def select(table, params=""):
    return _req("GET", table, params=params) or []


def rpc(fn, args=None):
    return _req("POST", f"rpc/{fn}", args or {})
