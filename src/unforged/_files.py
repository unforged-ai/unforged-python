from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import IO, Any, List, Optional, Tuple, Union


@dataclass(frozen=True)
class Url:
    """A file we fetch from your allowlisted URL (online only)."""

    url: str


@dataclass(frozen=True)
class PartName:
    """A file already uploaded with an earlier job, by the name it was sent under (for a signer match's ``from_job``)."""

    name: str


FileInput = Union[str, "os.PathLike[str]", bytes, bytearray, IO[bytes], Url]

ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,128}$")


def check_id(value: str, what: str) -> str:
    if not ID_PATTERN.fullmatch(value) or value in (".", ".."):
        raise ValueError(
            f"{what} {value!r} must be 1 to 128 letters, digits, '.', '_' or '-' (not '.' or '..')"
        )
    return value


def is_url(f: object) -> bool:
    return isinstance(f, Url) or (
        isinstance(f, str) and (f.startswith("https://") or f.startswith("http://"))
    )


def url_of(f: object) -> str:
    return f.url if isinstance(f, Url) else str(f)


def read(f: FileInput) -> Tuple[Optional[str], bytes]:
    """``(file name or None, bytes)`` for a local input."""
    if isinstance(f, (bytes, bytearray)):
        return None, bytes(f)
    if isinstance(f, (str, os.PathLike)):
        path = os.fspath(f)
        with open(path, "rb") as fh:
            return os.path.basename(path), fh.read()
    if hasattr(f, "read"):
        data = f.read()
        if isinstance(data, str):
            raise TypeError("open the file in binary mode ('rb')")
        name = getattr(f, "name", None)
        return (os.path.basename(name) if isinstance(name, str) else None), data
    raise TypeError(f"can't read a file from {type(f).__name__}")


def extension(data: bytes) -> str:
    """A file extension from the first bytes, for files we keep on disk."""
    if data.startswith(b"\x89PNG"):
        return ".png"
    if data.startswith(b"\xff\xd8"):
        return ".jpg"
    if data.startswith(b"%PDF"):
        return ".pdf"
    if data[:4] in (b"II*\x00", b"MM\x00*"):
        return ".tif"
    if data.startswith(b"PK\x03\x04"):
        return ".zip"
    return ".bin"


def local_path(f: FileInput) -> Optional[str]:
    """The path, when the input is a file on disk."""
    if isinstance(f, (str, os.PathLike)) and not is_url(f):
        return os.fspath(f)
    return None


def is_one(f: Any) -> bool:
    """A single file, rather than a list of them."""
    return isinstance(f, (str, bytes, bytearray, Url, os.PathLike)) or hasattr(f, "read")


def expand(refs: Any) -> List[FileInput]:
    """Files, with each folder replaced by the files directly inside it (in name order)."""
    items = [refs] if is_one(refs) else list(refs)
    out: List[FileInput] = []
    for f in items:
        path = local_path(f)
        if path is not None and os.path.isdir(path):
            out += sorted(
                os.path.join(path, n)
                for n in os.listdir(path)
                if not n.startswith(".") and os.path.isfile(os.path.join(path, n))
            )
        else:
            out.append(f)
    return out
