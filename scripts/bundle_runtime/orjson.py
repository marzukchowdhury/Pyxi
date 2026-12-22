"""Stands in for orjson in the installer, on Python's own json.

orjson up to 3.13.0 has unfixed memory-safety bugs (CVE-2026-120506, CVE-2026-111186,
CVE-2026-111182, CVE-2026-111189; no fixed release as of 22 December 2026). Pyxi never calls it:
langgraph-sdk, the client for LangGraph's paid cloud, imports it at the top of its files, and
LangSmith's tracing uses it when it's there. So the real one stays out of what ships
(build_installer.py, STAND_INS) and this answers the import.

There is no ``Fragment`` on purpose: langsmith then falls back to its own json version.
When orjson has a fixed release, delete this file and its STAND_INS entry.
"""

from __future__ import annotations

import dataclasses
import datetime as _dt
import json as _json
import uuid as _uuid
from collections.abc import Callable
from enum import Enum
from typing import Any

JSONDecodeError = _json.JSONDecodeError
JSONEncodeError = TypeError

OPT_INDENT_2 = 1
OPT_NON_STR_KEYS = 4
OPT_SERIALIZE_NUMPY = 16
OPT_SORT_KEYS = 32
OPT_APPEND_NEWLINE = 1024


def loads(data: bytes | bytearray | memoryview | str, /) -> Any:
    return _json.loads(bytes(data) if isinstance(data, memoryview) else data)


def dumps(obj: Any, /, default: Callable[[Any], Any] | None = None, option: int | None = None) -> bytes:
    flags = option or 0

    def plain(o: Any) -> Any:
        if dataclasses.is_dataclass(o) and not isinstance(o, type):
            return {f.name: getattr(o, f.name) for f in dataclasses.fields(o)}
        if isinstance(o, (_dt.datetime, _dt.date, _dt.time)):
            return o.isoformat()
        if isinstance(o, _uuid.UUID):
            return str(o)
        if isinstance(o, Enum):
            return o.value
        if flags & OPT_SERIALIZE_NUMPY and hasattr(o, "tolist"):
            return o.tolist()
        if default is not None:
            return default(o)
        raise TypeError(f"Type is not JSON serializable: {type(o).__name__}")

    indent = 2 if flags & OPT_INDENT_2 else None
    text = _json.dumps(
        obj,
        default=plain,
        ensure_ascii=False,
        indent=indent,
        separators=None if indent else (",", ":"),
        sort_keys=bool(flags & OPT_SORT_KEYS),
    )
    return (text + "\n" if flags & OPT_APPEND_NEWLINE else text).encode("utf-8")
