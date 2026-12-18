import json
import os
import tempfile
import unittest
import warnings

import unforged
from unforged import Unforged

HERE = os.path.dirname(os.path.abspath(__file__))
FAKE = os.path.join(HERE, "fake_nib.py")
os.chmod(FAKE, 0o755)
PNG = b"\x89PNG\r\n\x1a\nfake"


class OfflineTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.log = os.path.join(self.tmp.name, "argv.log")
        os.environ["FAKE_NIB_LOG"] = self.log
        os.environ.pop("FAKE_NIB_EXIT", None)
        self.addCleanup(os.environ.pop, "FAKE_NIB_LOG", None)
        self.addCleanup(os.environ.pop, "FAKE_NIB_EXIT", None)
        self.client = Unforged.offline(binary=FAKE, licence="nib.lic", templates=["form.json"])

    def file(self, name: str, data: bytes = PNG) -> str:
        p = os.path.join(self.tmp.name, name)
        with open(p, "wb") as fh:
            fh.write(data)
        return p

    def argv(self) -> list:
        with open(self.log) as fh:
            return [json.loads(line) for line in fh]

    def test_verify_runs_the_binary_and_reads_its_answer(self):
        q, r1, r2 = self.file("q.png"), self.file("r1.png"), self.file("r2.png")
        v = self.client.nib.verify(q, references=[r1, r2], target={"page": 2, "bbox": [1, 2, 3, 4]}, template_id="claim")
        self.assertEqual(v.decision, "APPROVE")
        self.assertTrue(v.approved)
        self.assertEqual((v.model, v.policy, v.licensed_to, v.trial), ("nib-2.5", "assist@1", "Test Customer Ltd", True))
        sig = v.best_match
        self.assertEqual(sig.box, (10, 20, 300, 90))
        self.assertEqual([s.ref for s in sig.per_reference], [r1, r2])
        self.assertEqual(
            self.argv()[0],
            ["--license-file", "nib.lic", "verify", q, "--ref", r1, "--ref", r2,
             "--target", "2:1,2,3,4", "--template", "form.json", "--template-id", "claim"],
        )

    def refs_of(self, argv: list) -> list:
        return [a for i, a in enumerate(argv) if i and argv[i - 1] == "--ref"]

    def test_the_same_code_runs_online_and_offline(self):
        card = self.file("card.png")
        asked = []

        def lookup(subject):
            asked.append(subject)
            return [card, b"%PDF-1.7 form"]

        c = Unforged.offline(binary=FAKE, reference_source=lookup)
        v = c.nib.verify(self.file("app.png"), subject="cust-88", reference="APP-1", metadata={"b": "x"})
        self.assertEqual(asked, ["cust-88"])
        self.assertEqual((v.subject_reference, v.reference, v.metadata), ("cust-88", "APP-1", {"b": "x"}))
        refs = self.refs_of(self.argv()[0])
        self.assertEqual(refs[0], card)
        self.assertTrue(refs[1].endswith("reference-2.pdf"))

    def test_reference_sources(self):
        alice = os.path.join(self.tmp.name, "people", "alice")
        os.makedirs(alice)
        for n in ("b.png", "a.png", ".hidden"):
            self.file(os.path.join("people", "alice", n))
        os.makedirs(os.path.join(alice, "sub"))
        expect = [os.path.join(alice, "a.png"), os.path.join(alice, "b.png")]
        folder = os.path.join(self.tmp.name, "people", "{subject}")
        for source in (folder, {"alice": alice}, {"alice": expect}, lambda s: alice):
            open(self.log, "w").close()
            Unforged.offline(binary=FAKE, reference_source=source).nib.verify(self.file("q.png"), subject="alice")
            self.assertEqual(self.refs_of(self.argv()[0]), expect)
        for source in (folder, {"alice": alice}, lambda s: []):
            with self.assertRaises(unforged.NotFoundError):
                Unforged.offline(binary=FAKE, reference_source=source).nib.verify(self.file("q.png"), subject="bob")
        with self.assertRaises(ValueError):
            Unforged.offline(binary=FAKE, reference_source=folder).nib.verify(self.file("q.png"), subject="../alice")

    def test_a_folder_of_references(self):
        os.makedirs(os.path.join(self.tmp.name, "refs"))
        r = [self.file(os.path.join("refs", n)) for n in ("1.png", "2.png")]
        self.client.nib.verify(self.file("q.png"), references=os.path.join(self.tmp.name, "refs"))
        self.assertEqual(self.refs_of(self.argv()[0]), r)

    def test_the_sdk_never_stores_references(self):
        with self.assertRaises(unforged.NotSupportedError):
            self.client.nib.enrol("cust-88", [PNG])
        with self.assertRaises(unforged.NotSupportedError):
            self.client.nib.subjects.list()
        with self.assertRaises(unforged.NotSupportedError):
            self.client.nib.verify(self.file("q.png"), subject="cust-88")
        with self.assertRaises(unforged.NotFoundError):
            self.client.nib.verify(self.file("q.png"), references=[])

    def test_bytes_go_to_a_private_temporary_file_that_is_removed(self):
        seen = {}
        os.environ["FAKE_NIB_STAT"] = "1"
        self.addCleanup(os.environ.pop, "FAKE_NIB_STAT", None)
        scratch = os.path.join(self.tmp.name, "scratch")
        os.makedirs(scratch)
        c = Unforged.offline(binary=FAKE, temp_dir=scratch)
        with open(self.file("r.png"), "rb") as fh:
            c.nib.verify(b"%PDF-1.7", references=[fh])
        argv = self.argv()[0]
        q = argv[1]
        self.assertTrue(q.startswith(scratch) and q.endswith("questioned.pdf"))
        with open(self.log + ".stat") as fh:
            seen = json.load(fh)
        self.assertEqual(seen[q], [0o700, 0o600])
        self.assertFalse(os.path.exists(q))
        self.assertEqual(os.listdir(scratch), [])

    def test_policy_dict_and_auto_approve(self):
        c = Unforged.offline(binary=FAKE, auto_approve=True)
        c.nib.verify(self.file("q.png"), references=[self.file("r.png")], policy={"name": "strict"})
        argv = self.argv()[0]
        self.assertIn("--policy", argv)
        self.assertIn("--auto-approve", argv)

    def test_save_crops(self):
        out = os.path.join(self.tmp.name, "crops")
        v = self.client.nib.verify(self.file("q.png"), references=[self.file("r.png")], save_crops=out)
        self.assertEqual(v.signatures[0].crop, os.path.join(out, "q-1.png"))

    def test_exit_codes_become_errors(self):
        for code, cls in [(3, unforged.LicenceError), (4, unforged.NotLicensedError), (1, unforged.CheckFailedError), (2, unforged.OfflineError)]:
            os.environ["FAKE_NIB_EXIT"] = str(code)
            with self.assertRaises(cls):
                self.client.nib.verify(self.file("q.png"), references=[self.file("r.png")])
        os.environ["FAKE_NIB_EXIT"] = "1"
        with self.assertRaises(unforged.CheckFailedError) as e:
            self.client.nib.verify(self.file("q.png"), references=[self.file("r.png")])
        self.assertEqual(e.exception.detail, "reading q.png: No such file or directory")

    def test_urls_and_hosted_only_calls_say_so(self):
        with self.assertRaises(unforged.NotSupportedError):
            self.client.nib.verify("https://files.example.com/a.pdf", references=[self.file("r.png")])
        with self.assertRaises(unforged.NotSupportedError):
            self.client.nib.usage()
        with self.assertRaises(unforged.NotSupportedError):
            self.client.nib.checks.list()
        with self.assertRaises(unforged.NotSupportedError):
            self.client.nib.signer_match({"a": [PNG]}, [PNG])

    def test_licence(self):
        with warnings.catch_warnings(record=True) as w:
            warnings.simplefilter("always")
            lic = self.client.nib.licence()
        self.assertEqual(lic.customer, "Test Customer Ltd")
        self.assertTrue(lic.trial)
        self.assertEqual(lic.id, "lic_01E2E")
        self.assertEqual(lic.commands, ["verify", "extract"])
        self.assertEqual((lic.term_start, lic.term_end, lic.stops), ("2026-10-01", "2027-09-30", "2027-10-01"))
        self.assertEqual(self.argv()[0], ["--license-file", "nib.lic", "licence", "--json"])
        self.assertEqual([str(x.message) for x in w if x.category is unforged.LicenceNotice], ["Your trial ends on 30 Sep 2027."])

    def test_extract_signatures(self):
        out = os.path.join(self.tmp.name, "out")
        found = self.client.nib.extract_signatures([self.file("a.pdf", b"%PDF")], out)
        self.assertEqual(found[0].status, "ok")
        self.assertEqual(found[0].signatures[0].box, (5, 6, 7, 8))
        self.assertTrue(os.path.isfile(found[0].signatures[0].crop))

    def test_the_licence_can_come_from_the_environment(self):
        token = "eyJhbGciOiJFUzI1NiJ9.eyJjdXN0b21lciI6IkFjbWUifQ.c2lnbmF0dXJl"
        from unittest import mock

        def run(**env):
            with mock.patch.dict(os.environ, env):
                for k in ("UNFORGED_LICENSE", "UNFORGED_LICENSE_FILE"):
                    if k not in env:
                        os.environ.pop(k, None)
                Unforged.offline(binary=FAKE).nib.licence()
            with open(self.log + ".licence") as fh:
                return self.argv()[-1][:2], fh.read()

        self.assertEqual(run(UNFORGED_LICENSE=token + "\n"), (["licence", "--json"], token))
        self.assertEqual(run(UNFORGED_LICENSE_FILE="/etc/nib.lic"), (["--license-file", "/etc/nib.lic"], ""))
        with mock.patch.dict(os.environ, {}):
            os.environ.pop("UNFORGED_LICENSE", None)
            Unforged.offline(binary=FAKE, licence=token).nib.licence()
        self.assertNotIn(token, json.dumps(self.argv()[-1]))
        with open(self.log + ".licence") as fh:
            self.assertEqual(fh.read(), token)

    def test_missing_binary(self):
        from unittest import mock

        with mock.patch.dict(os.environ, {}, clear=False), mock.patch("shutil.which", return_value=None):
            os.environ.pop("UNFORGED_NIB_BINARY", None)
            with self.assertRaises(unforged.OfflineError):
                Unforged.offline().nib.licence()
        c = Unforged.offline(binary=os.path.join(self.tmp.name, "nope"))
        with self.assertRaises(unforged.OfflineError):
            c.nib.licence()

    def test_mode_from_the_environment(self):
        os.environ.update(UNFORGED_MODE="offline", UNFORGED_NIB_BINARY=FAKE)
        try:
            self.assertEqual(Unforged().mode, "offline")
        finally:
            os.environ.pop("UNFORGED_MODE")
            os.environ.pop("UNFORGED_NIB_BINARY")


