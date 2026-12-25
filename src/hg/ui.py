"""Local review page. Serves 127.0.0.1 only and reads and writes the same files as the CLI."""
from __future__ import annotations

import json
import re
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from hg import apply as ap
from hg import checks, review
from hg import decisions as dl


def state(run_dir: Path, mirror=None) -> dict:
    import calendar_convert as cc

    run = checks.Run(run_dir)
    timeline = []
    for span in run.data.get("time_spans", []):
        if span.get("date_earliest") and span.get("date_latest"):
            years = [int(re.match(r"-?\d+", span[k]).group()) for k in ("date_earliest", "date_latest")]
            eras = "; ".join(f"{k} {v}" for k, v in cc.from_ce(years[0]).items() if k != "CE") if years[0] > 0 else ""
            timeline.append({"label": span.get("recorded_date") or span.get("id"), "from": span["date_earliest"],
                             "to": span["date_latest"], "eras": eras})
    points = []
    for _, item in ap.iter_entities(run.data):
        p = checks._point(item.get("place_coordinates"))
        if p:
            points.append({"name": checks.names_in(item), "lon": p[0], "lat": p[1],
                           "new": (item.get("resolution") or {}).get("status") != "linked"})
    return {"status": review.status(run_dir, mirror), "issues": checks.collect(run_dir, mirror),
            "facts": review.facts(run_dir), "timeline": timeline, "map": points,
            "events": dl.events(run_dir)[-200:], "checklist": review.checklist(run_dir, mirror)}


def make_server(run_dir: Path, port: int = 8765, mirror=None, token: str = None) -> ThreadingHTTPServer:
    token = token or secrets.token_urlsafe(24)
    page = (Path(__file__).with_name("ui.html").read_text(encoding="utf-8")).replace("__TOKEN__", token)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, code: int, body: str, kind: str = "application/json"):
            data = body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", f"{kind}; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _local(self) -> bool:  # refuses DNS rebinding
            return self.headers.get("Host", "").split(":")[0] in ("127.0.0.1", "localhost")

        def _handle(self, body):
            url = urlparse(self.path)
            if not self._local():
                return self._send(403, '{"error": "local requests only"}')
            if url.path == "/" and body is None:
                return self._send(200, page, "text/html")
            if not secrets.compare_digest(self.headers.get("X-HG-Token", ""), token):
                return self._send(403, '{"error": "bad token; reload the page"}')
            try:
                if url.path == "/api/state":
                    out = state(run_dir, mirror)
                elif url.path == "/api/explain":
                    out = review.explain(run_dir, parse_qs(url.query)["entity"][0])
                elif url.path == "/api/decide":
                    out = review.decide(run_dir, body["issue"], body["option"], channel="ui", mirror=mirror)
                elif url.path == "/api/undo":
                    out = dl.revert(run_dir, body.get("decision")) or {}
                elif url.path == "/api/complete":
                    out = review.complete(run_dir, body["signer"], mirror)
                else:
                    return self._send(404, '{"error": "not found"}')
                self._send(200, json.dumps(out, ensure_ascii=False, default=str))
            except (ValueError, KeyError, OSError) as exc:
                self._send(400, json.dumps({"error": str(exc)}))

        def do_GET(self):
            self._handle(None)

        def do_POST(self):
            length = min(int(self.headers.get("Content-Length", 0)), 100_000)
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
            except ValueError:
                return self._send(400, '{"error": "bad JSON"}')
            self._handle(body)

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def serve(run_dir: Path, port: int = 8765, mirror=None) -> None:
    server = make_server(run_dir, port, mirror)
    print(f"Review page: http://127.0.0.1:{server.server_address[1]}/  (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
