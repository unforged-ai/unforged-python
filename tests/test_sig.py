import json
import os
import unittest

import unforged
from unforged import Unforged

from .fake_api import FakeAPI
from .test_folio import direct

PDF = b"%PDF-1.7\nlease"

PACKAGE = {
    "id": "pkg_1",
    "title": "Lease",
    "status": "sent",
    "expires_at": "2026-11-14T00:00:00Z",
    "created_at": "2026-10-14T12:00:00Z",
    "documents": [{"id": "sdc_1", "name": "lease.pdf", "content_type": "application/pdf", "bytes": 14, "sha256": "ab"}],
    "signers": [
        {"id": "sgr_1", "name": "Ada", "email": "ada@example.com", "order": 0, "status": "signed",
         "nib": {"outcome": "matched", "tries": 1, "decision": "APPROVE"}},
        {"id": "sgr_2", "name": "Tom", "email": "tom@example.com", "order": 1, "status": "sent"},
    ],
    "fields": [],
    "events": [{"id": "sgv_1", "kind": "created", "at": "2026-10-14T12:00:00Z"}],
}


class SigTest(unittest.TestCase):
    def setUp(self) -> None:
        self.api = FakeAPI()
        self.addCleanup(self.api.close)
        self.sig = direct(Unforged(api_key="test", base_url=self.api.url)).sig

    def test_create_package_sends_documents_and_signers(self):
        self.api.on("POST", "/sig/packages", (201, PACKAGE))
        p = self.sig.create_package(
            [("lease.pdf", PDF)],
            [{"name": "Ada", "email": "ada@example.com", "nib_reference": "cust-88"}],
            title="Lease",
            require_camera=True,
            idempotency_key="lease-1",
        )
        self.assertEqual((p.id, p.status, p.signers[0].nib.outcome), ("pkg_1", "sent", "matched"))
        self.assertTrue(p.signers[0].signed)
        req = self.api.requests[-1]
        self.assertEqual(req.headers["idempotency-key"], "lease-1")
        parts = req.parts()
        self.assertEqual(parts["file"], ("lease.pdf", PDF))
        body = json.loads(parts["package"][1])
        self.assertEqual(body["signers"][0]["nib_reference"], "cust-88")
        self.assertTrue(body["require_camera"] and body["send"])
        self.assertNotIn("message", body)

    def test_create_package_refuses_what_cant_be_sent(self):
        with self.assertRaises(ValueError):
            self.sig.create_package([], [{"name": "Ada", "email": "a@example.com"}])
        with self.assertRaises(ValueError):
            self.sig.create_package([PDF], [{"name": "Ada", "email": "a@example.com"}])
        with self.assertRaises(ValueError):
            self.sig.create_package([("a.pdf", PDF)], [{"name": "Ada"}])
        with self.assertRaises(ValueError):
            self.sig.create_package([unforged.Url("https://example.com/a.pdf")], [{"name": "A", "email": "a@x"}])

    def test_list_packages_follows_the_cursor(self):
        page1 = {"packages": [{"id": "pkg_1", "title": "A", "status": "sent", "signers": 2, "signed": 1,
                               "expires_at": "", "created_at": ""}], "next_cursor": "c2"}
        page2 = {"packages": [{"id": "pkg_2", "title": "B", "status": "completed", "signers": 1, "signed": 1,
                               "expires_at": "", "created_at": ""}], "next_cursor": None}
        self.api.on("GET", "/sig/packages", (200, page1), (200, page2))
        got = list(self.sig.list_packages(status="sent"))
        self.assertEqual([p.id for p in got], ["pkg_1", "pkg_2"])
        self.assertIn("cursor=c2", self.api.requests[-1].path)

    def test_package_actions(self):
        self.api.on("GET", "/sig/packages/pkg_1", (200, PACKAGE))
        self.api.on("POST", "/sig/packages/pkg_1/send", (200, PACKAGE))
        self.api.on("POST", "/sig/packages/pkg_1/remind", (200, PACKAGE))
        self.api.on("POST", "/sig/packages/pkg_1/void", (200, {**PACKAGE, "status": "voided", "void_reason": "Wrong lease"}))
        self.api.on("PUT", "/sig/packages/pkg_1/fields", (200, PACKAGE))
        self.api.on("PATCH", "/sig/packages/pkg_1/signers/sgr_2", (200, PACKAGE))
        p = self.sig.get_package("pkg_1")
        self.assertEqual(p.events[0].kind, "created")
        self.sig.send_package(p)
        self.sig.remind(p)
        self.sig.set_fields(p, [{"kind": "signature", "page": 1, "x": 0.1, "y": 0.8, "width": 0.3, "height": 0.05}])
        self.assertEqual(self.api.requests[-1].json()["fields"][0]["kind"], "signature")
        self.sig.correct_signer(p, "sgr_2", email="tom@example.org")
        self.assertEqual(self.api.requests[-1].json(), {"email": "tom@example.org"})
        with self.assertRaises(ValueError):
            self.sig.correct_signer(p, "sgr_2")
        v = self.sig.void_package(p, reason="Wrong lease")
        self.assertEqual((v.status, self.api.requests[-1].json()), ("voided", {"reason": "Wrong lease"}))

    def test_downloads_and_copy_check(self):
        self.api.on("GET", "/sig/packages/pkg_1/documents/sdc_1/signed", (200, b"%PDF signed"))
        self.api.on("GET", "/sig/packages/pkg_1/certificate", (200, b"%PDF certificate"))
        self.api.on("POST", "/sig/check", (200, {"intact": True, "sha256": "cd", "sealed_by": "Unforged"}))
        self.assertEqual(self.sig.download_signed("pkg_1", "sdc_1"), b"%PDF signed")
        self.assertEqual(self.sig.download_certificate("pkg_1"), b"%PDF certificate")
        check = self.sig.check_copy(b"%PDF signed")
        self.assertTrue(check.intact)
        self.assertEqual(self.api.requests[-1].headers["content-type"], "application/pdf")

    def test_settings_keep_what_you_leave_out(self):
        now = {"file_to_folio": True, "check_with_nib": False, "folio_folder": "Signed", "folio_class": "contracts",
               "folio_sender_chooses": False, "updated_at": None}
        self.api.on("GET", "/sig/settings", (200, now))
        self.api.on("PUT", "/sig/settings", lambda r: (200, {**now, **r.json()}))
        s = self.sig.set_settings(check_with_nib=True)
        self.assertTrue(s.check_with_nib and s.file_to_folio)
        self.assertEqual(self.api.requests[-1].json()["folio_class"], "contracts")

    def test_usage_and_webhooks(self):
        self.api.on("GET", "/sig/usage", (200, {"period_start": "2026-10-01", "period_end": "2026-11-01",
                                               "packages_sent": 3, "packages_completed": 2, "documents_signed": 4,
                                               "unit_price": "0.65", "estimated_charge": "2.60", "currency": "gbp",
                                               "pricing": "list"}))
        self.assertEqual(self.sig.usage("2026-10").documents_signed, 4)
        self.assertIn("period=2026-10", self.api.requests[-1].path)
        self.api.on("POST", "/sig/webhooks", (201, {"id": "wh_1", "url": "https://x.example/h", "events": ["sig.package.completed"],
                                                   "created_at": "", "secret": "whsec_1"}))
        self.api.on("GET", "/sig/webhooks", (200, {"webhooks": [{"id": "wh_1", "url": "https://x.example/h", "events": [], "created_at": ""}]}))
        self.api.on("DELETE", "/sig/webhooks/wh_1", (204, None))
        w = self.sig.webhooks.create("https://x.example/h", ["sig.package.completed"])
        self.assertNotIn("idempotency-key", self.api.requests[-1].headers)
        self.assertEqual([x.id for x in self.sig.webhooks.list()], ["wh_1"])
        self.sig.webhooks.delete(w)

    def test_offline_has_no_sig(self):
        with self.assertRaises(unforged.NotSupportedError):
            Unforged(mode="offline", binary=os.path.join(os.path.dirname(__file__), "fake_nib.py"), licence="x.y.z").sig
