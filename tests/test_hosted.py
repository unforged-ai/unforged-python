import io
import os
import tempfile
import unittest
import urllib.request

import unforged
from unforged import Unforged
from unforged._hosted import parse_target
from unforged._http import _NoRedirect

from .fake_api import FakeAPI, result

PNG = b"\x89PNG\r\n\x1a\nfake"


class HostedTest(unittest.TestCase):
    def setUp(self) -> None:
        self.api = FakeAPI()
        self.client = Unforged(api_key="unf_test", base_url=self.api.url, max_retries=2)
        self.client._http._sleep = lambda s: None
        self.client._http._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(self.api.close)

    def file(self, name: str, data: bytes = PNG) -> str:
        p = os.path.join(self.tmp.name, name)
        with open(p, "wb") as fh:
            fh.write(data)
        return p

    def test_verify_uploads_files_and_reads_the_answer(self):
        self.api.on("POST", "/nib/checks", (200, result()))
        v = self.client.nib.verify(
            self.file("app.png"),
            references=[self.file("card.png"), b"raw-bytes"],
            target="1:412,1880,498,160",
            reference="APP-1042",
            metadata={"branch": "leeds"},
            policy="default",
        )
        self.assertEqual(v.decision, "APPROVE")
        self.assertTrue(v.approved)
        self.assertEqual(v.model, "nib-2.5")
        self.assertEqual(v.best_match.box, (412, 1880, 498, 160))
        self.assertEqual([s.ref for s in v.best_match.per_reference], ["ref_a", "ref_b"])

        req = self.api.requests[0]
        self.assertEqual(req.headers["authorization"], "Bearer unf_test")
        parts = req.parts()
        body = __import__("json").loads(parts["request"][1])
        item = body["items"][0]
        self.assertEqual(item["file"], "questioned")
        self.assertEqual(item["target"], {"page": 1, "bbox": [412, 1880, 498, 160]})
        self.assertEqual(item["metadata"], {"branch": "leeds"})
        self.assertEqual(body["policy"], "default")
        self.assertEqual(parts["questioned"], ("app.png", PNG))
        self.assertEqual(len(item["references"]), 2)
        for name in item["references"]:
            self.assertIn(name, parts)
        self.assertEqual(body["job_id"], req.headers["idempotency-key"])
        self.assertEqual(v.job_id, body["job_id"])

    def test_a_folder_of_references_uploads_each_file(self):
        self.api.on("POST", "/nib/checks", (200, result()))
        os.makedirs(os.path.join(self.tmp.name, "refs"))
        self.file(os.path.join("refs", "a.png"))
        self.file(os.path.join("refs", "b.png"))
        self.client.nib.verify(b"q", references=os.path.join(self.tmp.name, "refs"))
        parts = self.api.requests[0].parts()
        self.assertEqual([parts[n][0] for n in ("reference", "reference-2")], ["a.png", "b.png"])

    def test_urls_and_subjects_go_as_json(self):
        self.api.on("POST", "/nib/checks", (200, result()))
        self.client.nib.verify("https://files.example.com/a.pdf", subject="cust-88")
        req = self.api.requests[0]
        self.assertEqual(req.headers["content-type"], "application/json")
        item = req.json()["items"][0]
        self.assertEqual(item, {"file": {"url": "https://files.example.com/a.pdf"}, "subject_reference": "cust-88"})

    def test_a_queued_check_is_waited_for_across_pages(self):
        self.api.on("POST", "/nib/checks", (202, {"job_id": "inv-1", "status_url": "/nib/checks/inv-1"}))
        running = {"job_id": "inv-1", "status": "running", "results": [], "next_cursor": None}
        page1 = {"job_id": "inv-1", "status": "completed", "results": [result()], "next_cursor": "c2"}
        page2 = {"job_id": "inv-1", "status": "completed", "results": [result("FLAG", item_index=1)], "next_cursor": None}
        self.api.on("GET", "/nib/checks/inv-1", (200, running), (200, page1), (200, page2))
        job = self.client.nib.checks.create(
            [{"file": b"a", "subject_reference": "x"}, {"file": b"b", "subject_reference": "x"}], wait=True
        )
        self.assertEqual(job.status, "completed")
        self.assertEqual([r.decision for r in job.results], ["APPROVE", "FLAG"])
        self.assertTrue(all(r.job_id == "inv-1" for r in job.results))
        self.assertIn("cursor=c2", self.api.requests[-1].path)
        names = list(self.api.requests[0].parts())
        self.assertEqual(names, ["request", "questioned", "questioned-2"])

    def test_a_check_past_its_time_limit_is_waited_for(self):
        problem = {"code": "timeout", "detail": "the check continues", "job_id": "inv-2", "status_url": "/nib/checks/inv-2"}
        self.api.on("POST", "/nib/checks", (504, problem))
        done = {"job_id": "inv-2", "status": "completed", "results": [result()], "next_cursor": None}
        self.api.on("GET", "/nib/checks/inv-2", (200, done))
        v = self.client.nib.verify(b"x", subject="cust-88")
        self.assertEqual(v.decision, "APPROVE")
        self.assertEqual(sum(r.method == "POST" for r in self.api.requests), 1)

    def test_wait_gives_up_with_the_job_id(self):
        self.api.on("POST", "/nib/checks", (202, {"job_id": "inv-3", "status_url": "/x"}))
        self.api.on("GET", "/nib/checks/inv-3", (200, {"job_id": "inv-3", "status": "queued", "results": []}))
        with self.assertRaises(unforged.CheckTimeoutError) as e:
            self.client.nib.verify(b"x", subject="cust-88", timeout=0)
        self.assertEqual(e.exception.job_id, "inv-3")

    def test_a_failed_item_raises(self):
        failed = result(status="failed", decision=None, signatures=[], error={"type": "fetch_failed", "detail": "404 from host"})
        self.api.on("POST", "/nib/checks", (200, failed))
        with self.assertRaises(unforged.CheckFailedError) as e:
            self.client.nib.verify("https://x.example/a.png", subject="s")
        self.assertEqual(e.exception.type, "fetch_failed")

    def test_nothing_to_compare_with_is_not_found_as_offline(self):
        failed = result(status="failed", decision=None, signatures=[],
                        error={"type": "no_usable_references", "detail": "the subject has no enrolled references"})
        self.api.on("POST", "/nib/checks", (200, failed))
        with self.assertRaises(unforged.NotFoundError) as e:
            self.client.nib.verify(b"x", subject="nobody")
        self.assertEqual(e.exception.code, "no_usable_references")

    def test_errors_map_to_classes(self):
        for status, code, cls in [
            (401, "unauthorized", unforged.AuthenticationError),
            (402, "billing_required", unforged.BillingRequiredError),
            (403, "permission_denied", unforged.PermissionDeniedError),
            (404, "not_found", unforged.NotFoundError),
            (409, "conflict", unforged.ConflictError),
            (413, "too_large", unforged.InvalidRequestError),
            (429, "quota_exceeded", unforged.RateLimitError),
        ]:
            self.api.on("GET", "/nib/subjects/cust-88", (status, {"code": code, "detail": "no", "request_id": "req_9"}))
            with self.assertRaises(cls) as e:
                self.client.nib.subjects.get("cust-88")
            self.assertEqual((e.exception.status, e.exception.code, e.exception.request_id), (status, code, "req_9"))

    def test_rate_limits_are_retried_with_the_same_key(self):
        self.api.on(
            "POST",
            "/nib/checks/inv-1/items/0/confirm",
            (429, {"code": "rate_limited", "detail": "slow down"}, {"Retry-After": "1"}),
            (200, {"job_id": "inv-1", "item_index": 0, "confirmed_by": "k", "confirmed_at": "t", "learning": "queued"}),
        )
        c = self.client.nib.checks.confirm("inv-1", 0)
        self.assertEqual(c.learning, "queued")
        keys = {r.headers["idempotency-key"] for r in self.api.requests}
        self.assertEqual(len(self.api.requests), 2)
        self.assertEqual(len(keys), 1)

    def test_retries_run_out(self):
        self.api.on("GET", "/nib/usage", (503, {"code": "busy", "detail": "busy"}))
        with self.assertRaises(unforged.ServerError):
            self.client.nib.usage()
        self.assertEqual(len(self.api.requests), 3)

    def test_wrong_region_only_follows_our_hosts(self):
        self.api.on("GET", "/nib/usage", (421, {"code": "wrong_region", "detail": "elsewhere", "api_host": "https://evil.example"}))
        with self.assertRaises(unforged.WrongRegionError) as e:
            self.client.nib.usage()
        self.assertEqual(e.exception.api_host, "https://evil.example")
        t = self.client._http
        self.assertTrue(t._may_follow("https://us-ohio.api.unforged.sh"))
        self.assertFalse(t._may_follow("http://us-ohio.api.unforged.sh"))
        self.assertFalse(t._may_follow("https://unforged.sh.evil.example"))

    def test_enrol_names_references_from_their_files(self):
        self.api.on(
            "PUT",
            "/nib/subjects/cust-88/references",
            lambda req: (200, {"subject_reference": "cust-88", "references": [
                {"ref_id": n, "source": "signature_card", "status": "enrolled", "ref": "ref_" + n}
                for n in req.parts() if not n.startswith("source.")
            ]}),
        )
        e = self.client.nib.enrol("cust-88", [self.file("card 2019.png"), io.BytesIO(PNG)], source="signature_card")
        self.assertEqual([r.ref_id for r in e.references], ["card-2019", "ref-2"])
        parts = self.api.requests[0].parts()
        self.assertEqual(parts["source.card-2019"][1], b"signature_card")

    def test_enrol_by_url(self):
        self.api.on(
            "PUT",
            "/nib/subjects/cust-88/references",
            (200, {"subject_reference": "cust-88", "references": [{"ref_id": "card", "source": "unverified", "status": "rejected", "reason": "quality"}]}),
        )
        e = self.client.nib.subjects.enrol("cust-88", {"card": unforged.Url("https://f.example/c.png")})
        self.assertEqual(e.rejected[0].reason, "quality")
        self.assertEqual(self.api.requests[0].json(), {"references": [{"ref_id": "card", "url": "https://f.example/c.png", "source": "unverified"}]})

    def test_lists_page_through(self):
        self.api.on(
            "GET",
            "/nib/subjects",
            (200, {"subjects": [{"subject_reference": "a", "created_at": "t", "last_checked_at": None, "references": {"total": 2, "anchors": 2, "learned": 0}}], "next_cursor": "n"}),
            (200, {"subjects": [{"subject_reference": "b", "created_at": "t", "last_checked_at": None, "references": {"total": 1, "anchors": 1, "learned": 0}}], "next_cursor": None}),
        )
        subjects = list(self.client.nib.subjects.list(q="cust"))
        self.assertEqual([(s.subject_reference, s.reference_count) for s in subjects], [("a", 2), ("b", 1)])
        self.assertIn("q=cust", self.api.requests[0].path)

    def test_save_crops_downloads_each_signature(self):
        def answer(req):
            job = req.headers["idempotency-key"]
            self.api.on("GET", f"/nib/checks/{job}/items/0/image", (200, b"\x89PNGcrop"))
            return (200, result())

        self.api.on("POST", "/nib/checks", answer)
        out = os.path.join(self.tmp.name, "crops")
        v = self.client.nib.verify(self.file("app.png"), subject="c", save_crops=out)
        self.assertEqual(v.signatures[0].crop, os.path.join(out, "app-p1-1.png"))
        with open(v.signatures[0].crop, "rb") as fh:
            self.assertEqual(fh.read(), b"\x89PNGcrop")
        self.assertIn("signature=0", self.api.requests[-1].path)

    def test_a_job_id_you_choose_is_kept(self):
        self.api.on("POST", "/nib/checks", (200, result()))
        job = self.client.nib.checks.create([{"file": b"x", "subject_reference": "c"}], job_id="my-job")
        self.assertEqual((job.job_id, job.results[0].job_id), ("my-job", "my-job"))
        self.assertEqual(self.api.requests[0].headers["idempotency-key"], "my-job")

    def test_signer_match(self):
        sm = result(kind="signer_match", decision=None, signatures=[], signer_match={
            "status": "checked", "people": [{"label": "Jane"}], "unmatched": [], "ambiguous": [], "documents": [{"document": "document"}]})
        self.api.on("POST", "/nib/checks", (202, {"job_id": "sm-1", "status_url": "/nib/checks/sm-1"}))
        self.api.on("GET", "/nib/checks/sm-1", (200, {"job_id": "sm-1", "status": "completed", "results": [sm], "next_cursor": None}))
        m = self.client.nib.signer_match({"Jane": [b"id", {"file": b"form", "kind": "wet"}]}, [b"contract"])
        self.assertEqual(m.status, "checked")
        item = __import__("json").loads(self.api.requests[0].parts()["request"][1])["items"][0]
        self.assertEqual(item["people"][0]["specimens"], ["specimen", {"file": "specimen-2", "kind": "wet"}])
        self.assertEqual(item["documents"], ["document"])

    def test_offline_only_calls_say_so(self):
        with self.assertRaises(unforged.NotSupportedError):
            self.client.nib.extract_signatures(["a.pdf"], "out")

    def test_bad_ids_never_reach_the_api(self):
        with self.assertRaises(ValueError):
            self.client.nib.subjects.get("../keys")
        with self.assertRaises(ValueError):
            self.client.nib.subjects.get("cust-88\n")
        self.assertEqual(self.api.requests, [])


