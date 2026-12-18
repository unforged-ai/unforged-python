from __future__ import annotations

import json
import os
import shutil
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence, Union

from . import errors
from ._admin import _seg
from ._http import Transport
from ._offline import _licence, find_binary, private_dir, run_binary
from .models import (
    DownloadLink,
    LicenceTest,
    MainLicence,
    ReleaseFileLink,
    Releases,
    ServerStatus,
    ShortLivedLicence,
)

SERVER_NAME = "unforged-licence-server"
SERVER_BINARY_ENV = "UNFORGED_LICENCE_SERVER_BINARY"

ONLINE_ONLY = "this comes from your Unforged workspace, so it needs an online client with your API key"
SERVER_ONLY = "your licence server runs on your own machines: use an offline client to reach it"
NO_REVOKING = "a licence your licence server gave works until its last day: give shorter ones"

INCLUDES = {"nib": ("verify", "extract"), "verify": ("verify",), "extract": ("extract",), "loupe": ("loupe",)}

PathOrText = Union[str, "os.PathLike[str]"]
LicenceArg = Union[ShortLivedLicence, str]


class LicenceServer:
    """Runs ``unforged-licence-server``; its secrets reach it only through its environment."""

    def __init__(
        self,
        *,
        binary: Optional[str] = None,
        server_pass: Optional[PathOrText] = None,
        main_licence: Optional[PathOrText] = None,
        state_dir: Optional[str] = None,
        timeout: Optional[float] = None,
        temp_dir: Optional[str] = None,
    ) -> None:
        self.binary = binary
        self._pass = server_pass
        self._main_licence = main_licence
        self.state_dir = state_dir
        self.timeout = timeout
        self.temp_dir = temp_dir

    def installed(self) -> bool:
        return bool(self.binary or os.environ.get(SERVER_BINARY_ENV) or shutil.which(SERVER_NAME))

    def _env(self) -> Dict[str, str]:
        env = dict(os.environ)
        if self._pass:
            env["UNFORGED_SERVER_PASS"] = _text(self._pass, "your licence server's pass")
        if self._main_licence:
            env["UNFORGED_MAIN_LICENSE"] = _text(self._main_licence, "your main licence")
        if self.state_dir:
            env["UNFORGED_STATE_DIR"] = self.state_dir
        return env

    def run(self, args: List[str], ok: Sequence[int] = (0,), licence: Optional[str] = None) -> "tuple[str, str]":
        """Runs the server; a request it can't take comes back in its own words."""
        binary = find_binary(
            self.binary, env=SERVER_BINARY_ENV, name=SERVER_NAME, option="licence_server_binary"
        )
        env = self._env()
        if licence:
            # through the environment, never the command line, which other users can see
            env["UNFORGED_LICENSE"] = licence
        try:
            return run_binary(binary, SERVER_NAME, args, env=env, timeout=self.timeout, ok=ok)
        except errors.CheckFailedError as e:
            raise errors.InvalidRequestError(e.detail) from None
        except errors.OfflineError as e:
            if e.exit_code == 2:
                raise errors.InvalidRequestError(str(e)) from None
            raise


def _text(given: PathOrText, what: str) -> str:
    """The contents of a file, or the text itself; never quoted back, as it may be a secret."""
    g = os.fspath(given)
    if os.path.isfile(g):
        try:
            with open(g, encoding="utf-8") as fh:
                return fh.read().strip()
        except (OSError, ValueError):
            raise errors.OfflineError(f"couldn't read the file with {what}") from None
    if "/" in g or os.sep in g or g.endswith(".lic"):
        raise errors.OfflineError(f"couldn't find the file with {what}")
    return g.strip()


def _answer(out: "tuple[str, str]", shape: type = dict) -> Any:
    """The server's JSON answer; when it answered with only a sentence instead, that sentence."""
    stdout, stderr = out
    if not stdout.strip() and stderr:
        raise errors.LicenceError(" ".join(stderr.splitlines()), stderr=stderr)
    try:
        data = json.loads(stdout)
    except ValueError:
        data = None
    if not isinstance(data, shape):
        raise errors.OfflineError("the licence server's answer wasn't JSON", exit_code=0)
    return data


