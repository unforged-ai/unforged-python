import os
import subprocess
import sys
import tempfile
import unittest

from unforged import Unforged

from .fake_licence_server import ISSUE_AND_LIST, write_server
from .stand_in_api import serve

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
EXAMPLES = os.path.join(ROOT, "examples")
FAKE = os.path.join(HERE, "fake_nib.py")
os.chmod(FAKE, 0o755)

PNG = b"\x89PNG\r\n\x1a\nsample"
PDF = b"%PDF-1.7 sample"

FILES = {
    "application.pdf": PDF,
    "forged-application.pdf": PDF,
    "card.png": PNG,
    "signature-card.png": PNG,
    "passport.pdf": PDF,
    "claim-form.pdf": PDF,
    "jane-driving-licence.jpg": b"\xff\xd8sample",
    "jane-capture-form.pdf": PDF,
    "sam-passport.pdf": PDF,
    "contract.pdf": PDF,
    "transfer.pdf": PDF,
    "documents/letter.pdf": PDF,
    "documents/forged-letter.pdf": PDF,
    "documents/blank-page.pdf": PDF,
    "references/cust-88/card.png": PNG,
    "references/cust-88/passport.pdf": PDF,
    "blank-claim-form.png": PNG,
    "statement.pdf": PDF,
    "payslip.pdf": PDF,
    "edited-statement.pdf": b"%PDF-1.7 edited",
    "batch.csv": b"file,subject,reference\napplication.pdf,cust-88,APP-1\nforged-application.pdf,cust-88,APP-2\n",
}