class TargetTest(unittest.TestCase):
    def test_forms(self):
        self.assertEqual(parse_target("box:sig"), {"page": 1, "box": "sig"})
        self.assertEqual(parse_target("2:1,2,3,4"), {"page": 2, "bbox": [1, 2, 3, 4]})
        self.assertEqual(parse_target({"page": 3, "box": "b"}), {"page": 3, "box": "b"})
        with self.assertRaises(ValueError):
            parse_target("nonsense")


class ConfigTest(unittest.TestCase):
    def test_region_and_key_from_the_environment(self):
        env = {"UNFORGED_API_KEY": "k", "UNFORGED_REGION": "us-ohio"}
        old = {k: os.environ.pop(k, None) for k in ("UNFORGED_MODE", "UNFORGED_BASE_URL", *env)}
        os.environ.update(env)
        try:
            c = Unforged()
            self.assertEqual((c.mode, c.base_url), ("hosted", "https://us-ohio.api.unforged.sh"))
        finally:
            for k in env:
                os.environ.pop(k, None)
            os.environ.update({k: v for k, v in old.items() if v is not None})

    def test_no_key_is_a_clear_error(self):
        old = os.environ.pop("UNFORGED_API_KEY", None)
        try:
            with self.assertRaises(unforged.AuthenticationError):
                Unforged(mode="hosted")
        finally:
            if old:
                os.environ["UNFORGED_API_KEY"] = old


if __name__ == "__main__":
    unittest.main()
