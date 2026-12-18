from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import warnings
from contextlib import contextmanager
from typing import Any, Callable, ContextManager, Iterable, Iterator, List, Mapping, Optional, Sequence, Union

from . import _files, errors
from ._files import FileInput
from ._hosted import Target, parse_target
from .models import ExtractedSignature, Extraction, Licence, Verification, _box

BINARY_NAME = "unforged-nib"


class LicenceNotice(UserWarning):
    """The offline licence's own notice, such as a term ending soon."""


def find_binary(
    binary: Optional[str] = None,
    *,
    env: str = "UNFORGED_NIB_BINARY",
    name: str = BINARY_NAME,
    option: str = "binary",
) -> str:
    candidate = binary or os.environ.get(env) or shutil.which(name)
    if not candidate:
        raise errors.OfflineError(f"couldn't find {name}: pass {option}= or set {env} to its path")
    return os.fspath(candidate)


def run_binary(
    binary: str,
    name: str,
    args: List[str],
    *,
    env: Optional[Mapping[str, str]] = None,
    timeout: Optional[float] = None,
    ok: Sequence[int] = (0,),
) -> "tuple[str, str]":
    """Run an offline binary and return its stdout and stderr; any exit code not in ``ok`` raises."""
    try:
        p = subprocess.run(
            [binary, *args],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=timeout,
            check=False,
            env=env,
        )
    except FileNotFoundError:
        raise errors.OfflineError(f"couldn't run {binary}: no such file") from None
    except PermissionError:
        raise errors.OfflineError(f"couldn't run {binary}: it isn't executable") from None
    except subprocess.TimeoutExpired:
        raise errors.OfflineError(f"{name} took longer than {timeout}s") from None
    except OSError as e:
        raise errors.OfflineError(f"couldn't run {binary}: {e}") from None
    stderr = p.stderr.decode("utf-8", "replace").strip()
    if p.returncode in ok:
        return p.stdout.decode("utf-8", "replace"), stderr
    message = stderr or f"{name} exited with {p.returncode}"
    if p.returncode == 3:
        raise errors.LicenceError(message, exit_code=3, stderr=stderr)
    if p.returncode == 4:
        raise errors.NotLicensedError(message, exit_code=4, stderr=stderr)
    if p.returncode == 1:
        raise errors.CheckFailedError("unreadable", _strip_error(message))
    raise errors.OfflineError(message, exit_code=p.returncode, stderr=stderr)


@contextmanager
def private_dir(parent: Optional[str] = None) -> Iterator[str]:
    """A folder only this user can read, removed afterwards."""
    with tempfile.TemporaryDirectory(prefix="unforged-", dir=parent) as tmp:
        os.chmod(tmp, 0o700)
        yield tmp


ReferenceSource = Union[
    Callable[[str], Union[FileInput, Iterable[FileInput]]],
    Mapping[str, Union[FileInput, Iterable[FileInput]]],
    str,
    "os.PathLike[str]",
]

_NOT_STORED = (
    "offline, references stay in your own systems and the SDK never stores them: pass them to "
    "verify(references=...), or give the client a reference_source"
)


class _NoSubjects:
    def __getattr__(self, name: str) -> Any:
        raise errors.NotSupportedError(_NOT_STORED)


class _NoChecks:
    def __getattr__(self, name: str) -> Any:
        raise errors.NotSupportedError(
            "offline, verify() answers straight away: there are no check jobs to list or read"
        )


class _OnlineOnly:
    def __init__(self, what: str) -> None:
        self._what = what

    def __getattr__(self, name: str) -> Any:
        raise errors.NotSupportedError(
            f"{self._what} live in your Unforged account, so they're online only; offline, "
            "the binary's own settings and files apply"
        )