ONLINE = [
    ("online/01_quickstart.py", ["cust-99", "signature-card.png", "application.pdf"], "application.pdf: APPROVE"),
    ("online/02_reference_files_per_check.py", ["application.pdf", "card.png", "passport.pdf"], "card.png: 0.94"),
    ("online/03_forms_and_targets.py", ["claim-form.pdf", "cust-88"], "page 2 region: APPROVE"),
    ("online/04_files_from_urls.py", ["https://files.example.com/app-1041.pdf", "cust-88"], "APPROVE"),
    ("online/05_bytes_and_streams.py", ["application.pdf", "card.png"], "from a stream: APPROVE"),
    ("online/06_batch.py", ["batch.csv"], "'FAILED': 1"),
    ("online/08_confirm_and_learning.py", ["application.pdf", "cust-88"], "learning queued"),
    ("online/09_history_and_usage.py", [], "billable"),
    ("online/10_manage_subjects.py", ["cust-88"], "cust-88: 2 references"),
    ("online/11_signer_match.py", [], "Jane Okafor"),
    ("online/12_webhook_receiver.py", ["--self-test"], "job inv-2291 finished"),
    ("online/13_handling_errors.py", ["application.pdf", "nobody"], "nobody has no references yet"),
    ("online/14_regions_versions_child_orgs.py", [], "Unforged(mode='hosted'"),
    ("online/15_save_signature_crops.py", ["application.pdf", "cust-88", "crops"], "saved to crops"),
    ("both/30_same_code_both_modes.py", ["application.pdf", "card.png"], "APPROVE (hosted"),
    ("both/32_upload_endpoint.py", ["--self-test", "application.pdf", "cust-88"], '"decision": "APPROVE"'),
    ("both/33_folder_to_csv_report.py", ["documents", "card.png", "report.csv"], "wrote report.csv"),
    ("both/34_route_by_decision.py", ["forged-application.pdf", "cust-88"], "FAILED: stop and investigate"),
    ("both/35_give_licence.py", ["Leeds branch", "leeds.lic", "14", "nib"], "Leeds branch can use it from"),
    ("loupe/70_loupe_quickstart.py", ["statement.pdf"], "approved"),
    ("loupe/70_loupe_quickstart.py", ["edited-statement.pdf"], "REJECT: look at it"),
    ("loupe/71_loupe_what_they_told_you.py", ["statement.pdf", "payslip.pdf"], "AUTO_APPROVE"),
    ("loupe/72_loupe_review_queue.py", [], "marked as fraud"),
    ("loupe/73_loupe_cases.py", ["edited-statement.pdf", "statement.pdf"], "decided after 2 rounds"),
    ("loupe/74_loupe_upload_link.py", ["maya@example.com"], "sent https://"),
]
HOSTED_ONLY = [
    ("folio/40_folio_quickstart.py", ["contract.pdf", "clients/okafor"], "read back intact"),
    ("folio/41_folio_classes_and_folders.py", ["contract.pdf"], "is in matter M-1042"),
    ("folio/42_folio_file_a_checked_document.py", ["application.pdf", "cust-88"], "with its check result (APPROVE)"),
    ("folio/43_folio_list_and_search.py", ["clients", "notice period"], "name match: clients/notice.txt"),
    ("folio/44_folio_legal_hold.py", ["clients/okafor"], "active holds now: 0"),
    ("folio/45_folio_retention_and_early_delete.py", [], "the copy is deleted (done)"),
    ("folio/46_folio_ledger_and_custody.py", ["contract.pdf"], "checked again just now: ok"),
    ("folio/47_folio_erasure.py", ["jane-okafor"], "erased 1, kept 1"),
    ("folio/48_folio_queued_filing.py", ["documents", "import/2026-10"], "letter.pdf: filed"),
    ("folio/49_folio_reasons.py", ["hr/confidential"], "read 15 bytes with a one-off reason"),
    ("folio/50_folio_needs_attention.py", [], "requests waiting for you"),
    ("folio/51_folio_webhooks.py", ["https://hooks.example.com/folio"], "0 folio endpoints left"),
    ("account/60_sessions_for_your_app.py", ["cust-88"], "revoked"),
    ("account/61_policies.py", ["application.pdf", "cust-88"], "under strict: APPROVE"),
    ("account/62_form_templates.py", ["blank-claim-form.png", "claim-form.pdf", "cust-88"], "0 templates left"),
    ("account/63_webhook_endpoints.py", ["https://hooks.example.com/unforged"], "sent again"),
    ("account/64_history_and_learning_settings.py", ["30"], "needs the terms accepted"),
    ("account/65_bucket_keys.py", [], "revoked STANDIN"),
    ("account/66_api_keys_and_audit.py", [], "key.revoke"),
    ("account/67_api_status.py", [], "model nib-2.5"),
]
OFFLINE = [
    ("offline/20_offline_quickstart.py", [FAKE, "application.pdf", "card.png", "passport.pdf"], "trial"),
    ("offline/21_offline_references_from_your_database.py", [FAKE, "application.pdf", "cust-88"], "APPROVE"),
    ("offline/22_offline_references_from_a_folder.py", [FAKE, "application.pdf", "cust-88", "references"], "APPROVE\nAPPROVE"),
    ("offline/23_offline_extract_signatures.py", [FAKE, "out", "contract.pdf", "transfer.pdf"], "1 signatures over 1 pages"),
    ("offline/24_offline_licence.py", [FAKE], "notice: Your trial ends"),
    ("offline/25_offline_policy.py", [FAKE, "application.pdf", "card.png"], "APPROVE"),
    ("offline/26_offline_private_temp_files.py", [FAKE, "application.pdf", "card.png", "scratch"], "holds []"),
    ("both/30_same_code_both_modes.py", ["application.pdf", "card.png"], "APPROVE (offline"),
    ("both/31_fall_back_to_offline.py", ["application.pdf", "card.png"], "APPROVE offline"),
    ("both/33_folder_to_csv_report.py", ["documents", "card.png", "report.csv"], "wrote report.csv"),
    ("both/35_give_licence.py", ["Leeds branch", "leeds.lic", "14", "nib"], "Leeds branch can use it from"),
]