@unittest.skipUnless(os.environ.get("UNFORGED_TEST_BINARY"), "set UNFORGED_TEST_BINARY and UNFORGED_TEST_LICENCE")
class RealBinaryTest(unittest.TestCase):
    """Against a real unforged-nib."""

    FILES = os.environ.get("UNFORGED_TEST_FILES", "")

    def setUp(self) -> None:
        self.client = Unforged.offline(
            binary=os.environ["UNFORGED_TEST_BINARY"], licence=os.environ.get("UNFORGED_TEST_LICENCE")
        )

    def test_licence(self):
        lic = self.client.nib.licence()
        self.assertTrue(lic.customer)
        self.assertIn("verify", lic.commands)

    def needs_files(self) -> None:
        if not os.path.isdir(self.FILES):
            self.skipTest("set UNFORGED_TEST_FILES to the test kit's files/ folder")

    def test_extract_signatures(self):
        self.needs_files()
        with tempfile.TemporaryDirectory() as out:
            docs = os.path.join(self.FILES, "documents")
            found = self.client.nib.extract_signatures(
                [os.path.join(docs, "two-signers.pdf"), os.path.join(docs, "fax-2-pages.tif")], out
            )
            self.assertEqual([len(f.signatures) for f in found], [2, 2])
            self.assertTrue(all(os.path.isfile(s.crop) for f in found for s in f.signatures))

    def test_verify_against_the_cases(self):
        self.needs_files()
        try:
            v = self.client.nib.verify(
                os.path.join(self.FILES, "genuine", "everyday-1.png"),
                references=[os.path.join(self.FILES, "references", f"alice-{i}.png") for i in (1, 2, 3)],
            )
        except unforged.CheckFailedError as e:
            if "without its engine" in e.detail:
                self.skipTest("this build has no model")
            raise
        self.assertEqual(v.decision, "APPROVE")
        self.assertEqual(len(v.best_match.per_reference), 3)

    def test_licence_from_the_environment(self):
        with open(os.environ["UNFORGED_TEST_LICENCE"]) as fh:
            token = fh.read()
        from unittest import mock

        with mock.patch.dict(os.environ, {"UNFORGED_LICENSE": token}):
            c = Unforged.offline(binary=os.environ["UNFORGED_TEST_BINARY"])
            self.assertTrue(c.nib.licence().customer)

    def test_bad_licence(self):
        with tempfile.NamedTemporaryFile("w", suffix=".lic", delete=False) as fh:
            fh.write("garbage")
        try:
            c = Unforged.offline(binary=os.environ["UNFORGED_TEST_BINARY"], licence=fh.name)
            with self.assertRaises(unforged.LicenceError):
                c.nib.licence()
        finally:
            os.unlink(fh.name)


if __name__ == "__main__":
    unittest.main()
