from __future__ import annotations

import os
from typing import Any, Optional, Sequence, Union

from . import errors
from ._admin import Platform
from ._folio import OFFLINE_MESSAGE, HostedFolio
from ._hosted import HostedNib
from ._http import Transport, base_url_for
from ._licensing import LicenceServer, Licensing
from ._loupe import DEFAULT_LOCAL_URL, Loupe
from ._offline import OfflineNib, ReferenceSource
from ._sig import HostedSig

MODES = ("hosted", "offline")


class Unforged:
    """One client for Nib, Loupe, Folio, Sig and your licences: ``Unforged(api_key=...)`` online, or ``Unforged(mode="offline")``."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        *,
        mode: Optional[str] = None,
        region: Optional[str] = None,
        base_url: Optional[str] = None,
        api_version: Optional[str] = None,
        org: Optional[str] = None,
        timeout: Optional[float] = None,
        max_retries: int = 2,
        binary: Optional[Union[str, "os.PathLike[str]"]] = None,
        loupe_binary: Optional[Union[str, "os.PathLike[str]"]] = None,
        local_url: Optional[str] = None,
        licence: Optional[Union[str, "os.PathLike[str]"]] = None,
        reference_source: Optional[ReferenceSource] = None,
        temp_dir: Optional[Union[str, "os.PathLike[str]"]] = None,
        templates: Sequence[Union[str, "os.PathLike[str]"]] = (),
        auto_approve: bool = False,
        licence_server_binary: Optional[Union[str, "os.PathLike[str]"]] = None,
        licence_server_pass: Optional[Union[str, "os.PathLike[str]"]] = None,
        licence_server_main_licence: Optional[Union[str, "os.PathLike[str]"]] = None,
        licence_server_state_dir: Optional[Union[str, "os.PathLike[str]"]] = None,
    ) -> None:
        mode = (mode or os.environ.get("UNFORGED_MODE") or "hosted").lower()
        if mode == "online":
            mode = "hosted"
        if mode not in MODES:
            raise ValueError(f"mode must be 'hosted' or 'offline', not {mode!r}")
        self.mode = mode
        self.nib: Union[HostedNib, OfflineNib]
        self.licensing: Licensing
        if mode == "offline":
            server = LicenceServer(
                binary=os.fspath(licence_server_binary) if licence_server_binary else None,
                server_pass=licence_server_pass,
                main_licence=licence_server_main_licence,
                state_dir=os.fspath(licence_server_state_dir) if licence_server_state_dir else None,
                timeout=timeout,
                temp_dir=os.fspath(temp_dir) if temp_dir else None,
            )
            self.licensing = Licensing(server=server)
            self.nib = OfflineNib(
                binary=os.fspath(binary) if binary else None,
                licence=os.fspath(licence) if licence else None,
                reference_source=reference_source or os.environ.get("UNFORGED_REFERENCE_SOURCE"),
                temp_dir=os.fspath(temp_dir) if temp_dir else None,
                templates=[os.fspath(t) for t in templates],
                auto_approve=auto_approve,
                timeout=timeout,
            )
            self.loupe = Loupe(
                local=Transport(
                    api_key or os.environ.get("UNFORGED_API_KEY") or "",
                    local_url or os.environ.get("UNFORGED_LOCAL_URL") or DEFAULT_LOCAL_URL,
                    api_version=api_version or os.environ.get("UNFORGED_API_VERSION"),
                    timeout=timeout or 60.0,
                    max_retries=max_retries,
                ),
                binary=os.fspath(loupe_binary) if loupe_binary else None,
                licence=os.fspath(licence) if licence else None,
                temp_dir=os.fspath(temp_dir) if temp_dir else None,
                timeout=timeout,
            )
            self._http: Optional[Transport] = None
            self._folio: Optional[HostedFolio] = None
            self._platform: Optional[Platform] = None
            self._sig: Optional[HostedSig] = None
            return
        key = api_key or os.environ.get("UNFORGED_API_KEY")
        if not key:
            raise errors.AuthenticationError(
                "no API key: pass api_key= or set UNFORGED_API_KEY", code="unauthorized"
            )
        url = base_url or os.environ.get("UNFORGED_BASE_URL") or base_url_for(
            region or os.environ.get("UNFORGED_REGION")
        )
        self._http = Transport(
            key,
            url,
            api_version=api_version or os.environ.get("UNFORGED_API_VERSION"),
            org=org,
            timeout=timeout or 60.0,
            max_retries=max_retries,
        )
        self.nib = HostedNib(self._http)
        self.loupe = Loupe(http=self._http)
        self._folio = HostedFolio(self._http)
        self._platform = Platform(self._http)
        self._sig = HostedSig(self._http)
        self.licensing = Licensing(http=self._http)

    @property
    def folio(self) -> HostedFolio:
        """Folio: file records and keep them as long as their retention class says (online only)."""
        if self._folio is None:
            raise errors.NotSupportedError(OFFLINE_MESSAGE)
        return self._folio

    @property
    def sig(self) -> HostedSig:
        """sig: send documents to be signed and download the signed copies (online only)."""
        if self._sig is None:
            raise errors.NotSupportedError("Signing happens online, so sig isn't available offline")
        return self._sig

    @property
    def platform(self) -> Platform:
        """API keys, the audit log and the API's status (online only)."""
        if self._platform is None:
            raise errors.NotSupportedError(
                "API keys and the audit log belong to your Unforged account, so they're online only"
            )
        return self._platform

    @classmethod
    def offline(cls, **kwargs: Any) -> "Unforged":
        """``Unforged(mode="offline", ...)``."""
        return cls(mode="offline", **kwargs)

    @property
    def base_url(self) -> Optional[str]:
        """The API host in use (online only)."""
        return self._http.base_url if self._http else None

    def __repr__(self) -> str:
        where = self.base_url if self._http else getattr(self.nib, "binary", "") or ""
        return f"Unforged(mode={self.mode!r}, {where})"