class ExamplesTest(unittest.TestCase):
    def run_example(self, path, args, env):
        with tempfile.TemporaryDirectory() as cwd:
            for name, data in FILES.items():
                os.makedirs(os.path.join(cwd, os.path.dirname(name)), exist_ok=True)
                with open(os.path.join(cwd, name), "wb") as fh:
                    fh.write(data)
            full_env = {
                k: v for k, v in os.environ.items() if not k.startswith("UNFORGED_")
            }
            full_env.update(env, PYTHONPATH=os.path.join(ROOT, "src"), PYTHONDONTWRITEBYTECODE="1",
                            NO_PROXY="127.0.0.1,localhost", no_proxy="127.0.0.1,localhost")
            p = subprocess.run([sys.executable, os.path.join(EXAMPLES, path), *args], cwd=cwd,
                               env=full_env, capture_output=True, text=True, timeout=60)
            return p

    def check(self, path, args, expect, env):
        with self.subTest(path, mode=env.get("UNFORGED_MODE", "hosted")):
            p = self.run_example(path, args, env)
            self.assertEqual(p.returncode, 0, p.stderr + p.stdout)
            self.assertIn(expect, p.stdout, p.stdout)

    def test_online_examples(self):
        for path, args, expect in ONLINE:
            server, url = serve()
            try:
                client = Unforged(api_key="test", base_url=url)
                client.nib.enrol("cust-88", {"card": PNG, "passport": PDF})
                client.loupe.checks.create([b"%PDF-1.7 edited"])
                self.check(path, args, expect, {"UNFORGED_BASE_URL": url, "UNFORGED_API_KEY": "test"})
            finally:
                server.shutdown()
                server.server_close()

    def test_folio_and_account_examples(self):
        for path, args, expect in HOSTED_ONLY:
            server, url = serve()
            try:
                client = Unforged(api_key="test", base_url=url)
                client.nib.enrol("cust-88", {"card": PNG, "passport": PDF})
                client.folio.records.file(b"Six months' notice period applies", name="notice.txt", folder="clients")
                self.check(path, args, expect, {"UNFORGED_BASE_URL": url, "UNFORGED_API_KEY": "test",
                                                "UNFORGED_APPROVER_API_KEY": "test-colleague"})
            finally:
                server.shutdown()
                server.server_close()

    def test_submit_now_collect_later(self):
        server, url = serve()
        env = {"UNFORGED_BASE_URL": url, "UNFORGED_API_KEY": "test"}
        try:
            Unforged(api_key="test", base_url=url).nib.enrol("cust-88", [PNG])
            p = self.run_example("online/07_submit_now_collect_later.py", ["submit", "application.pdf", "contract.pdf"], env)
            self.assertEqual(p.returncode, 0, p.stderr)
            job = p.stdout.strip()
            p = self.run_example("online/07_submit_now_collect_later.py", ["collect", job], env)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(p.stdout.split(), ["0", "APPROVE", "1", "APPROVE"])
        finally:
            server.shutdown()
            server.server_close()

    def test_offline_examples(self):
        env = {
            "UNFORGED_MODE": "offline",
            "UNFORGED_NIB_BINARY": FAKE,
            "UNFORGED_LICENSE": "eyJhbGciOiJFUzI1NiJ9.eyJjdXN0b21lciI6IkFjbWUifQ.c2lnbmF0dXJl",
            "UNFORGED_BASE_URL": "http://127.0.0.1:9",
            "UNFORGED_API_KEY": "test",
        }
        with tempfile.TemporaryDirectory() as folder:
            env["UNFORGED_LICENCE_SERVER_BINARY"] = write_server(folder, ISSUE_AND_LIST)
            for path, args, expect in OFFLINE:
                run_env = dict(env)
                if path.startswith("both/31"):
                    run_env.pop("UNFORGED_MODE")
                self.check(path, args, expect, run_env)

    def test_every_example_is_run(self):
        listed = {p for p, _, _ in ONLINE + OFFLINE + HOSTED_ONLY} | {"online/07_submit_now_collect_later.py"}
        on_disk = {
            os.path.join(d, f)
            for d in os.listdir(EXAMPLES) if os.path.isdir(os.path.join(EXAMPLES, d))
            for f in os.listdir(os.path.join(EXAMPLES, d)) if f.endswith(".py")
        }
        self.assertEqual(on_disk - listed, set())


if __name__ == "__main__":
    unittest.main()
