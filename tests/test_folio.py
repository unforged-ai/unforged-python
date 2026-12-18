import hashlib
import json
import os
import tempfile
import unittest
import urllib.request
from datetime import date

import unforged
from unforged import Unforged
from unforged._http import _NoRedirect

from .fake_api import FakeAPI
from .stand_in_api import serve


def direct(client: Unforged) -> Unforged:
    client._http._sleep = lambda s: None
    client._http._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    return client


class FolioStandInTest(unittest.TestCase):
    def setUp(self) -> None:
        self.server, self.url = serve()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.me = direct(Unforged(api_key="paul", base_url=self.url))
        self.colleague = direct(Unforged(api_key="sam", base_url=self.url))
        self.folio = self.me.folio
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def path(self, name: str, data: bytes) -> str:
        p = os.path.join(self.tmp.name, name)
        with open(p, "wb") as fh:
            fh.write(data)
        return p

    def test_file_and_read_back(self):
        data = b"%PDF-1.7 the lease"
        receipt = self.folio.records.file(self.path("lease.pdf", data), folder="clients/smith")
        self.assertEqual(receipt.sha256, hashlib.sha256(data).hexdigest())
        self.assertEqual(receipt.class_id, "standard")
        self.assertIsInstance(receipt.earliest_delete, date)
        record = self.folio.records.get(receipt.record_id)
        self.assertEqual(record.path, "clients/smith/lease.pdf")
        self.assertTrue(record.readable_now)
        self.assertEqual(self.folio.records.download(receipt.record_id), data)

    def test_filing_the_same_bytes_again_returns_the_same_receipt(self):
        a = self.folio.records.file(b"one", name="a.txt", folder="x")
        b = self.folio.records.file(b"one", name="a.txt", folder="x")
        self.assertEqual(a.record_id, b.record_id)
        with self.assertRaises(unforged.ConflictError):
            self.folio.records.file(b"two", name="a.txt", folder="x")

    def test_bytes_need_a_name(self):
        with self.assertRaises(ValueError):
            self.folio.records.file(b"x")

    def test_source_ref_needs_source_system(self):
        with self.assertRaises(ValueError):
            self.folio.records.file(b"x", name="x", source_ref="old-1")

    def test_download_to_a_folder_uses_the_records_name(self):
        r = self.folio.records.file(b"contents", name="note.txt")
        saved = self.folio.records.download(r.record_id, self.tmp.name)
        self.assertEqual(os.path.basename(saved), "note.txt")
        with open(saved, "rb") as fh:
            self.assertEqual(fh.read(), b"contents")

    def test_a_download_that_does_not_match_its_receipt_is_not_kept(self):
        r = self.folio.records.file(b"contents", name="tampered.txt")
        target = os.path.join(self.tmp.name, "out.txt")
        with self.assertRaises(unforged.IntegrityError):
            self.folio.records.download(r.record_id, target)
        self.assertFalse(os.path.exists(target))
        self.assertEqual(os.listdir(self.tmp.name), [])
        self.assertFalse(self.folio.records.check_integrity(r.record_id).ok)

    def test_byte_range(self):
        r = self.folio.records.file(b"0123456789", name="digits.txt")
        self.assertEqual(self.folio.records.download(r.record_id, byte_range=(2, 4)), b"234")
        self.assertEqual(self.folio.records.download(r.record_id, byte_range=(8, None)), b"89")
        with self.assertRaises(unforged.InvalidRequestError):
            self.folio.records.download(r.record_id, byte_range=(50, None))

    def test_list_follows_pages(self):
        for i in range(5):
            self.folio.records.file(f"doc {i}".encode(), name=f"{i}.txt", folder="batch/a" if i % 2 else "batch")
        self.assertEqual(len(list(self.folio.records.list("batch", limit=2))), 3)
        self.assertEqual(len(list(self.folio.records.list("batch", recursive=True, limit=2))), 5)

    def test_a_protected_folder_needs_a_reason(self):
        r = self.folio.records.file(b"private", name="case.txt", folder="hr/confidential")
        with self.assertRaises(unforged.ReasonRequiredError):
            self.folio.records.get(r.record_id)
        with self.folio.reasons.open("internal_review", folder="hr") as reason:
            self.assertEqual(self.folio.records.get(r.record_id, reason=reason).name, "case.txt")
            self.assertEqual(self.folio.records.download(r.record_id, reason=reason.id), b"private")
        with self.assertRaises(unforged.ReasonRequiredError):
            self.folio.records.get(r.record_id, reason=reason)
        got = self.folio.records.get(r.record_id, reason_code="internal_review", reason_text="audit")
        self.assertEqual(got.id, r.record_id)

    def test_reason_arguments_are_checked(self):
        with self.assertRaises(ValueError):
            self.folio.records.get("rec_1", reason="rsn_1", reason_code="x")
        with self.assertRaises(ValueError):
            self.folio.records.get("rec_1", reason_code="x", reason_text="café")
        with self.assertRaises(ValueError):
            self.folio.reasons.open("x", folder="a", matter="b")

    def test_hold_release_needs_a_colleague(self):
        r = self.folio.records.file(b"evidence", name="e.txt", folder="matters/m1")
        hold = self.folio.holds.place(folder="matters", reason_code="litigation", reason_text="claim 1042")
        self.assertEqual(hold.records_covered, 1)
        self.assertTrue(hold.active)
        with self.assertRaises(unforged.ConflictError):
            self.folio.records.move(r.record_id, "elsewhere", reason_code="tidy")
        request = self.folio.holds.request_release(hold, reason_code="settled")
        self.assertTrue(request.pending)
        with self.assertRaises(unforged.ConflictError):
            self.folio.approvals.approve(request, reason_code="settled")
        mine = list(self.folio.approvals.list(whose="mine"))
        self.assertEqual([a.id for a in mine], [request.id])
        self.assertTrue(mine[0].mine)
        done = self.colleague.folio.approvals.approve(request.id, reason_code="settled")
        self.assertTrue(done.approved)
        self.assertEqual(self.folio.holds.list(), [])
        self.assertEqual(len(self.folio.holds.list(include_released=True)), 1)

    def test_refused_requests_never_happen(self):
        r = self.folio.records.file(b"x", name="x.txt")
        request = self.folio.records.request_early_delete(r.record_id, reason_code="duplicate")
        refused = self.colleague.folio.approvals.refuse(request, reason_code="keep_it")
        self.assertEqual(refused.state, "refused")
        self.assertEqual(self.folio.records.get(r.record_id).state, "filed")
        self.assertEqual([a.id for a in self.folio.approvals.list(state="refused")], [request.id])

    def test_extend_retention_and_early_delete(self):
        r = self.folio.records.file(b"x", name="x.txt")
        later = date(r.earliest_delete.year + 3, 1, 31)
        change = self.folio.records.extend_retention(r.record_id, later, reason_code="regulator")
        self.assertEqual(change.earliest_delete, later)
        with self.assertRaises(unforged.InvalidRequestError):
            self.folio.records.extend_retention(r.record_id, "2027-01-01", reason_code="oops")
        request = self.folio.records.request_early_delete(r.record_id, reason_code="duplicate")
        self.assertEqual(request.action, "early_delete")
        self.colleague.folio.approvals.approve(request, reason_code="duplicate")
        with self.assertRaises(unforged.NotFoundError):
            self.folio.records.get(r.record_id)

    def test_a_locked_record_cannot_be_deleted_early(self):
        self.folio.classes.save("tax", name="Tax", period="6 years", lock="locked", reason_code="policy")
        r = self.folio.records.file(b"x", name="x.txt", retention_class="tax")
        self.assertEqual(r.lock, unforged.Lock.LOCKED)
        with self.assertRaises(unforged.ConflictError):
            self.folio.records.request_early_delete(r.record_id, reason_code="no")

    def test_classes_and_extension(self):
        made = self.folio.classes.save("hr", name="HR", period="2 years", notice_days=30, reason_code="policy")
        self.assertIsInstance(made, unforged.RetentionClass)
        self.assertEqual(made.period, {"unit": "years", "n": 2})
        self.assertEqual(made.end_action, {"action": "delete_after_notice", "notice_days": 30})
        self.folio.records.file(b"x", name="x.txt", retention_class="hr")
        longer = self.folio.classes.save("hr", name="HR", period="5 years", notice_days=30, reason_code="policy")
        self.assertEqual(longer.version, 2)
        preview = self.folio.classes.preview_extension("hr")
        self.assertEqual((preview.records, preview.to_version), (1, 2))
        request = self.folio.classes.request_extension("hr", reason_code="policy")
        self.colleague.folio.approvals.approve(request, reason_code="policy")
        self.assertEqual(self.folio.classes.preview_extension("hr").records, 0)
        shorter = self.folio.classes.save("hr", name="HR", period="1 year", notice_days=30, reason_code="policy")
        self.assertIsInstance(shorter, unforged.Approval)
        self.assertEqual(self.folio.classes.get("hr").version, 2)
        with self.assertRaises(unforged.NotFoundError):
            self.folio.classes.get("nope")
        with self.assertRaises(ValueError):
            self.folio.classes.save("x", name="X", period="forever", reason_code="p")

    def test_move_out_of_a_protected_folder_waits_for_approval(self):
        r = self.folio.records.file(b"x", name="x.txt", folder="confidential")
        pending = self.folio.records.move(r.record_id, "open", reason_code="tidy")
        self.assertIsInstance(pending, unforged.Approval)
        done = self.colleague.folio.approvals.approve(pending, reason_code="tidy")
        self.assertEqual(done.result["to"], "open")
        moved = self.folio.records.move(r.record_id, "archive", reason_code="tidy")
        self.assertEqual((moved.from_folder, moved.to_folder), ("open", "archive"))

    def test_file_from_a_check(self):
        self.me.nib.enrol("cust-88", [b"\x89PNG card"])
        result = self.me.nib.verify(self.path("application.pdf", b"%PDF app"), subject="cust-88")
        receipt = self.folio.records.file_from_check(result, folder="cases/88")
        record = self.folio.records.get(receipt.record_id)
        self.assertEqual(record.name, "application.pdf")
        self.assertEqual(record.nib_verdict, "APPROVE")
        self.assertEqual(record.attachments[0]["kind"], "nib_result")

    def test_queued_filing(self):
        queued = [self.folio.filings.queue(f"doc {i}".encode(), name=f"{i}.txt", folder="import") for i in range(3)]
        self.assertTrue(all(q.state == "queued" for q in queued))
        done = self.folio.filings.wait_all(queued)
        self.assertEqual([d.state for d in done], ["filed"] * 3)
        self.assertTrue(all(d.record_id for d in done))

    def test_search(self):
        self.folio.records.file(b"The lease ends in March", name="lease.txt", folder="clients/smith", matter="M-1")
        self.folio.records.file(b"Nothing here", name="other.txt", folder="clients/jones")
        names = self.folio.search("lease")
        self.assertEqual([h.record.name for h in names], ["lease.txt"])
        content = self.folio.search("ends march", content=True, matter="M-1")
        self.assertEqual(len(content), 1)
        self.assertEqual(content.hits[0].snippets[0].marked(), "The lease [ends] in March")
        with self.assertRaises(ValueError):
            self.folio.search("lease", matter="M-1")

    def test_erasure(self):
        self.folio.classes.save("short", name="Short", period="1 year", start="event", reason_code="policy")
        old = self.folio.records.file(b"old", name="old.txt", subject="jane", retention_class="short",
                                      source_system="old-dms", original_date="2019-01-01")
        new = self.folio.records.file(b"new", name="new.txt", subject="jane")
        held = self.folio.records.file(b"held", name="held.txt", subject="jane", folder="held")
        self.folio.holds.place(record=held.record_id, reason_code="litigation")
        assessment = self.folio.erasure.assess("jane")
        standing = {i.record_id: i.standing for i in assessment.items}
        self.assertEqual(standing, {old.record_id: "due", new.record_id: "retained", held.record_id: "held"})
        request = self.folio.erasure.request("jane", reason_code="subject_request")
        done = self.colleague.folio.approvals.approve(request, reason_code="subject_request")
        self.assertEqual(done.result["erased"], [old.record_id])
        with self.assertRaises(unforged.ConflictError):
            self.folio.erasure.request("jane", reason_code="subject_request")

    def test_ledger_custody_and_activity(self):
        r = self.folio.records.file(b"x", name="x.txt", folder="a")
        self.folio.records.get(r.record_id)
        custody = self.folio.records.custody(r.record_id)
        self.assertEqual([e.action for e in custody.events], ["record.filed", "record.viewed"])
        self.assertEqual(custody.events[1].prev, custody.events[0].hash)
        self.assertTrue(custody.integrity.ok)
        events = list(self.folio.ledger.list(action="record.", limit=1))
        self.assertEqual([e.action for e in events], ["record.custody_reported", "record.viewed", "record.filed"])
        page = self.folio.ledger.page(limit=1)
        self.assertEqual(page.head_keys[0].key_id, "stand-in-1")
        actor = events[0].actor
        self.assertGreater(self.folio.ledger.activity(actor).total, 0)

    def test_folders_attention_and_standing(self):
        self.folio.folders.create("clients/smith", matter="M-9")
        r = self.folio.records.file(b"x", name="x.txt", folder="clients/smith")
        self.assertEqual(self.folio.records.get(r.record_id).matter, "M-9")
        self.assertEqual([f.path for f in self.folio.folders.list()], ["clients"])
        self.assertEqual([f.path for f in self.folio.folders.list("clients")], ["clients/smith"])
        with self.assertRaises(unforged.ConflictError):
            self.folio.folders.create("clients")
        self.assertEqual(self.folio.attention().records_held, 1)
        standing = self.folio.standing()
        self.assertEqual(standing.state, "good")
        self.assertTrue(standing.ready)

    def test_webhooks(self):
        w = self.folio.webhooks.create("https://hooks.example.com/folio", ["folio.hold.applied", "folio.record.filed"])
        self.assertTrue(w.id.startswith("wh_"))
        self.assertTrue(w.secret.startswith("whsec_"))
        self.assertEqual(w.events, ["folio.record.filed", "folio.hold.applied"])
        self.assertNotIn(w.secret, repr(w))
        nib = self.me.nib.webhooks.create("https://hooks.example.com/nib", ["job.completed"])
        listed = self.folio.webhooks.list()
        self.assertEqual([x.id for x in listed], [w.id])
        self.assertIsNone(listed[0].secret)
        with self.assertRaises(unforged.NotFoundError):
            self.folio.webhooks.delete(nib)
        self.folio.webhooks.delete(w)
        self.assertEqual(self.folio.webhooks.list(), [])
        self.assertEqual([x.id for x in self.me.nib.webhooks.list()], [nib.id])
        with self.assertRaises(unforged.InvalidRequestError):
            self.folio.webhooks.create("https://hooks.example.com/folio", ["folio.restore.ready"])
        with self.assertRaises(unforged.InvalidRequestError):
            self.folio.webhooks.create("http://localhost/x", ["folio.record.filed"])
        with self.assertRaises(unforged.NotFoundError):
            self.folio.webhooks.delete(w.id)

    def test_actor_references_stay_out_of_reprs(self):
        r = self.folio.records.file(b"x", name="x.txt")
        self.assertNotIn("api_key:", repr(self.folio.records.get(r.record_id)))
        hold = self.folio.holds.place(record=r.record_id, reason_code="x")
        self.assertNotIn("api_key:", repr(hold))
        self.assertNotIn("api_key:", repr(list(self.folio.ledger.list())))