class OfflineNib:
    """Nib through the offline binary."""

    mode = "offline"

    def __init__(
        self,
        *,
        binary: Optional[str] = None,
        licence: Optional[str] = None,
        reference_source: Optional[ReferenceSource] = None,
        temp_dir: Optional[str] = None,
        templates: Sequence[str] = (),
        auto_approve: bool = False,
        timeout: Optional[float] = None,
        binary_optional: bool = False,
    ) -> None:
        self.binary: Optional[str] = None
        try:
            self.binary = find_binary(binary)
        except errors.OfflineError:
            if not binary_optional:
                raise
        self.licence_file, self._licence_text = _licence(licence)
        self.templates = [os.fspath(t) for t in templates]
        self.auto_approve = auto_approve
        self.timeout = timeout
        self.reference_source = reference_source
        self.temp_dir = os.fspath(temp_dir) if temp_dir else None
        self.subjects = _NoSubjects()
        self.checks = _NoChecks()
        self.sessions = _OnlineOnly("sessions")
        self.policies = _OnlineOnly("saved policies")
        self.bucket_keys = _OnlineOnly("bucket keys")
        self.settings = _OnlineOnly("account settings")
        self.webhooks = _OnlineOnly("webhooks")

    def verify(
        self,
        file: FileInput,
        *,
        subject: Optional[str] = None,
        references: Optional[Union[FileInput, Iterable[FileInput]]] = None,
        target: Optional[Target] = None,
        template_id: Optional[str] = None,
        policy: Union[str, "os.PathLike[str]", Mapping[str, Any], None] = None,
        reference: Optional[str] = None,
        process: Optional[str] = None,
        metadata: Optional[Mapping[str, str]] = None,
        save_crops: Optional[str] = None,
        timeout: Optional[float] = None,
    ) -> Verification:
        """Check the signature on a document, on this machine."""
        if not subject and references is None:
            raise ValueError("pass subject= or references=")
        with self._scratch() as tmp:
            q = _on_disk(file, tmp, "questioned")
            given = _files.expand(references) if references is not None else []
            if subject:
                given += self._subject_references(subject)
            if not given:
                raise errors.NotFoundError(
                    "no reference signatures to compare with", code="no_usable_references"
                )
            refs = [_on_disk(f, tmp, f"reference-{i + 1}") for i, f in enumerate(given)]
            args = ["verify", q]
            for r in refs:
                args += ["--ref", r]
            if target is not None:
                args += ["--target", _target_arg(target)]
            for t in self.templates:
                args += ["--template", t]
            if template_id:
                args += ["--template-id", template_id]
            if policy is not None:
                if isinstance(policy, Mapping):
                    path = os.path.join(tmp, "policy.json")
                    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as fh:
                        json.dump(dict(policy), fh)
                    policy = path
                args += ["--policy", os.fspath(policy)]
            if self.auto_approve:
                args.append("--auto-approve")
            if save_crops:
                args += ["--save-crops", os.fspath(save_crops)]
            out = self._run(args, timeout)
        try:
            data = json.loads(out)
        except ValueError:
            raise errors.OfflineError("the offline binary's answer wasn't JSON", stderr=out[:500]) from None
        return Verification.from_offline(
            data,
            subject_reference=subject,
            reference=reference,
            process=process,
            metadata=dict(metadata) if metadata else None,
        )

    def enrol(self, *args: Any, **kwargs: Any) -> Any:
        raise errors.NotSupportedError(_NOT_STORED)

    def _subject_references(self, subject: str) -> List[FileInput]:
        _files.check_id(subject, "subject")
        src = self.reference_source
        if src is None:
            raise errors.NotSupportedError(
                "offline, subject= needs a reference_source on the client; or pass references="
            )
        found: Any
        if callable(src):
            found = src(subject)
        elif isinstance(src, Mapping):
            found = src.get(subject)
        else:
            folder = os.fspath(src)
            if "{subject}" not in folder:
                raise ValueError("a reference_source folder needs {subject} in its path")
            found = folder.replace("{subject}", subject)
            if not os.path.isdir(found):
                found = None
        files = _files.expand(found) if found is not None else []
        if not files:
            raise errors.NotFoundError(
                f"no reference signatures for {subject}", code="no_usable_references"
            )
        return files

    def _scratch(self) -> "ContextManager[str]":
        return private_dir(self.temp_dir)

    def extract_signatures(
        self,
        files: Union[FileInput, Sequence[FileInput]],
        out: str,
        *,
        target: Optional[Target] = None,
        template_id: Optional[str] = None,
        timeout: Optional[float] = None,
    ) -> List[Extraction]:
        """Find every signature in the files and save each as a PNG in ``out``."""
        many: Sequence[FileInput] = [files] if _files.is_one(files) else files  # type: ignore[list-item,assignment]
        with self._scratch() as tmp:
            paths = [_on_disk(f, tmp, f"document-{i + 1}") for i, f in enumerate(many)]
            args = ["extract-signature", *paths, "--out", os.fspath(out)]
            if target is not None:
                args += ["--target", _target_arg(target)]
            for t in self.templates:
                args += ["--template", t]
            if template_id:
                args += ["--template-id", template_id]
            self._run(args, timeout, ok=(0, 1))
        with open(os.path.join(os.fspath(out), "manifest.json")) as fh:
            manifest = json.load(fh)
        return [
            Extraction(
                file=e.get("file", ""),
                status=e.get("status", ""),
                input_type=e.get("input_type", ""),
                pages=int(e.get("pages", 0)),
                notes=list(e.get("notes") or []),
                signatures=[
                    ExtractedSignature(
                        page=int(s["page"]),
                        box=_box(s["box"]) or (0, 0, 0, 0),
                        score=float(s["score"]),
                        crop=os.path.join(os.fspath(out), s["crop"]),
                    )
                    for s in e.get("signatures") or []
                ],
                raw=e,
            )
            for e in manifest
        ]

    def licence(self) -> Licence:
        """Who this copy is licensed to, what it can do, and until when."""
        out = self._run(["licence", "--json"], self.timeout)
        try:
            d = json.loads(out)
        except ValueError:
            raise errors.OfflineError("the offline binary's answer wasn't JSON", stderr=out[:500]) from None
        return Licence(
            customer=d.get("issued_to", ""),
            id=d.get("id", ""),
            trial=d.get("kind") == "trial",
            commands=list(d.get("includes") or []),
            term_start=d.get("valid_from", ""),
            term_end=d.get("valid_until", ""),
            stops=d.get("works_until", ""),
            for_name=d.get("for"),
        )

    def signer_match(self, *args: Any, **kwargs: Any) -> Any:
        raise errors.NotSupportedError("signer match isn't in the offline binary yet")

    def usage(self) -> Any:
        raise errors.NotSupportedError("offline checks aren't metered, so there's no usage to show")

    def _run(self, args: List[str], timeout: Optional[float], ok: Sequence[int] = (0,)) -> str:
        cmd: List[str] = []
        env = None
        if self.licence_file:
            cmd += ["--license-file", self.licence_file]
        elif self._licence_text:
            # through the environment, never the command line, which other users can see
            env = {**os.environ, "UNFORGED_LICENSE": self._licence_text}
        cmd += args
        out, stderr = run_binary(
            find_binary(self.binary), BINARY_NAME, cmd, env=env, timeout=timeout or self.timeout, ok=ok
        )
        if stderr and args[0] != "extract-signature":
            for line in stderr.splitlines():
                warnings.warn(line, LicenceNotice, stacklevel=3)
        return out


