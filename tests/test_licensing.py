"""Licences online against a stand-in API, and offline against a stand-in licence server."""

import json
import os
import shutil
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest import mock

import unforged
from unforged import Unforged
from unforged._licensing import NO_REVOKING

from .fake_api import FakeAPI
from .fake_licence_server import answer, write_server

TOKEN = "eyJhbGciOiJFUzI1NiJ9.eyJzdWIiOiJhY21lIn0.c2lnbmF0dXJl"


def main_licence(**over):
    return {
        "id": "lic_main", "kind": "licence", "issued_to": "Acme Bank", "issued_by": "Unforged",
        "issued_on": "2026-01-01", "valid_from": "2026-01-01", "valid_until": "2026-12-31",
        "works_until": "2027-01-14", "includes": ["verify", "extract", "loupe"], "licence_server": True,
        "short_lived": {"at_once": 10, "longest_days": 14, "includes": ["verify", "extract"],
                        "until": "2026-12-31", "counted": 2},
        **over,
    }


def given(start, until, includes, **over):
    return {
        "id": "sll_1", "for": "Leeds branch", "includes": includes, "valid_from": start, "valid_until": until,
        "status": "scheduled", "counts": True, "created_at": "2026-11-04T10:00:00Z", "token": TOKEN, **over,
    }


