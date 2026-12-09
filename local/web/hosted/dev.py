"""Try the hosted site on this computer:  python web/hosted/dev.py   then open http://localhost:8790
(run web/hosted/build.sh first). Serves deploy/vercel/public and sends /api/ to the same code Vercel runs."""
import os, sys
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "deploy" / "vercel"
os.chdir(ROOT)
sys.path.insert(0, str(ROOT / "api"))
import index  # noqa: E402

TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".js": "text/javascript; charset=utf-8", ".svg": "image/svg+xml"}


class Dev(index.handler):
    def do_GET(self):
        path = self.path.split("?")[0]
        if path.startswith("/api/"):
            return super().do_GET()
        f = (ROOT / "public" / (path.lstrip("/") or "index.html")).resolve()
        if (ROOT / "public") not in f.parents or not f.is_file() or f.suffix not in TYPES:
            self.send_error(404)
            return
        body = f.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", TYPES[f.suffix])
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8790"))
    print(f"Hosted site preview at http://localhost:{port}", file=sys.stderr)
    ThreadingHTTPServer(("127.0.0.1", port), Dev).serve_forever()
