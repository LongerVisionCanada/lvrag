#!/usr/bin/env python3
"""LVRAG Router v0.1 — loopback-only, deny-by-default, standard library."""
import argparse
import hmac
import json
import os
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROLES = {"guangong": "http://127.0.0.1:18767", "zhugeliang": "http://127.0.0.1:18768"}
MAX_BODY = 8192


def load_bindings(path):
    obj = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(obj, dict) or any(not isinstance(k, str) or not isinstance(v, str) or v not in ROLES for k, v in obj.items()):
        raise ValueError("invalid device-role bindings")
    return obj


class Router(BaseHTTPRequestHandler):
    server_version = "LVRAG-Router/0.1"

    def reply(self, status, payload):
        blob = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(blob)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(blob)

    def do_GET(self):
        if self.path == "/health":
            self.reply(200, {"status": "ok", "service": "lvrag-router", "version": "0.1", "authentication": "required"})
        else:
            self.reply(404, {"status": "not_found"})

    def do_POST(self):
        if self.path != "/v1/retrieve":
            return self.reply(404, {"status": "not_found"})
        presented = self.headers.get("Authorization", "")
        if not presented.startswith("Bearer ") or not hmac.compare_digest(presented[7:], self.server.token):
            return self.reply(401, {"status": "unauthorized"})
        try:
            length = int(self.headers.get("Content-Length", "-1"))
            if not 0 < length <= MAX_BODY:
                return self.reply(413, {"status": "invalid_request"})
            payload = json.loads(self.rfile.read(length))
            if not isinstance(payload, dict):
                raise ValueError("not a JSON object")
            device = payload.get("device_id")
            question = payload.get("question")
            top_k = payload.get("top_k", 4)
            if not isinstance(device, str) or not device or not isinstance(question, str) or not question.strip() or len(question) > 2048 or type(top_k) is not int or not 1 <= top_k <= 10:
                raise ValueError("invalid fields")
            role = self.server.bindings.get(device)
            if role is None:
                return self.reply(403, {"status": "device_not_bound"})
            if "ip_id" in payload and payload["ip_id"] != role:
                return self.reply(403, {"status": "role_mismatch"})
            request = urllib.request.Request(
                ROLES[role] + "/v1/retrieve",
                data=json.dumps({"ip_id": role, "question": question, "top_k": top_k}, ensure_ascii=False).encode("utf-8"),
                headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(request, timeout=3) as response:
                if response.status != 200:
                    raise ValueError("upstream HTTP error")
                raw = response.read(65537)
                if len(raw) > 65536:
                    raise ValueError("upstream oversized")
            result = json.loads(raw)
            if not isinstance(result, dict) or result.get("ip_id") != role or result.get("status") not in ("evidence_found", "insufficient_evidence") or not isinstance(result.get("evidence"), list) or len(result["evidence"]) > 10:
                raise ValueError("upstream contract mismatch")
            for item in result["evidence"]:
                if not isinstance(item, dict) or not isinstance(item.get("knowledge_id"), str) or not item["knowledge_id"].startswith("GG-ATOM-" if role == "guangong" else "ZGL-ATOM-"):
                    raise ValueError("invalid evidence item")
            self.reply(200, result)
        except (json.JSONDecodeError, ValueError, UnicodeDecodeError):
            self.reply(400, {"status": "invalid_request_or_upstream_response"})
        except (urllib.error.URLError, TimeoutError, OSError):
            self.reply(503, {"status": "retrieval_unavailable"})

    def log_message(self, fmt, *args):
        # Do not log device IDs, tokens, or questions.
        pass


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=18769)
    parser.add_argument("--bindings", required=True)
    args = parser.parse_args()
    if args.host != "127.0.0.1":
        parser.error("only loopback host is supported")
    token = os.environ.get("LVRAG_ROUTER_TOKEN", "")
    if len(token) < 32:
        parser.error("LVRAG_ROUTER_TOKEN must be at least 32 characters")
    server = ThreadingHTTPServer((args.host, args.port), Router)
    server.token = token
    server.bindings = load_bindings(args.bindings)
    print(f"LVRAG Router listening on {args.host}:{args.port}; bindings={len(server.bindings)}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