class OnlineTest(unittest.TestCase):
    def setUp(self) -> None:
        self.api = FakeAPI()
        self.addCleanup(self.api.close)
        self.client = Unforged(api_key="unf_test_key", base_url=self.api.url)
        self.licensing = self.client.licensing

    def posted(self):
        return [r.json() for r in self.api.requests if r.method == "POST" and r.body]

    def test_licences_take_their_days_and_products(self):
        self.api.on("POST", "/licensing/licences", (201, given("2026-12-01", "2026-12-07", ["verify", "extract", "loupe"])))
        lic = self.licensing.give("Leeds branch", days=7, from_="2026-12-01", includes=["nib", "verify", "loupe"])
        self.assertEqual(self.posted(), [{"for": "Leeds branch", "valid_from": "2026-12-01", "valid_until": "2026-12-07",
                                          "includes": ["verify", "extract", "loupe"]}])
        self.assertEqual(len(self.api.requests), 1)
        self.assertEqual((lic.for_name, lic.token, lic.status), ("Leeds branch", TOKEN, "scheduled"))
        self.assertEqual(lic.valid_until, date(2026, 12, 7))
        self.assertNotIn(TOKEN, repr(lic))

    def test_licences_left_open_follow_what_the_plan_allows(self):
        self.api.on("GET", "/licensing", (200, main_licence()))
        self.api.on("POST", "/licensing/licences", (201, given("2026-12-01", "2026-12-14", ["verify", "extract"])))
        self.licensing.give("Leeds branch", from_=date(2026, 12, 1))
        self.assertEqual(self.posted()[0]["valid_until"], "2026-12-14")
        self.assertEqual(self.posted()[0]["includes"], ["verify", "extract"])

    def test_a_plan_allowing_more_than_30_days_still_gets_30_from_today(self):
        terms = {"longest_days": 90, "includes": ["loupe"]}
        self.api.on("GET", "/licensing", (200, main_licence(short_lived=terms)))
        self.api.on("POST", "/licensing/licences", (201, given("2026-12-01", "2026-12-30", ["loupe"])))
        self.licensing.give("Leeds branch")
        sent = self.posted()[0]
        today = datetime.now(timezone.utc).date()
        self.assertEqual(sent["valid_from"], today.isoformat())
        self.assertEqual(sent["valid_until"], (today + timedelta(days=29)).isoformat())

    def test_a_plan_without_short_lived_licences_says_so(self):
        self.api.on("GET", "/licensing", (200, main_licence(short_lived=None)))
        with self.assertRaises(unforged.NotSupportedError):
            self.licensing.give("Leeds branch")
        self.assertEqual(self.posted(), [])

    def test_an_answer_with_no_status_takes_one_from_its_dates(self):
        d = given("2000-01-01", "2000-01-31", ["verify"])
        del d["status"]
        self.api.on("POST", "/licensing/licences", (201, d))
        self.assertEqual(self.licensing.give("Leeds", days=1, includes="verify").status, "ended")

    def test_the_main_licence_releases_and_links_read_back(self):
        self.api.on("GET", "/licensing", (200, main_licence()))
        self.api.on("GET", "/licensing/master", (200, main_licence(token=TOKEN)))
        self.api.on("GET", "/licensing/licences", (200, {"licences": [given("2026-12-01", "2026-12-07", ["verify"], token=None)]}))
        self.api.on("GET", "/licensing/licences/sll_1", (200, given("2026-12-01", "2026-12-07", ["verify"])))
        self.api.on("GET", "/licensing/releases", (200, {
            "open": True, "new_version": "2.7.5",
            "releases": [{"version": "2.7.5", "published_at": None, "notes": None,
                          "platforms": ["linux-x86_64", "macos-universal"], "licence_server": ["linux-x86_64"],
                          "files": [{"name": "SHA256SUMS", "program": None, "platform": None, "size": 210, "sha256": None}]}],
        }))
        self.api.on("GET", "/licensing/releases/latest/files/SHA256SUMS", (200, {
            "version": "2.7.5", "file_name": "SHA256SUMS", "expires_in_seconds": 300, "url": "https://files.example.com/x?sig=secret",
        }))
        self.api.on("POST", "/licensing/licences/sll_1/download-links", (201, {
            "id": "odl_1", "licence_id": "sll_1", "for": "Leeds branch", "version": "2.7.5", "platform": "linux-x86_64",
            "expires_at": "2026-11-11T10:00:00Z", "token": "link-secret", "url": "https://unforged.ai/download/odl_1",
        }))
        self.api.on("POST", "/licensing/licences/sll_1/revoke", (200, given("2026-12-01", "2026-12-07", ["verify"], status="revoked")))
        lc = self.licensing

        self.assertIsNone(lc.main_licence().token)
        m = lc.master()
        self.assertTrue(m.licence_server)
        self.assertEqual(m.short_lived.longest_days, 14)
        self.assertEqual(m.token, TOKEN)
        self.assertNotIn(TOKEN, repr(m))

        listed = lc.licences()
        self.assertIsNone(listed[0].token)
        self.assertEqual(lc.licence(listed[0]).token, TOKEN)
        self.assertEqual(lc.licence("sll_1").id, "sll_1")

        r = lc.releases()
        self.assertEqual(r.releases[0].licence_server, ["linux-x86_64"])
        self.assertIsNone(r.releases[0].files[0].program)
        f = lc.release_file("latest", "SHA256SUMS")
        self.assertEqual(f.expires_in_seconds, 300)
        self.assertNotIn("secret", repr(f))

        link = lc.download_link("sll_1", "latest", "linux-x86_64")
        self.assertEqual((link.token, link.for_name), ("link-secret", "Leeds branch"))
        self.assertNotIn("link-secret", repr(link))
        self.assertEqual(self.posted()[-1], {"version": "latest", "platform": "linux-x86_64"})

        self.assertEqual(lc.revoke("sll_1").status, "revoked")

    def test_bad_licences_are_refused_before_anything_is_sent(self):
        for args, kw in [((" ",), {}), (("Acme",), {"days": 0}), (("Acme",), {"days": True}), (("Acme",), {"from_": "1 Dec"}),
                         (("Acme",), {"from_": "2026-02-30"}), (("Acme",), {"from_": "20261201"}), (("Acme",), {"includes": ["sig"]})]:
            with self.assertRaises(ValueError):
                self.licensing.give(*args, **kw)
        self.assertEqual(self.api.requests, [])

    def test_the_licence_server_needs_an_offline_client(self):
        for call in (self.licensing.status, lambda: self.licensing.load("x.lic"), lambda: self.licensing.test(TOKEN)):
            with self.assertRaises(unforged.NotSupportedError):
                call()