def _licence(given: Optional[str]) -> "tuple[Optional[str], Optional[str]]":
    if given:
        g = os.fspath(given)
        if os.path.isfile(g) or not _LICENCE_TEXT.fullmatch(g.strip()):
            return g, None
        return None, g.strip()
    path = os.environ.get("UNFORGED_LICENSE_FILE") or os.environ.get("UNFORGED_LICENCE_FILE")
    if path:
        return path, None
    text = os.environ.get("UNFORGED_LICENSE") or os.environ.get("UNFORGED_LICENCE")
    return None, (text.strip() or None) if text else None


_LICENCE_TEXT = re.compile(r"[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]+")


def _on_disk(f: FileInput, tmp: str, name: str) -> str:
    if _files.is_url(f):
        raise errors.NotSupportedError(
            "offline checks read local files only; download the file first and pass its path"
        )
    path = _files.local_path(f)
    if path is not None:
        if not os.path.isfile(path):
            raise FileNotFoundError(path)
        return path
    _, data = _files.read(f)
    path = os.path.join(tmp, name + _files.extension(data))
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
    return path


def _target_arg(t: Target) -> str:
    d = parse_target(t)
    if "box" in d:
        return f"box:{d['box']}"
    x, y, w, h = d["bbox"]
    return f"{int(d['page'])}:{x},{y},{w},{h}"


def _strip_error(s: str) -> str:
    return re.sub(r"^error:\s*", "", s.strip().splitlines()[-1] if s.strip() else s)