class FolioWireTest(unittest.TestCase):
    def setUp(self) -> None:
        self.api = FakeAPI()
        self.addCleanup(self.api.close)
        self.folio = direct(Unforged(api_key="unf_test", base_url=self.api.url, max_retries=2)).folio

    def test_filing_sends_the_bytes_and_the_settings(self):
        self.api.on("POST", "/folio/records", (201, {"record_id": "rec_1", "sha256": "ab"}))
        self.folio.records.file(b"data", name="a b.pdf", folder="x/y", retention_class="tax",
                                source_system="dms", original_date=date(2020, 5, 1), idempotency_key="k-1")
        req = self.api.requests[0]
        self.assertEqual(req.body, b"data")
        self.assertEqual(req.headers["content-type"], "application/octet-stream")
        self.assertEqual(req.headers["idempotency-key"], "k-1")
        self.assertIn("name=a+b.pdf", req.path)
        self.assertIn("class=tax", req.path)
        self.assertIn("original_date=2020-05-01", req.path)
        self.assertNotIn("matter=", req.path)

    def test_busy_filing_is_retried_with_the_same_key(self):
        self.api.on("POST", "/folio/records",
                    (503, {"code": "not_ready", "detail": "setting up"}, {"Retry-After": "0"}),
                    (201, {"record_id": "rec_1", "sha256": "ab"}))
        self.folio.records.file(b"data", name="a.pdf")
        keys = {r.headers["idempotency-key"] for r in self.api.requests}
        self.assertEqual((len(self.api.requests), len(keys)), (2, 1))

    def test_errors_map_to_classes(self):
        cases = [
            (428, "reason_required", unforged.ReasonRequiredError),
            (402, "access_suspended", unforged.BillingRequiredError),
            (409, "conflict", unforged.ConflictError),
            (404, "not_found", unforged.NotFoundError),
            (403, "permission_denied", unforged.PermissionDeniedError),
        ]
        for status, code, cls in cases:
            with self.subTest(code):
                self.api.on("GET", "/folio/records/rec_1", (status, {"code": code, "detail": code}))
                with self.assertRaises(cls) as ctx:
                    self.folio.records.get("rec_1")
                self.assertEqual(ctx.exception.code, code)

    def test_reason_headers(self):
        self.api.on("GET", "/folio/records/rec_1", (200, {"id": "rec_1"}))
        self.folio.records.get("rec_1", reason="rsn_9")
        self.folio.records.get("rec_1", reason_code="audit", reason_text="year end")
        a, b = self.api.requests
        self.assertEqual(a.headers["unforged-reason-id"], "rsn_9")
        self.assertEqual((b.headers["unforged-reason-code"], b.headers["unforged-reason"]), ("audit", "year end"))

    def test_ids_are_quoted_into_paths(self):
        self.api.on("GET", "/folio/records/a%2Fb", (200, {"id": "a/b"}))
        self.assertEqual(self.folio.records.get("a/b").id, "a/b")

    def test_change_bodies_carry_the_reason(self):
        self.api.on("POST", "/folio/holds", (201, {"id": "hld_1", "scope": {}, "reason_code": "x"}))
        self.folio.holds.place(subject="jane", reason_code="litigation", reason_text="claim")
        self.assertEqual(self.api.requests[0].json(), {
            "scope": {"kind": "subject", "value": "jane"}, "code": "litigation", "text": "claim"})

    def test_ledger_times_go_as_milliseconds(self):
        self.api.on("GET", "/folio/ledger", (200, {"entries": [], "next_before": None, "head_keys": []}))
        list(self.folio.ledger.list(since=date(2026, 1, 1), until=1767225600000))
        self.assertIn("from=1767225600000", self.api.requests[0].path)
        self.assertIn("to=1767225600000", self.api.requests[0].path)

    def test_webhooks_go_to_folios_routes(self):
        created = {"id": "wh_1", "url": "https://h.example.com", "events": ["folio.record.filed"],
                   "created_at": "2026-10-12T12:00:00Z", "secret": "whsec_once"}
        self.api.on("POST", "/folio/webhooks", (201, created))
        self.api.on("GET", "/folio/webhooks", (200, {"webhooks": [{k: v for k, v in created.items() if k != "secret"}]}))
        self.api.on("DELETE", "/folio/webhooks/a%2Fb", (204, None))
        w = self.folio.webhooks.create("https://h.example.com", ("folio.record.filed",))
        self.assertEqual(w.secret, "whsec_once")
        self.assertEqual([x.url for x in self.folio.webhooks.list()], ["https://h.example.com"])
        self.folio.webhooks.delete("a/b")
        post, get, delete = self.api.requests
        self.assertEqual(post.json(), {"url": "https://h.example.com", "events": ["folio.record.filed"]})
        self.assertNotIn("idempotency-key", post.headers)
        self.assertEqual((get.method, delete.method, delete.path), ("GET", "DELETE", "/folio/webhooks/a%2Fb"))

    def test_creating_a_webhook_is_never_sent_twice(self):
        self.api.on("POST", "/folio/webhooks", (503, {"code": "busy", "detail": "busy"}, {"Retry-After": "0"}),
                    (201, {"id": "wh_1"}))
        with self.assertRaises(unforged.UnforgedError):
            self.folio.webhooks.create("https://h.example.com", ["folio.record.filed"])
        self.assertEqual(len(self.api.requests), 1)

    def test_offline_has_no_folio(self):
        fake = os.path.join(os.path.dirname(__file__), "fake_nib.py")
        client = Unforged(mode="offline", binary=fake, licence="x.y.z")
        with self.assertRaises(unforged.NotSupportedError):
            client.folio
        with self.assertRaises(unforged.NotSupportedError):
            client.platform

    def test_folio_webhook_events_verify(self):
        body = json.dumps({"id": "evt_1", "type": "folio.record.filed", "created_at": "2026-10-12T12:00:00Z",
                           "data": {"record_id": "rec_1", "folder": "a", "name": "x.pdf"}}).encode()
        import hmac
        import time
        t = str(int(time.time()))
        sig = hmac.new(b"whsec_x", t.encode() + b"." + body, hashlib.sha256).hexdigest()
        event = unforged.webhooks.construct_event(body, f"t={t},v1={sig}", "whsec_x")
        self.assertEqual((event.type, event.data["record_id"]), ("folio.record.filed", "rec_1"))


if __name__ == "__main__":
    unittest.main()