class OfflineTest(unittest.TestCase):
    def server(self, body, **settings):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.bin = write_server(self.dir, body)
        return Unforged.offline(binary="unused", licence_server_binary=self.bin, **settings).licensing

    def read(self, name):
        try:
            with open(os.path.join(self.dir, name)) as fh:
                return fh.read()
        except FileNotFoundError:
            return ""

    def args(self):
        return self.read("args").splitlines()

    def test_the_same_call_gives_a_licence_from_the_licence_server(self):
        lc = self.server(answer(json.dumps({
            "id": "sll_9", "for": "Leeds branch", "includes": ["verify", "extract"], "valid_from": "2000-01-01",
            "valid_until": "9999-01-07", "file": "x", "licence": TOKEN,
        })))
        lic = lc.give("Leeds branch", days=7, from_="2026-12-01", includes=["nib"])
        self.assertEqual((lic.token, lic.status), (TOKEN, "active"))
        self.assertNotIn("file", lic.raw)
        self.assertNotIn(TOKEN, repr(lic))
        args = self.args()
        self.assertEqual(args[:9], ["issue", "--for", "Leeds branch", "--days", "7", "--from", "2026-12-01", "--includes", "verify,extract"])
        self.assertEqual(args[9], "--out")
        self.assertEqual(os.path.basename(args[10]), "licence.lic")
        self.assertEqual(args[11:], ["--json"])
        # the folder was private, and the file it wrote went with the call
        self.assertTrue(self.read("out-perms").startswith("drwx------"))
        self.assertFalse(os.path.exists(self.read("out-dir").strip()))

    def test_only_what_was_asked_for_is_passed_on(self):
        lc = self.server(answer('{"id":"sll_9","for":"Leeds","valid_from":"2000-01-01","valid_until":"2000-01-02","licence":"t"}'))
        self.assertEqual(lc.give("Leeds").status, "ended")
        self.assertEqual(self.args()[:4], ["issue", "--for", "Leeds", "--out"])

    def test_status_list_and_test_read_the_servers_answers(self):
        status = {"ready": False, "customer": "Acme Bank", "message": "Load your main licence first."}
        listed = [{"id": "sll_1", "for": "Leeds", "includes": ["loupe"], "valid_from": "2000-01-01",
                   "valid_until": "2000-01-02", "made_at": 1}]
        tested = {"is": "short-lived", "made_by": "licence_server", "works": False, "state": "expired",
                  "for": "Leeds", "includes": ["loupe"]}
        lc = self.server(
            'case "$1" in\n'
            f"status) {answer(json.dumps(status))}\nexit 3;;\n"
            f"list) {answer(json.dumps(listed))}\n;;\n"
            f"test) {answer(json.dumps(tested))}\nexit 3;;\n"
            "esac"
        )
        st = lc.status()
        self.assertFalse(st.ready)
        self.assertEqual(st.message, "Load your main licence first.")

        everyone = lc.licences()
        self.assertEqual((everyone[0].for_name, everyone[0].status), ("Leeds", "ended"))
        self.assertIsNone(everyone[0].token)

        t = lc.test(TOKEN)
        self.assertFalse(t.works)
        self.assertEqual((t.kind, t.made_by, t.for_name), ("short-lived", "licence_server", "Leeds"))
        self.assertEqual(self.args(), ["test", "--json"])
        self.assertEqual(self.read("licence-env"), TOKEN)

    def test_a_licence_file_to_test_goes_by_its_path(self):
        lc = self.server(answer('{"works":true}') + "\nexit 4")
        with mock.patch.dict(os.environ):
            os.environ.pop("UNFORGED_LICENSE", None)
            self.assertTrue(lc.test("/somewhere/nib.lic").works)
        self.assertEqual(self.args(), ["test", "/somewhere/nib.lic", "--json"])
        self.assertEqual(self.read("licence-env"), "")

    def test_load_names_the_file(self):
        lc = self.server("echo 'Loaded the main licence.'")
        lc.load("licence.lic")
        self.assertEqual(self.args(), ["load", "licence.lic"])

    def test_its_pass_and_main_licence_reach_it_only_through_its_environment(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        path = os.path.join(folder, "server.lic")
        with open(path, "w") as fh:
            fh.write("ufsrv1.pass\n")
        lc = self.server(answer('{"ready":true}'), licence_server_pass=path, licence_server_main_licence=TOKEN + "\n",
                         licence_server_state_dir=folder)
        self.assertTrue(lc.status().ready)
        self.assertEqual(self.read("setup-env"), f"ufsrv1.pass|{TOKEN}|{folder}")
        self.assertEqual(self.args(), ["status", "--json"])

    def test_a_missing_pass_file_is_said_plainly_and_the_server_is_not_run(self):
        lc = self.server("exit 0", licence_server_pass="/nowhere/server.lic")
        with self.assertRaises(unforged.OfflineError) as e:
            lc.status()
        self.assertEqual(str(e.exception), "couldn't find the file with your licence server's pass")
        self.assertEqual(self.args(), [])

    def test_a_server_with_nothing_set_up_says_so_in_its_own_words(self):
        lc = self.server("""echo "This licence server hasn't been set up yet. Load its pass and your main licence." >&2; exit 3""")
        st = lc.status()
        self.assertFalse(st.ready)
        self.assertTrue(st.message.startswith("This licence server hasn't been set up"))
        with self.assertRaises(unforged.LicenceError) as e:
            lc.test("/nowhere.lic")
        self.assertTrue(str(e.exception).startswith("This licence server"))

    def test_a_sentence_with_exit_0_is_the_servers_answer_too(self):
        lc = self.server("echo 'Nothing here yet.' >&2")
        with self.assertRaises(unforged.LicenceError) as e:
            lc.licences()
        self.assertEqual(str(e.exception), "Nothing here yet.")

    def test_the_servers_own_refusals_come_back_as_they_are(self):
        said = "Your main licence ends on 31 December 2026, so this one can run to that day at the latest."
        with self.assertRaises(unforged.LicenceError) as e:
            self.server(f"echo '{said}' >&2; exit 3").give("Leeds", days=90)
        self.assertEqual(str(e.exception), said)
        with self.assertRaises(unforged.NotLicensedError):
            self.server("echo 'Not in your licence.' >&2; exit 4").give("Leeds")

    def test_a_request_the_server_cant_take_is_bad_input(self):
        for code, said in [(2, "A short-lived licence can run for 1 to 30 days."), (1, "That file can not be written.")]:
            with self.assertRaises(unforged.InvalidRequestError) as e:
                self.server(f"echo '{said}' >&2; exit {code}").give("Leeds", days=31)
            self.assertEqual(e.exception.detail, said)

    def test_an_answer_that_isnt_json_is_said_plainly(self):
        for body in ("echo 'not json'", "echo '[]'"):
            with self.assertRaises(unforged.OfflineError) as e:
                self.server(body).give("Leeds")
            self.assertEqual(str(e.exception), "the licence server's answer wasn't JSON")

    def test_workspace_only_calls_say_what_to_do_offline(self):
        lc = self.server("exit 0")
        with self.assertRaises(unforged.NotSupportedError) as e:
            lc.revoke("sll_1")
        self.assertEqual(str(e.exception), NO_REVOKING)
        for call in (lc.main_licence, lc.master, lc.releases, lambda: lc.licence("sll_1"),
                     lambda: lc.download_link("sll_1", "latest", "linux-x86_64"), lambda: lc.release_file("latest", "x")):
            with self.assertRaises(unforged.NotSupportedError):
                call()

    def test_a_machine_with_only_a_licence_server_needs_no_nib(self):
        self.server(answer('{"ready":true}'))
        with mock.patch.dict(os.environ, {"UNFORGED_LICENCE_SERVER_BINARY": self.bin}), mock.patch("shutil.which", return_value=None):
            os.environ.pop("UNFORGED_NIB_BINARY", None)
            client = Unforged.offline()
            self.assertTrue(client.licensing.status().ready)
            self.assertIn("offline", repr(client))
            with self.assertRaises(unforged.OfflineError) as e:
                client.nib.licence()
            self.assertIn("couldn't find unforged-nib", str(e.exception))

    def test_a_missing_licence_server_is_said_plainly(self):
        with mock.patch.dict(os.environ), mock.patch("shutil.which", return_value=None):
            os.environ.pop("UNFORGED_LICENCE_SERVER_BINARY", None)
            with self.assertRaises(unforged.OfflineError) as e:
                Unforged.offline(binary="unused").licensing.status()
            self.assertIn("licence_server_binary=", str(e.exception))


@unittest.skipUnless(os.environ.get("UNFORGED_TEST_LICENCE_SERVER"), "set UNFORGED_TEST_LICENCE_SERVER")
class RealLicenceServerTest(unittest.TestCase):
    """Against a real unforged-licence-server, with its state in a folder of its own."""

    def setUp(self) -> None:
        state = tempfile.TemporaryDirectory()
        self.addCleanup(state.cleanup)
        server_pass = os.environ.get("UNFORGED_TEST_SERVER_PASS")
        main = os.environ.get("UNFORGED_TEST_MAIN_LICENCE")
        self.assertEqual(bool(server_pass), bool(main), "set both UNFORGED_TEST_SERVER_PASS and UNFORGED_TEST_MAIN_LICENCE, or neither")
        self.can_give = bool(server_pass)
        self.lc = Unforged.offline(
            binary=os.environ.get("UNFORGED_TEST_BINARY") or "unused",
            licence_server_binary=os.environ["UNFORGED_TEST_LICENCE_SERVER"],
            licence_server_pass=server_pass,
            licence_server_main_licence=main,
            licence_server_state_dir=state.name,
        ).licensing

    def test_gives_a_licence_nib_accepts(self):
        status = self.lc.status()
        self.assertEqual(status.ready, self.can_give, status.message)
        if not self.can_give:
            with self.assertRaises(unforged.LicenceError):
                self.lc.give("SDK test")
            return
        lic = self.lc.give("SDK test", days=2, includes=["nib"])
        self.assertTrue(lic.token)
        self.assertEqual(lic.status, "active")
        self.assertEqual(lic.includes, ["verify", "extract"])
        self.assertIn(lic.id, [x.id for x in self.lc.licences()])

        t = self.lc.test(lic.token)
        self.assertTrue(t.works, t.message)
        self.assertEqual((t.made_by, t.for_name), ("licence_server", "SDK test"))

        if os.environ.get("UNFORGED_TEST_BINARY"):
            nib = Unforged.offline(binary=os.environ["UNFORGED_TEST_BINARY"], licence=lic.token).nib
            read = nib.licence()
            self.assertEqual(read.for_name, "SDK test")
            self.assertIn("verify", read.commands)

    def test_too_many_days_is_bad_input(self):
        if not self.can_give:
            self.skipTest("needs a pass and a main licence")
        with self.assertRaises(unforged.InvalidRequestError) as e:
            self.lc.give("SDK test", days=31)
        self.assertIn("days", e.exception.detail)

    def test_tests_any_licence(self):
        lic = os.environ.get("UNFORGED_TEST_LICENCE")
        if not lic:
            self.skipTest("set UNFORGED_TEST_LICENCE")
        self.assertTrue(self.lc.test(lic).kind)


if __name__ == "__main__":
    unittest.main()
