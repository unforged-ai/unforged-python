"""A small web endpoint: your app uploads a document, gets the decision back as JSON.
Standard library only; the same few lines go in a Flask, Django or FastAPI view.

    python 32_upload_endpoint.py 8080
    curl --data-binary @application.pdf "http://127.0.0.1:8080/check?subject=cust-88"
    python 32_upload_endpoint.py --self-test application.pdf cust-88
"""

import json
import sys
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import unforged
from unforged import Unforged

client = Unforged()


class CheckHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        query = parse_qs(urlsplit(self.path).query)
        subject = query.get("subject", [""])[0]
        upload = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        try:
            r = client.nib.verify(upload, subject=subject)
            status, body = 200, {"decision": r.decision, "reasons": r.best_match.reasons if r.best_match else []}
        except unforged.NotFoundError:
            status, body = 404, {"error": f"{subject} has no reference signatures"}
        except (ValueError, unforged.CheckFailedError) as e:
            status, body = 400, {"error": str(e)}
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    if sys.argv[1] == "--self-test":
        server = ThreadingHTTPServer(("127.0.0.1", 0), CheckHandler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        with open(sys.argv[2], "rb") as fh:
            req = urllib.request.Request(
                f"http://127.0.0.1:{server.server_address[1]}/check?subject={sys.argv[3]}", data=fh.read())
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        print(opener.open(req).read().decode())
        server.shutdown()
    else:
        ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), CheckHandler).serve_forever()
