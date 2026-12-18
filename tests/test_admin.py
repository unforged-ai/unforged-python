import os
import unittest

import unforged
from unforged import Unforged

from .fake_api import FakeAPI
from .stand_in_api import serve
from .test_folio import direct

PNG = b"\x89PNG\r\n\x1a\nblank"


class AdminStandInTest(unittest.TestCase):
    def setUp(self) -> None:
        self.server, self.url = serve()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.client = direct(Unforged(api_key="test", base_url=self.url))
        self.nib = self.client.nib

    def test_sessions(self):
        s = self.nib.sessions.create("cust-88", ttl_seconds=120)
        self.assertEqual(s.subject_reference, "cust-88")
        self.assertTrue(s.token.startswith("unf_ses_"))
        self.assertNotIn(s.token, repr(s))
        self.nib.sessions.revoke(s)
        with self.assertRaises(ValueError):
            self.nib.sessions.create("../x")

    def test_policies(self):
        p = self.nib.policies.save("strict", approve_threshold=0.85, fail_threshold=0.3, auto_threshold=0.7)
        self.assertEqual((p.id, p.version), ("strict@1", 1))
        again = self.nib.policies.save("strict", approve_threshold=0.85, fail_threshold=0.3, auto_threshold=0.7)
        self.assertEqual(again.version, 1)
        self.nib.policies.save("strict", approve_threshold=0.9, fail_threshold=0.3, auto_threshold=0.7)
        self.assertEqual(self.nib.policies.get("strict").version, 2)
        self.assertEqual(self.nib.policies.get("strict", version=1).approve_threshold, 0.85)
        self.assertEqual([x.id for x in self.nib.policies.list()], ["strict@2"])
        with self.assertRaises(unforged.NotFoundError):
            self.nib.policies.get("nope")

    def test_templates(self):
        t = self.nib.templates.create("claim-v1", PNG, {"applicant_signature": (400, 1860, 520, 200)}, name="Claim")
        self.assertEqual((t.blank_type, t.boxes[0]["w"]), ("png", 520))
        self.assertEqual(self.nib.templates.get("claim-v1").name, "Claim")
        with self.assertRaises(unforged.ConflictError):
            self.nib.templates.create("claim-v1", PNG, {"a": (1, 2, 3, 4)})
        self.nib.templates.delete("claim-v1")
        self.assertEqual(self.nib.templates.list(), [])

    def test_bucket_keys(self):
        self.assertIsNone(self.nib.bucket_keys.create())
        key = self.nib.bucket_keys.create()
        self.assertTrue(key.secret)
        self.assertNotIn(key.secret, repr(key))
        listed = self.nib.bucket_keys.list()
        self.assertEqual([k.id for k in listed], [key.id])
        self.assertIsNone(listed[0].secret)
        self.nib.bucket_keys.revoke(key)
        self.assertEqual(self.nib.bucket_keys.list(), [])

    def test_settings(self):
        self.assertTrue(self.nib.settings.history().default)
        self.assertEqual(self.nib.settings.set_history("indefinite").history_retention, "indefinite")
        self.assertEqual(self.nib.settings.learning().reference_learning, "off")
        with self.assertRaises(unforged.ConflictError) as ctx:
            self.nib.settings.set_learning("confirmed_only")
        self.assertEqual(ctx.exception.code, "learning_terms_required")
        self.assertEqual(self.nib.settings.set_learning("off", max_learned=5).max_learned, 5)

    def test_webhooks(self):
        w = self.nib.webhooks.create("https://hooks.example.com/u", ["job.completed"])
        self.assertTrue(w.secret.startswith("whsec_"))
        rolled = self.nib.webhooks.roll_secret(w)
        self.assertNotEqual(rolled.secret, w.secret)
        failed = [d for d in self.nib.webhooks.deliveries(w) if not d.succeeded]
        self.nib.webhooks.redeliver(w, failed[0])
        self.assertEqual([d.status for d in self.nib.webhooks.deliveries(w.id)], ["succeeded", "failed"])
        self.assertIsNone(self.nib.webhooks.list()[0].secret)
        self.nib.webhooks.delete(w)
        self.assertEqual(self.nib.webhooks.list(), [])
        with self.assertRaises(unforged.InvalidRequestError):
            self.nib.webhooks.create("http://localhost/x", ["job.completed"])

    def test_specimen_image(self):
        self.nib.signer_match({"Jane": [PNG]}, [b"%PDF doc"])
        job = next(self.nib.checks.list())
        self.assertTrue(self.nib.checks.specimen_image(job.job_id, 0, 0).startswith(b"\x89PNG"))

    def test_keys_and_audit(self):
        keys = self.client.platform.keys
        k = keys.create("backend", ["nib:checks:create", "nib:checks:read"])
        self.assertTrue(k.key and k.key.startswith(k.display_prefix))
        self.assertNotIn(k.key, repr(k))
        keys.revoke(k)
        self.assertFalse(keys.list()[0].active)
        self.assertEqual([e.action for e in self.client.platform.audit(action="key.*")], ["key.revoke", "key.create"])
        self.assertNotIn("api_key:", repr(list(self.client.platform.audit())))

    def test_status(self):
        p = self.client.platform
        self.assertTrue(p.health())
        self.assertEqual(p.ready(), "ready")
        self.assertEqual(p.versions().model, "nib-2.5")


