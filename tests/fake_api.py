from __future__ import annotations

import email.parser
import email.policy
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

Answer = Union[Tuple[int, Any], Tuple[int, Any, Dict[str, str]], Callable[["Request"], Tuple]]


class Request:
    def __init__(self, method: str, path: str, headers: Dict[str, str], body: bytes) -> None:
        self.method = method
        self.path = path
        self.headers = {k.lower(): v for k, v in headers.items()}
        self.body = body

    def json(self) -> Any:
        return json.loads(self.body)

    def parts(self) -> Dict[str, Tuple[Optional[str], bytes]]:
        raw = b"Content-Type: " + self.headers["content-type"].encode() + b"\r\n\r\n" + self.body
        msg = email.parser.BytesParser(policy=email.policy.HTTP).parsebytes(raw)
        out = {}
        for part in msg.iter_parts():
            out[part.get_param("name", header="content-disposition")] = (
                part.get_filename(),
                part.get_payload(decode=True),
            )
        return out


class FakeAPI:
    def __init__(self) -> None:
        self.routes: Dict[Tuple[str, str], List[Answer]] = {}
        self.requests: List[Request] = []
        api = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                pass

            def _handle(self) -> None:
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n) if n else b""
                req = Request(self.command, self.path, dict(self.headers), body)
                api.requests.append(req)
                path = self.path.split("?", 1)[0]
                queue = api.routes.get((self.command, path))
                if not queue:
                    status, payload, headers = 404, {"code": "not_found", "detail": f"no route {path}"}, {}
                else:
                    answer = queue.pop(0) if len(queue) > 1 else queue[0]
                    if callable(answer):
                        answer = answer(req)
                    status, payload = answer[0], answer[1]
                    headers = answer[2] if len(answer) > 2 else {}
                if isinstance(payload, (bytes, bytearray)):
                    data, ctype = bytes(payload), "image/png"
                elif payload is None:
                    data, ctype = b"", "application/json"
                else:
                    data = json.dumps(payload).encode()
                    ctype = "application/problem+json" if status >= 400 else "application/json"
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("X-Request-Id", "req_test")
                for k, v in headers.items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = _handle

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        self.thread.start()

    def on(self, method: str, path: str, *answers: Answer) -> None:
        self.routes[(method, path)] = list(answers)

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def result(decision: str = "APPROVE", **over: Any) -> Dict[str, Any]:
    r = {
        "id": "ver_1",
        "item_index": 0,
        "kind": "check",
        "file": "questioned",
        "subject_reference": "cust-88",
        "reference": "APP-1042",
        "process": None,
        "metadata": None,
        "status": "completed",
        "error": None,
        "decision": decision,
        "input_type": "photo",
        "pages": 1,
        "notes": [],
        "signatures": [
            {
                "index": 0,
                "page": 1,
                "bbox": [412, 1880, 498, 160],
                "located_by": "detector",
                "quality": {"ok": True, "effective_dpi": 300, "sharpness": 0.8, "contrast": 0.9, "issues": []},
                "match_probability": 0.94,
                "band": [0.9, 0.97],
                "reference_count": 2,
                "per_reference": [{"ref": "ref_a", "probability": 0.95}, {"ref": "ref_b", "probability": 0.9}],
                "flags": [],
                "decision": decision,
                "reasons": ["matches the references"],
                "best_match": True,
            }
        ],
        "anchor_probability": None,
        "signer_match": None,
        "versions": {"model": "nib-2.5", "policy": "default@7", "api_version": "2026-10-05"},
        "input_hashes": None,
        "timings_ms": {"total": 812},
    }
    r.update(over)
    return r
