import hashlib
import json
import os
import tempfile
import unittest
import urllib.request

import unforged
from unforged import Unforged
from unforged._folio_storage import _NoRedirect

from .fake_api import FakeAPI
from .test_folio import direct

CHECK = {
    "id": "lck_1",
    "status": "completed",
    "created_at": "2026-12-01T09:00:00Z",
    "documents": [{"index": 0, "name": "statement.pdf", "sha256": "00", "size_bytes": 4}],
    "result": {"verdict": "AUTO_APPROVE", "probability": 0.02, "signals": [], "documents": []},
    "case": {"case_id": "lcs_1", "round": 1},
    "applicant": {"reference": "APP-1"},
}


class CatchUpTest(unittest.TestCase):
    def setUp(self) -> None:
        self.api = FakeAPI()
        self.addCleanup(self.api.close)
        self.client = direct(Unforged(api_key="test", base_url=self.api.url))

    def last(self):
        return self.api.requests[-1]

    def test_a_loupe_check_sends_what_the_applicant_declared(self):
        self.api.on("POST", "/loupe/checks", (202, {**CHECK, "status": "queued", "result": None}))
        self.api.on("GET", "/loupe/checks/lck_1", (200, CHECK))
        declared = unforged.Declared(
            yearly_income=4_200_000,
            deposit=3_000_000,
            deposit_sources=[unforged.DepositSource("gift", 1_000_000, "Mum")],
        )
        r = self.client.loupe.check([b"%PDF-1.7"], declared=declared, applicant="APP-1")
        self.assertEqual((r.check_id, r.result.approved), ("lck_1", True))
        sent = json.loads(self.api.requests[0].parts()["declared"][1])
        self.assertEqual(sent["yearly_income"], 4_200_000)
        self.assertEqual(sent["deposit_sources"][0]["kind"], "gift")

    def test_one_page_of_checks_and_its_cursor(self):
        self.api.on("GET", "/loupe/checks", (200, {"checks": [CHECK], "next_cursor": "c2"}))
        items, cursor = self.client.loupe.checks.page(limit=1)
        self.assertEqual((items[0].id, items[0].case_id, cursor), ("lck_1", "lcs_1", "c2"))
        self.assertIn("limit=1", self.last().path)

    def test_a_case_round_says_what_it_replaces(self):
        self.api.on("POST", "/loupe/cases/lcs_1/rounds", (202, CHECK))
        self.client.loupe.cases.add_round("lcs_1", [b"1", b"2"], replaces=[(1, 0), None])
        self.assertEqual(json.loads(self.last().parts()["replaces"][1]), [{"round": 1, "index": 0}, None])
        with self.assertRaises(ValueError):
            self.client.loupe.cases.add_round("lcs_1", [b"1"], replaces=[None, None])

    def test_the_fraud_network(self):
        self.api.on("PUT", "/loupe/network/settings", (200, {"mode": "share"}))
        self.assertEqual(self.client.loupe.network.set_mode("share", contact_name="Ada")["mode"], "share")
        self.assertEqual(self.last().json(), {"mode": "share", "contact_name": "Ada"})
        self.api.on("GET", "/loupe/network/alerts", (200, {"alerts": [{"id": "lna_1"}]}))
        self.assertEqual(self.client.loupe.network.alerts()[0]["id"], "lna_1")

    def test_ask_about_a_check_and_ask_a_giver(self):
        self.api.on("POST", "/loupe/checks/lck_1/ask", (200, {"answer": "The salary arrives monthly."}))
        self.assertEqual(self.client.loupe.account.ask("lck_1", "When is pay?"), "The salary arrives monthly.")
        self.api.on("POST", "/loupe/requests/lrq_1/givers", (201, {"url": "https://x"}))
        self.client.loupe.requests.ask_giver("lrq_1", "Mum", giver_email="mum@example.com", applicant_name="Ada")
        self.assertEqual(self.last().json()["giver_name"], "Mum")

    def test_offline_loupe_says_what_is_online_only(self):
        c = Unforged(mode="offline", local_url=self.api.url)
        with self.assertRaises(unforged.NotSupportedError):
            c.loupe.network.alerts()
        with self.assertRaises(unforged.NotSupportedError):
            c.loupe.overview()

    def test_a_large_file_goes_up_in_parts(self):
        data = b"abcdefghij"
        self.api.on(
            "POST",
            "/folio/uploads",
            (201, {"id": "fup_1", "state": "uploading", "size": 10, "part_size": 6, "part_count": 2}),
        )
        put_url = self.api.url + "/storage/part"
        self.api.on("POST", "/folio/uploads/fup_1/parts", (200, {"parts": [{"url": put_url, "headers": {"x-a": "1"}}]}))
        self.api.on("PUT", "/storage/part", (200, None))
        self.api.on(
            "POST",
            "/folio/uploads/fup_1/complete",
            (200, {"id": "fup_1", "state": "filed", "size": 10, "part_size": 6, "part_count": 2, "record_id": "rec_1"}),
        )
        uploads = self.client.folio.uploads
        uploads._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "big.bin")
            with open(path, "wb") as fh:
                fh.write(data)
            receipt = uploads.file(path, folder="Matters/1")
        self.assertEqual(receipt.record_id, "rec_1")
        self.assertEqual(receipt.sha256, hashlib.sha256(data).hexdigest())
        puts = [r for r in self.api.requests if r.method == "PUT"]
        self.assertEqual([p.body for p in puts], [b"abcdef", b"ghij"])
        self.assertEqual(puts[0].headers["x-a"], "1")
        self.assertNotIn("authorization", puts[0].headers)

    def test_folio_links_pins_and_folders(self):
        self.api.on(
            "POST",
            "/folio/records/rec_1/link",
            (201, {"id": "lnk_1", "record_id": "rec_1", "url": "https://x", "expires_at_ms": 1}),
        )
        link = self.client.folio.records.link("rec_1", seconds=60, reason_code="client_request")
        self.assertEqual(link.url, "https://x")
        self.assertEqual(self.last().headers["unforged-reason-code"], "client_request")
        with self.assertRaises(ValueError):
            self.client.folio.pins.pin("matter", "M-1", reason_code="")
        self.api.on("POST", "/folio/folders/protect", (200, {"protected": True}))
        self.assertTrue(self.client.folio.folders.protect("Matters/1", reason_code="litigation")["protected"])

    def test_sig_drafts_counts_and_return_settings(self):
        self.api.on("GET", "/sig/counts", (200, {"draft": 2, "sent": 1}))
        self.assertEqual(self.client.sig.counts()["draft"], 2)
        self.api.on("PUT", "/sig/settings/return", (200, {"default_url": None, "origins": []}))
        self.client.sig.set_return_settings(default_url=None)
        self.assertEqual(self.last().json(), {"default_url": None, "origins": []})

    def test_nib_match_images(self):
        self.api.on("GET", "/nib/checks/job_1/items/0/specimen-pages/2/image", (200, b"\x89PNG"))
        self.assertEqual(self.client.nib.checks.specimen_page_image("job_1", 0, 2), b"\x89PNG")

    def test_webhooks_for_each_product(self):
        self.api.on("POST", "/folio/webhooks/whk_1/test", (202, {"queued": True}))
        self.assertTrue(self.client.folio.webhooks.test("whk_1")["queued"])
        self.api.on("GET", "/sig/webhooks", (200, {"webhooks": []}))
        self.assertEqual(self.client.sig.webhooks.list(), [])

    def test_developer_licence_and_release_packs(self):
        self.api.on("GET", "/licensing/releases/2.8.0/packs/linux-x86_64", (200, {"files": []}))
        self.assertEqual(self.client.licensing.release_pack("2.8.0", "linux-x86_64"), {"files": []})
        self.api.on("POST", "/licensing/developer", (201, {"id": "lic_1", "status": "active", "token": "t"}))
        self.assertEqual(self.client.licensing.take_developer().token, "t")


if __name__ == "__main__":
    unittest.main()