class NotIdempotentTest(unittest.TestCase):
    def setUp(self) -> None:
        self.server, self.url = serve()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.client = direct(Unforged(api_key="test", base_url=self.url, max_retries=3))
        self.admin = self.server.state.admin

    def posts(self, path):
        return [h for m, p, h in self.admin.seen if m == "POST" and p == path]

    def test_a_busy_key_issue_is_not_retried(self):
        self.admin.fail_next[("POST", "/keys")] = 1
        with self.assertRaises(unforged.ServerError):
            self.client.platform.keys.create("backend", ["nib:checks:read"])
        sent = self.posts("/keys")
        self.assertEqual(len(sent), 1)
        self.assertNotIn("idempotency-key", sent[0])
        self.assertEqual(self.client.platform.keys.list(), [])

    def test_a_busy_session_is_not_retried(self):
        self.admin.fail_next[("POST", "/nib/sessions")] = 1
        with self.assertRaises(unforged.ServerError):
            self.client.nib.sessions.create("cust-88")
        self.assertEqual(len(self.posts("/nib/sessions")), 1)


class RetryRulesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.api = FakeAPI()
        self.addCleanup(self.api.close)
        self.client = direct(Unforged(api_key="unf_test", base_url=self.api.url, max_retries=2))

    def test_rate_limited_key_issue_is_retried(self):
        self.api.on("POST", "/keys", (429, {"code": "rate_limited", "detail": "slow"}, {"Retry-After": "0"}),
                    (201, {"id": "key_1", "key": "unf_x"}))
        self.assertEqual(self.client.platform.keys.create("a", ["org:read"]).id, "key_1")
        self.assertEqual(len(self.api.requests), 2)

    def test_dropped_answers_are_retried_only_when_safe(self):
        http = self.client._http
        real, calls = http._send, []

        def flaky(sent):
            def send(*args, **kwargs):
                calls.append(args[1])
                if len(calls) == 1:
                    raise unforged.APIConnectionError("down", sent=sent)
                return real(*args, **kwargs)
            return send

        self.api.on("POST", "/nib/webhooks", (201, {"id": "whk_1"}))
        http._send = flaky(sent=False)
        self.client.nib.webhooks.create("https://h.example.com", ["job.completed"])
        self.assertEqual(len(calls), 2)
        calls.clear()
        http._send = flaky(sent=True)
        with self.assertRaises(unforged.APIConnectionError):
            self.client.nib.webhooks.create("https://h.example.com", ["job.completed"])
        self.assertEqual(len(calls), 1)
        calls.clear()
        self.api.on("POST", "/folio/reasons", (201, {"id": "rsn_1"}))
        self.client.folio.reasons.open("x", folder="a")
        self.assertEqual(len(calls), 2)
        self.assertIn("idempotency-key", self.api.requests[-1].headers)


class AdminWireTest(unittest.TestCase):
    def setUp(self) -> None:
        self.api = FakeAPI()
        self.addCleanup(self.api.close)
        self.client = direct(Unforged(api_key="unf_test", base_url=self.api.url))

    def test_ready_reports_unavailable_without_raising(self):
        self.api.on("GET", "/ready", (503, {"status": "degraded"}))
        self.assertEqual(self.client.platform.ready(), "degraded")
        self.assertEqual(len(self.api.requests), 1)

    def test_audit_follows_cursors(self):
        self.api.on("GET", "/audit",
                    (200, {"entries": [{"id": 2, "action": "a", "at": "t", "actor": "x"}], "next_cursor": "2"}),
                    (200, {"entries": [{"id": 1, "action": "b", "at": "t", "actor": "x"}], "next_cursor": None}))
        self.assertEqual([e.id for e in self.client.platform.audit()], [2, 1])
        self.assertIn("cursor=2", self.api.requests[1].path)

    def test_template_upload_is_multipart(self):
        self.api.on("POST", "/nib/templates", (201, {"template_id": "t1"}))
        self.client.nib.templates.create("t1", PNG, {"sig": (1, 2, 3, 4)})
        parts = self.api.requests[0].parts()
        self.assertEqual(parts["blank"][1], PNG)
        self.assertIn(b'"x": 1', parts["template"][1])

    def test_offline_nib_settings_are_online_only(self):
        fake = os.path.join(os.path.dirname(__file__), "fake_nib.py")
        nib = Unforged(mode="offline", binary=fake, licence="x.y.z").nib
        for area in ("sessions", "policies", "bucket_keys", "settings", "webhooks"):
            with self.subTest(area), self.assertRaises(unforged.NotSupportedError):
                getattr(nib, area).list()


if __name__ == "__main__":
    unittest.main()
