#!/usr/bin/env python3
"""Local OpenAI-compatible endpoint that records what a desktop app sends to it.

Point a setup-advisor app at this instead of api.openai.com and every request
it makes -- system prompt, telemetry summary, everything -- lands in a JSONL
file on your own disk. It is your own API key and your own traffic, so nothing
here involves the vendor's binary at all.

    python tools/teardown/capture_proxy.py --port 8787 --out captures

Then point the app's API base URL at http://127.0.0.1:8787/v1 and use the app
normally. When you are done:

    python tools/teardown/capture_proxy.py --decode captures/requests.jsonl

Modes
    --out DIR            where to write requests.jsonl and responses.jsonl
    --port N             listen port (default 8787)
    --upstream URL       forward to a real provider instead of answering locally
    --upstream-key KEY   bearer token for the upstream
    --upstream-model ID  model name to send upstream
    --decode FILE        print the captured prompts, then exit

No dependencies beyond the standard library. Nothing is written outside --out.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

MAX_BODY_BYTES = 32 * 1024 * 1024

# Headers that are worth keeping because they describe the request, and headers
# that are not because they carry the user's key.
KEEP_HEADERS = ("content-type", "user-agent", "x-stainless-lang", "anthropic-version")
DROP_HEADERS = ("authorization", "x-api-key", "api-key", "cookie", "proxy-authorization")


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime())


class Store:
    """Append-only JSONL sink. One file per direction."""

    def __init__(self, out_dir: Path) -> None:
        self.out_dir = out_dir
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.requests = self.out_dir / "requests.jsonl"
        self.responses = self.out_dir / "responses.jsonl"

    def write(self, path: Path, record: dict) -> None:
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def _redact_headers(headers) -> dict:
    kept = {}
    for name, value in headers.items():
        lowered = name.lower()
        if lowered in DROP_HEADERS:
            kept[lowered] = "<redacted>"
        elif lowered in KEEP_HEADERS:
            kept[lowered] = value
    return kept


def _fake_completion(model: str) -> dict:
    """A minimal, valid OpenAI-shaped response so the app does not error out."""
    return {
        "id": "chatcmpl-capture",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": {
                    "role": "assistant",
                    "content": "[capture proxy] request recorded, no model was called.",
                },
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
    }


def _fake_response_api(model: str) -> dict:
    return {
        "id": "resp_capture",
        "object": "response",
        "created_at": int(time.time()),
        "model": model,
        "status": "completed",
        "output": [
            {
                "type": "message",
                "role": "assistant",
                "status": "completed",
                "content": [
                    {
                        "type": "output_text",
                        "text": "[capture proxy] request recorded, no model was called.",
                    }
                ],
            }
        ],
        "usage": {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0},
    }


def _fake_models() -> dict:
    return {
        "object": "list",
        "data": [
            {"id": "capture-model", "object": "model", "owned_by": "capture-proxy"},
        ],
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "CaptureProxy/1.0"
    store: Store
    args: argparse.Namespace

    # Keep the console readable; the detail is in the log file.
    def log_message(self, fmt, *args):  # noqa: A003 - stdlib signature
        sys.stderr.write("[%s] %s\n" % (_now(), fmt % args))

    def _read_body(self) -> bytes:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return b""
        return self.rfile.read(min(length, MAX_BODY_BYTES))

    def _send_json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802 - stdlib signature
        if self.path.rstrip("/").endswith("/models"):
            self._send_json(_fake_models())
            return
        self._send_json({"object": "capture", "path": self.path, "at": _now()})

    def do_POST(self):  # noqa: N802 - stdlib signature
        raw = self._read_body()
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except Exception:
            parsed = {"_unparsed": raw.decode("utf-8", "replace")}

        model = "unknown"
        if isinstance(parsed, dict):
            model = parsed.get("model") or parsed.get("model_id") or "unknown"

        self.store.write(
            self.store.requests,
            {
                "at": _now(),
                "method": "POST",
                "path": self.path,
                "headers": _redact_headers(self.headers),
                "model": model,
                "body": parsed,
            },
        )

        if self.args.upstream:
            payload = self._forward(raw, model)
        else:
            if "/responses" in self.path:
                payload = _fake_response_api(model)
            elif "/embeddings" in self.path:
                payload = {"object": "list", "data": [], "model": model}
            else:
                payload = _fake_completion(model)

        self.store.write(
            self.store.responses,
            {"at": _now(), "path": self.path, "body": payload},
        )
        self._send_json(payload)

    def _forward(self, raw: bytes, model: str) -> dict:
        url = self.args.upstream.rstrip("/") + "/" + self.path.lstrip("/")
        body = raw
        if self.args.upstream_model and isinstance(json.loads(raw or b"{}"), dict):
            body = json.dumps({**json.loads(raw), "model": self.args.upstream_model}).encode("utf-8")

        request = urllib.request.Request(url, data=body, method="POST")
        request.add_header("Content-Type", "application/json")
        if self.args.upstream_key:
            request.add_header("Authorization", "Bearer " + self.args.upstream_key)
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", "replace")
            return {"_upstream_error": error.code, "_body": detail}
        except Exception as error:  # network problems should not kill the proxy
            return {"_upstream_error": str(error)}


def decode(path: Path) -> int:
    """Print what was captured, in the shape a reader actually wants."""
    if not path.exists():
        print("no capture file at %s" % path, file=sys.stderr)
        return 1

    count = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        body = record.get("body", {})
        count += 1
        print("=" * 78)
        print("request %d  at %s  path %s  model %s"
              % (count, record.get("at"), record.get("path"), record.get("model")))

        if isinstance(body, dict) and isinstance(body.get("messages"), list):
            for message in body["messages"]:
                role = message.get("role", "?")
                content = message.get("content")
                if isinstance(content, list):
                    chunks = []
                    for part in content:
                        if isinstance(part, dict):
                            if part.get("type") == "text":
                                chunks.append(part.get("text", ""))
                            elif part.get("type") == "input_text":
                                chunks.append(part.get("text", ""))
                            else:
                                chunks.append("[%s]" % part.get("type"))
                        elif isinstance(part, str):
                            chunks.append(part)
                    content = "\n".join(chunks)
                print("-" * 78)
                print("[%s]" % role)
                print(content if isinstance(content, str) else json.dumps(content, indent=2))
        else:
            print(json.dumps(body, indent=2)[:4000])

    print("=" * 78)
    print("%d request(s) captured in %s" % (count, path))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--out", default="captures", help="output directory for the JSONL logs")
    parser.add_argument("--upstream", default=os.environ.get("CAPTURE_UPSTREAM", ""))
    parser.add_argument("--upstream-key", default=os.environ.get("CAPTURE_UPSTREAM_KEY", ""))
    parser.add_argument("--upstream-model", default=os.environ.get("CAPTURE_UPSTREAM_MODEL", ""))
    parser.add_argument("--decode", metavar="FILE", default="", help="print a capture file and exit")
    args = parser.parse_args()

    if args.decode:
        return decode(Path(args.decode))

    Handler.store = Store(Path(args.out))
    Handler.args = args

    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print("capture proxy listening on http://127.0.0.1:%d/v1" % args.port)
    print("logging to %s" % Path(args.out).resolve())
    if args.upstream:
        print("forwarding to %s" % args.upstream)
    else:
        print("no upstream set: requests are recorded and answered locally, so no tokens are spent")
    print("ctrl-c to stop")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
