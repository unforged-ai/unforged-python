"""The shared conformance suite (UNF-1147), played through this SDK against its stand-in API.

Point UNFORGED_CONFORMANCE_DIR at the suite's folder; without it the test is skipped.
"""

import json
import os
import subprocess
import sys
import time
import unittest
import urllib.request
from pathlib import Path

from unforged import Unforged, WebhookSignatureError, webhooks
from unforged.errors import APIError, UnforgedError

DIR = os.environ.get("UNFORGED_CONFORMANCE_DIR")


def _files(base, args):
    return [base / f for f in args.get("files") or []]


def _raw(v):
    return dict(getattr(v, "raw", v) or {})


def play(client, base, call, a):
    loupe = client.loupe
    if call == "loupe.check":
        r = loupe.check(_files(base, a))
        return {"check_id": r.check_id, "result": _raw(r.result)}
    if call == "loupe.checks.create":
        return _raw(loupe.checks.create(_files(base, a), idempotency_key=a.get("idempotency_key")))
    if call == "loupe.checks.list":
        items, cursor = loupe.checks.page(limit=a.get("limit"), cursor=a.get("cursor"))
        return {"checks": [_raw(c) for c in items], "next_cursor": cursor}
    if call == "loupe.checks.get":
        return _raw(loupe.checks.get(a["check_id"]))
    if call in ("loupe.checks.review", "loupe.review"):
        return _raw(loupe.review(a["check_id"], a.get("outcome", ""), a.get("note", "")))
    if call in ("loupe.summary", "loupe.checks.summary"):
        s = loupe.summary(a["check_id"])
        return {"summary": _raw(s) if s else None}
    cases = loupe.cases
    if call == "loupe.cases.open":
        app = a.get("applicant") or {}
        return _raw(
            cases.open(
                app.get("name", ""), a.get("fraud_type", ""), email=app.get("email"), reference=app.get("reference")
            )
        )
    if call == "loupe.cases.get":
        return _raw(cases.get(a["case_id"]))
    if call == "loupe.cases.list":
        items, cursor = cases.page(
            status=a.get("status"), matter_id=a.get("matter_id"), cursor=a.get("cursor"), limit=a.get("limit")
        )
        return {"cases": [_raw(c) for c in items], "next_cursor": cursor}
    if call == "loupe.cases.add_round":
        replaces = [(r["round"], r["index"]) if r else None for r in a.get("replaces") or []]
        return _raw(cases.add_round(a["case_id"], _files(base, a), replaces=replaces))
    if call == "loupe.cases.ask_for_more":
        return _raw(
            cases.ask_for_more(
                a["case_id"], a.get("asks") or [], note=a.get("note"), days=a.get("days"), send=a.get("send", True)
            )
        )
    if call == "loupe.cases.suggestions":
        return {"suggestions": [_raw(s) for s in cases.suggestions(a["case_id"])]}
    if call == "loupe.cases.review":
        return _raw(cases.review(a["case_id"], a.get("outcome", ""), a.get("note", "")))
    if call == "webhooks.verify":
        try:
            webhooks.verify_signature(
                a.get("body", ""),
                a.get("header"),
                a.get("secret", ""),
                tolerance=a.get("tolerance_s", 300),
                now=a.get("now"),
            )
            return True
        except WebhookSignatureError:
            return False
    raise NotImplementedError(f"the Python runner doesn't know the call {call} yet")


def check(match, expect, got, error):
    status = expect.get("status")
    if error is not None:
        want = expect.get("error") or ({"status": status} if status and status >= 400 else None)
        if want is None:
            return [f"the SDK gave back an error: {error!r}"]
        have = {"code": getattr(error, "code", None), "status": getattr(error, "status", None)}
        return match(want, have, "error")
    if "result" in expect:
        return match(expect["result"], got, "result")
    if "error" in expect or (status and status >= 400):
        return [f"the SDK should have given back an error, not {got!r}"]
    if "body" in expect:
        return match(expect["body"], got, "body")
    return []


@unittest.skipUnless(DIR, "UNFORGED_CONFORMANCE_DIR isn't set")
class SharedScenarios(unittest.TestCase):
    def test_the_shared_scenarios_pass(self):
        base = Path(DIR)
        sys.path.insert(0, str(base))
        import conformance as suite

        proc = subprocess.Popen(
            [sys.executable, str(base / "standin.py"), "--port", "0"], stdout=subprocess.PIPE, text=True
        )
        self.addCleanup(proc.kill)
        line = proc.stdout.readline()
        url = line[line.index("http://"):].strip()

        def control(method, path, body=None):
            data = json.dumps(body).encode() if body is not None else None
            req = urllib.request.Request(url + path, data=data, method=method, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req) as r:
                return json.loads(r.read() or b"null")

        run = str(int(time.time() * 1000))
        failed, skipped, ran = {}, [], 0
        for sc in suite.scenarios():
            steps = sc["steps"]
            if any(s["call"] == "http.post" for s in steps):
                skipped.append(f"{sc['name']}: a raw HTTP call")
                continue
            modes = []
            if {"online", "standin"} & set(sc.get("modes") or []):
                modes.append("hosted")
            if "offline" in (sc.get("modes") or []):
                modes.append("offline")
            for mode in modes:
                control("POST", "/_conformance/scenario", {"name": sc["name"]})
                ran += 1
                saved = {"run": run}
                errs = []
                refused = False
                for i, step in enumerate(steps):
                    if i + 1 < len(steps) and steps[i + 1].get("retry"):
                        continue
                    args = suite.fill(step.get("args") or {}, saved)
                    got, error = None, None
                    try:
                        key = args["key"] if "key" in args else "unf_test_conformance"
                        opts = {"mode": mode, "api_key": key, "max_retries": 3}
                        opts["api_version"] = args.get("api_version") or sc.get("api_version")
                        opts["base_url" if mode == "hosted" else "local_url"] = url
                        try:
                            client = Unforged(**opts)
                        except UnforgedError as e:
                            refused = True
                            raise e
                        got = play(client, base, step["call"], args)
                    except (APIError, UnforgedError) as e:
                        error = e
                    expect = suite.fill(step.get("expect") or {}, saved)
                    if refused and isinstance(expect.get("error"), dict):
                        expect["error"].pop("status", None)
                    for e in check(suite.match, expect, got, error):
                        errs.append(f"step {i + 1} ({step['call']}): {e}")
                    if error is None and isinstance(got, dict):
                        for k, path in (step.get("save") or {}).items():
                            v = suite.at(got, path[5:] if path.startswith("body.") else path)
                            if v is not None:
                                saved[k] = v
                report = control("GET", "/_conformance/report")
                if not report.get("passed") and not (refused and report.get("seen") == 0):
                    errs += [f"the stand-in: {f}" for f in report.get("failures") or []]
                if errs:
                    failed[f"{sc['name']} ({mode})"] = errs
        print(f"ran {ran} scenario plays; skipped {skipped}", file=sys.stderr)
        self.assertEqual(failed, {}, json.dumps(failed, indent=2))


if __name__ == "__main__":
    unittest.main()
