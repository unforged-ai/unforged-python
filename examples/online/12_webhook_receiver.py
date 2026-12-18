"""Receive check results as webhooks, and check each one really came from us.

    UNFORGED_WEBHOOK_SECRET=whsec_... python 12_webhook_receiver.py 8000
    python 12_webhook_receiver.py --self-test     # sends itself one signed event, then stops
"""

import hashlib
import hmac
import json
import os
import secrets
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

from unforged import WebhookSignatureError, webhooks

# The signing secret comes from the environment only. There is no fallback: a receiver running
# with a published default would accept events anyone could sign. The self-test makes a random
# secret for its one round trip, so it needs nothing set.
SECRET = os.environ.get("UNFORGED_WEBHOOK_SECRET")
if not SECRET:
    if "--self-test" in sys.argv:
        SECRET = "whsec_" + secrets.token_hex(24)
    else:
        sys.exit("set UNFORGED_WEBHOOK_SECRET to the endpoint's signing secret before starting the receiver")
seen = set()


class Receiver(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        try:
            event = webhooks.construct_event(body, self.headers.get("Unforged-Signature"), SECRET)
        except WebhookSignatureError as e:
            self.send_response(400)
            self.end_headers()
            print(f"refused: {e}")
            return
        self.send_response(200)
        self.end_headers()
        if event.id in seen:
            return
        seen.add(event.id)
        if event.type == "job.completed":
            print(f"job {event.data['job_id']} finished: {event.data.get('counts')}")
        elif event.type == "job.failed":
            print(f"job {event.data['job_id']} failed: {event.data['error']['detail']}")
        else:
            print(f"{event.type}: {event.data}")

    def log_message(self, *args):
        pass


def self_test(port: int) -> None:
    body = json.dumps({"id": "evt_1", "type": "job.completed", "created_at": "2026-10-12T12:00:00Z",
                       "data": {"job_id": "inv-2291", "counts": {"APPROVE": 2}}}).encode()
    t = str(int(time.time()))
    sig = hmac.new(SECRET.encode(), t.encode() + b"." + body, hashlib.sha256).hexdigest()
    req = urllib.request.Request(f"http://127.0.0.1:{port}/", data=body, method="POST",
                                 headers={"Unforged-Signature": f"t={t},v1={sig}"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    print("self-test answered", opener.open(req).status)


if __name__ == "__main__":
    testing = "--self-test" in sys.argv
    server = HTTPServer(("127.0.0.1", 0 if testing else int(sys.argv[1])), Receiver)
    if testing:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self_test(server.server_address[1])
        server.shutdown()
    else:
        print(f"listening on {server.server_address[1]}")
        server.serve_forever()
