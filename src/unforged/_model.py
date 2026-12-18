from __future__ import annotations

import collections.abc
import dataclasses
import sys
import typing
from typing import Any, Dict, Mapping, Type, TypeVar

T = TypeVar("T")

_hints: Dict[type, Dict[str, Any]] = {}


def _types(cls: type) -> Dict[str, Any]:
    if cls not in _hints:
        _hints[cls] = typing.get_type_hints(cls, vars(sys.modules[cls.__module__]))
    return _hints[cls]


def _convert(tp: Any, v: Any) -> Any:
    if v is None:
        return None
    origin = typing.get_origin(tp)
    args = typing.get_args(tp)
    if origin is typing.Union:
        inner = [a for a in args if a is not type(None)]
        return _convert(inner[0], v) if len(inner) == 1 else v
    if origin in (list, typing.List) and args:
        return [_convert(args[0], x) for x in v] if isinstance(v, list) else []
    if isinstance(tp, type) and dataclasses.is_dataclass(tp):
        return build(tp, v) if isinstance(v, Mapping) else None
    if tp is int and isinstance(v, (int, float)) and not isinstance(v, bool):
        return int(v)
    if tp is float and isinstance(v, (int, float)):
        return float(v)
    return v


def build(cls: Type[T], d: Mapping[str, Any]) -> T:
    """A dataclass from an API object: the fields it names, and the whole object in ``raw``."""
    hints = _types(cls)
    kw: Dict[str, Any] = {}
    for f in dataclasses.fields(cls):  # type: ignore[arg-type]
        if f.name == "raw":
            kw["raw"] = d
            continue
        if f.name in d:
            kw[f.name] = _convert(hints[f.name], d[f.name])
            if kw[f.name] is None and f.default is dataclasses.MISSING and f.default_factory is dataclasses.MISSING:  # type: ignore[misc]
                kw[f.name] = _empty(hints[f.name])
        elif f.default is dataclasses.MISSING and f.default_factory is dataclasses.MISSING:  # type: ignore[misc]
            kw[f.name] = _empty(hints[f.name])
    return cls(**kw)


def _empty(tp: Any) -> Any:
    origin = typing.get_origin(tp)
    if origin in (list, typing.List):
        return []
    if origin is typing.Union:
        return None
    if tp is str:
        return ""
    if tp is int:
        return 0
    if tp is float:
        return 0.0
    if tp is bool:
        return False
    if tp in (dict, Mapping) or origin in (dict, collections.abc.Mapping):
        return {}
    return None
