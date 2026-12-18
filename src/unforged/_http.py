from __future__ import annotations

import http.client
import json
import random
import re
import shutil
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Protocol, Tuple

from . import errors
from ._version import __version__

DEFAULT_BASE_URL = "https://api.unforged.sh"

RETRY_STATUS = {408, 429, 502, 503, 504}
RETRY_CODES = {"idempotency_in_progress", "busy", "not_ready", "org_moving", "storage_provisioning"}


NOT_IDEMPOTENT = re.compile(
    r"^/(keys|nib/sessions|nib/bucket-keys|nib/webhooks|nib/webhooks/[^/]+/secret/roll"
    r"|folio/webhooks|sig/webhooks|folio/s3/keys|folio/s3/sessions)/?$"
)


def base_url_for(region: Optional[str]) -> str:
    return f"https://{region}.api.unforged.sh" if region else DEFAULT_BASE_URL


@dataclass
class Response:
    status: int
    headers: Dict[str, str]
    body: bytes

    def json(self) -> Any:
        return json.loads(self.body) if self.body else None


Part = Tuple[str, Optional[str], str, bytes]


class Sink(Protocol):
    """Where a streamed answer's bytes go."""

    def write(self, data: bytes) -> Any: ...

    def rewind(self) -> bool: ...


def multipart(parts: List[Part]) -> Tuple[bytes, str]:
    boundary = "unforged-" + uuid.uuid4().hex
    out = bytearray()
    for name, filename, ctype, data in parts:
        out += f"--{boundary}\r\n".encode()
        disp = f'form-data; name="{_quote(name)}"'
        if filename is not None:
            disp += f'; filename="{_quote(filename)}"'
        out += f"Content-Disposition: {disp}\r\nContent-Type: {ctype}\r\n\r\n".encode()
        out += data + b"\r\n"
    out += f"--{boundary}--\r\n".encode()
    return bytes(out), f"multipart/form-data; boundary={boundary}"


def _quote(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"').replace("\r", " ").replace("\n", " ")


class Transport:
    def __init__(
        self,
        api_key: str,
        base_url: str,
        *,
        api_version: Optional[str] = None,
        org: Optional[str] = None,
        timeout: float = 60.0,
        max_retries: int = 2,
        user_agent: Optional[str] = None,
        opener: Optional[urllib.request.OpenerDirector] = None,
    ) -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.api_version = api_version
        self.org = org
        self.timeout = timeout
        self.max_retries = max_retries
        self.user_agent = user_agent or f"unforged-python/{__version__}"
        self._opener = opener or urllib.request.build_opener(_NoRedirect())
        self._sleep = time.sleep
        self.region_hosts: Tuple[str, ...] = (".unforged.sh",)

    def request(
        self,
        method: str,
        path: str,
        *,
        params: Optional[Mapping[str, Any]] = None,
        json_body: Any = None,
        body: Optional[bytes] = None,
        content_type: Optional[str] = None,
        headers: Optional[Mapping[str, str]] = None,
        idempotency_key: Optional[str] = None,
        accept: str = "application/json",
        ok: Tuple[int, ...] = (),
        sink: Optional[Sink] = None,
    ) -> Response:
        """Send a request; any status in ``ok`` comes back instead of raising."""
        if json_body is not None:
            body = json.dumps(json_body).encode()
            content_type = "application/json"
        hdrs = {"Accept": accept, "User-Agent": self.user_agent}
        if self.api_key:
            hdrs["Authorization"] = f"Bearer {self.api_key}"
        if self.api_version:
            hdrs["Unforged-Version"] = self.api_version
        if self.org:
            hdrs["Unforged-Org"] = self.org
        if content_type:
            hdrs["Content-Type"] = content_type
        once = method == "POST" and bool(NOT_IDEMPOTENT.match(path))
        if method == "POST" and not once:
            hdrs["Idempotency-Key"] = idempotency_key or str(uuid.uuid4())
        hdrs.update(headers or {})
        query = ""
        if params:
            clean = {k: _param(v) for k, v in params.items() if v is not None}
            if clean:
                query = "?" + urllib.parse.urlencode(clean)

        followed_region = False
        attempt = 0
        while True:
            url = self.base_url + path + query
            try:
                resp = self._send(method, url, hdrs, body, sink)
            except errors.APIConnectionError as e:
                if (
                    attempt >= self.max_retries
                    or (once and e.sent)
                    or (sink is not None and not sink.rewind())
                ):
                    raise
                attempt += 1
                self._sleep(_backoff(attempt, None))
                continue
            if resp.status < 400 or resp.status in ok:
                return resp
            problem = _problem(resp)
            err = errors.error_for(resp.status, problem, resp.headers)
            if (
                isinstance(err, errors.WrongRegionError)
                and not followed_region
                and self._may_follow(self.base_url)
                and self._may_follow(err.api_host)
            ):
                self.base_url = str(err.api_host).rstrip("/")
                followed_region = True
                continue
            retryable = (resp.status in RETRY_STATUS or err.code in RETRY_CODES) and not (
                resp.status == 504 and problem.get("job_id")
            )
            if once and resp.status != 429:
                retryable = False
            if retryable and err.code != "quota_exceeded" and attempt < self.max_retries:
                attempt += 1
                self._sleep(_backoff(attempt, errors._retry_after(resp.headers)))
                continue
            raise err

    def _may_follow(self, host: Optional[str]) -> bool:
        if not host:
            return False
        u = urllib.parse.urlsplit(host)
        name = (u.hostname or "").lower()
        return u.scheme == "https" and any(
            name == s.lstrip(".") or name.endswith(s) for s in self.region_hosts
        )

    def _send(
        self,
        method: str,
        url: str,
        headers: Mapping[str, str],
        body: Optional[bytes],
        sink: Optional[Sink] = None,
    ) -> Response:
        req = urllib.request.Request(url, data=body, method=method, headers=dict(headers))
        try:
            with self._opener.open(req, timeout=self.timeout) as r:
                if sink is not None:
                    shutil.copyfileobj(r, sink, 1024 * 1024)
                    return Response(r.status, _lower(r.headers.items()), b"")
                return Response(r.status, _lower(r.headers.items()), r.read())
        except urllib.error.HTTPError as e:
            data = e.read() if e.fp is not None else b""
            return Response(e.code, _lower(e.headers.items() if e.headers else []), data)
        except (urllib.error.URLError, OSError) as e:
            reason = getattr(e, "reason", e)
            unsent = isinstance(reason, (ConnectionRefusedError, socket.gaierror))
            raise errors.APIConnectionError(
                f"couldn't reach {self.base_url}: {reason}", sent=not unsent
            ) from e
        except http.client.HTTPException as e:
            raise errors.APIConnectionError(
                f"the answer from {self.base_url} was cut short; please try again"
            ) from e


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def _lower(items: Any) -> Dict[str, str]:
    return {k.lower(): v for k, v in items}


def _param(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    return str(v)


def _problem(resp: Response) -> Dict[str, Any]:
    try:
        p = resp.json()
    except ValueError:
        p = None
    if isinstance(p, dict):
        return p
    text = resp.body.decode("utf-8", "replace").strip()[:500]
    return {"detail": text or f"HTTP {resp.status}"}


def _backoff(attempt: int, retry_after: Optional[float]) -> float:
    if retry_after is not None:
        return min(retry_after, 60.0)
    return float(min(8.0, 0.5 * 2 ** (attempt - 1)) * (0.8 + 0.4 * random.random()))