def _names(includes: Union[str, Sequence[str], None]) -> List[str]:
    asked = [includes] if isinstance(includes, str) else list(includes or [])
    names: List[str] = []
    for what in asked:
        if what not in INCLUDES:
            raise ValueError(f"a licence can include nib, verify, extract or loupe, not {what!r}")
        names += [n for n in INCLUDES[what] if n not in names]
    return names


def _first_day(from_: Union[str, date, None]) -> Optional[date]:
    if from_ is None:
        return None
    try:
        day = date.fromisoformat(str(from_))
    except ValueError:
        day = None
    if day is None or day.isoformat() != str(from_):
        raise ValueError(f"give the first day as YYYY-MM-DD, not {from_!r}")
    return day


def _lid(licence: LicenceArg) -> str:
    return _seg(licence.id if isinstance(licence, ShortLivedLicence) else licence, "licence id")


class Licensing:
    """Licences for the offline binaries: your main licence, and short-lived ones for your own
    clients, from your workspace (online) or your licence server (offline)."""

    def __init__(self, http: Optional[Transport] = None, server: Optional[LicenceServer] = None) -> None:
        self._http = http
        self._licence_server = server

    def _online(self, message: str = ONLINE_ONLY) -> Transport:
        if self._http is None:
            raise errors.NotSupportedError(message)
        return self._http

    def _server(self) -> LicenceServer:
        if self._licence_server is None:
            raise errors.NotSupportedError(SERVER_ONLY)
        return self._licence_server

    def give(
        self,
        for_name: str,
        days: Optional[int] = None,
        from_: Union[str, date, None] = None,
        includes: Union[str, Sequence[str], None] = None,
    ) -> ShortLivedLicence:
        """Give a short-lived licence: online from your workspace, offline from your licence server.

        ``days`` counts the first and last day (30, or the longest you may give if less).
        ``from_`` is the first day (today). ``includes`` takes ``nib``, ``verify``, ``extract`` and
        ``loupe`` (everything you may give).
        """
        if not for_name or not for_name.strip():
            raise ValueError("say who the licence is for")
        if days is not None and (isinstance(days, bool) or not isinstance(days, int) or days < 1):
            raise ValueError("a licence runs for at least one day")
        first = _first_day(from_)
        names = _names(includes)
        if self._http is not None:
            return self._give_online(for_name, days, first, names)
        return self._give_offline(for_name, days, first, names)

    def _give_online(
        self, for_name: str, days: Optional[int], first: Optional[date], names: List[str]
    ) -> ShortLivedLicence:
        http = self._online()
        if not names or days is None:
            terms = MainLicence.from_dict(http.request("GET", "/licensing").json()).short_lived
            if terms is None:
                raise errors.NotSupportedError("your plan doesn't include short-lived licences")
            names = names or [n for n in terms.includes if n in ("verify", "extract", "loupe")]
            if days is None:
                days = min(30, terms.longest_days or 30)
        start = first or datetime.now(timezone.utc).date()
        body = {
            "for": for_name,
            "valid_from": start.isoformat(),
            "valid_until": (start + timedelta(days=days - 1)).isoformat(),
            "includes": names,
        }
        return ShortLivedLicence.from_dict(http.request("POST", "/licensing/licences", json_body=body).json())

    def _give_offline(
        self, for_name: str, days: Optional[int], first: Optional[date], names: List[str]
    ) -> ShortLivedLicence:
        server = self._server()
        args = ["issue", "--for", for_name]
        if days is not None:
            args += ["--days", str(days)]
        if first is not None:
            args += ["--from", first.isoformat()]
        if names:
            args += ["--includes", ",".join(names)]
        # the server writes the licence to a file too; it lives only in this folder
        with private_dir(server.temp_dir) as tmp:
            out = server.run([*args, "--out", os.path.join(tmp, "licence.lic"), "--json"])
        data = _answer(out)
        data.pop("file", None)
        return ShortLivedLicence.from_dict(data)

    def licences(self) -> List[ShortLivedLicence]:
        """Every short-lived licence given (offline: those your licence server gave, without their text)."""
        if self._http is not None:
            found = self._http.request("GET", "/licensing/licences").json().get("licences") or []
        else:
            found = _answer(self._server().run(["list", "--json"]), list)
        return [ShortLivedLicence.from_dict(d) for d in found]

    def status(self) -> ServerStatus:
        """Your licence server: what it has loaded and what it can give today (offline only)."""
        out = self._server().run(["status", "--json"], ok=(0, 3))
        try:
            return ServerStatus.from_dict(_answer(out))
        except errors.LicenceError as e:
            # nothing set up yet: it says so in a sentence rather than JSON
            return ServerStatus(ready=False, message=str(e))

    def load(self, path: Union[str, "os.PathLike[str]"]) -> None:
        """Load a file into your licence server: its pass (``server.lic``) or your main licence
        (offline only). A server given both through the client needs nothing loaded."""
        self._server().run(["load", os.fspath(path)])

    def test(self, licence: Union[str, "os.PathLike[str]"]) -> LicenceTest:
        """Test any Unforged licence, its file or its text: what it is, and whether it works on
        this computer today. It runs your licence server's own test, so it needs an offline client."""
        server = self._server()
        if not licence:
            raise ValueError("pass the licence to test, its file or its text")
        path, text = _licence(os.fspath(licence))
        args = ["test", *([path] if path else []), "--json"]
        return LicenceTest.from_dict(_answer(server.run(args, ok=(0, 3, 4), licence=text)))

    def main_licence(self) -> MainLicence:
        """Your main licence, without its text (online only)."""
        return MainLicence.from_dict(self._online().request("GET", "/licensing").json())

    def master(self) -> MainLicence:
        """Your main licence with its text, to load into the binaries or your licence server (online only)."""
        return MainLicence.from_dict(self._online().request("GET", "/licensing/master").json())

    def licence(self, licence: LicenceArg) -> ShortLivedLicence:
        """One short-lived licence, with its text (online only)."""
        r = self._online().request("GET", f"/licensing/licences/{_lid(licence)}")
        return ShortLivedLicence.from_dict(r.json())

    def revoke(self, licence: LicenceArg) -> ShortLivedLicence:
        """Stop a short-lived licence counting towards your limit (online only). A copy already
        given keeps working offline until its last day."""
        r = self._online(NO_REVOKING).request("POST", f"/licensing/licences/{_lid(licence)}/revoke")
        return ShortLivedLicence.from_dict(r.json())

    def download_link(self, licence: LicenceArg, version: str, platform: str) -> DownloadLink:
        """A link your client opens to download the binaries for their licence (online only).
        ``version`` may be ``latest``."""
        r = self._online().request(
            "POST",
            f"/licensing/licences/{_lid(licence)}/download-links",
            json_body={"version": version, "platform": platform},
        )
        return DownloadLink.from_dict(r.json())

    def releases(self) -> Releases:
        """The versions of the offline binaries you can download (online only)."""
        return Releases.from_dict(self._online().request("GET", "/licensing/releases").json())

    def developer(self) -> Dict[str, Any]:
        """Your developer licence, if you have one, and whether you can take one (online only)."""
        return self._online().request("GET", "/licensing/developer").json()

    def take_developer(self) -> ShortLivedLicence:
        """Take a developer licence, to build against the offline binaries (online only)."""
        return ShortLivedLicence.from_dict(self._online().request("POST", "/licensing/developer").json())

    def release_pack(self, version: str, platform: str) -> Dict[str, Any]:
        """Links to every file of a release for one platform, such as ``linux-x86_64`` (online only)."""
        path = f"/licensing/releases/{_seg(version, 'version')}/packs/{_seg(platform, 'platform')}"
        return self._online().request("GET", path).json()

    def release_file(self, version: str, name: str) -> ReleaseFileLink:
        """A short-lived link to one file of a release; ``version`` may be ``latest`` (online only)."""
        path = f"/licensing/releases/{_seg(version, 'version')}/files/{_seg(name, 'file name')}"
        return ReleaseFileLink.from_dict(self._online().request("GET", path).json())
