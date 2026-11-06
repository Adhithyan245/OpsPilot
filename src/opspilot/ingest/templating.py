"""Deterministic log templating and level extraction (vectorised, RE2 regexes)."""
from __future__ import annotations

import hashlib

import pyarrow as pa
import pyarrow.compute as pc

# Order matters: specific patterns before the generic number mask.
_MASKS = [
    (r"eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+", "<JWT>"),
    (r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", "<UUID>"),
    (r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?(?:Z|[+-]\d{2}:?\d{2})?", "<TS>"),
    (r"\d{2}/[A-Za-z]{3}/\d{4}:\d{2}:\d{2}:\d{2}(?: [+-]\d{4})?", "<TS>"),
    (r"\b\d{2}:\d{2}:\d{2}(?:\.\d+)?\b", "<TS>"),
    (r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", "<EMAIL>"),
    (r"\b\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?\b", "<IP>"),
    (r"\b0x[0-9a-fA-F]+\b", "<HEX>"),
    (r"\b[0-9a-fA-F]{12,}\b", "<HEX>"),
    (r"\b\d+(?:\.\d+)?", "<NUM>"),
    (r"\s+", " "),
]
_MAX_TEMPLATE_LEN = 300

# Structured levels in Java/Spring (" INFO 1 ---"), go-kit ("level=error"), etc.
_LEVEL_RE = (r"(?:(?i:level)=\"?(?P<kv>(?i:trace|debug|info|warn|warning|error|fatal|critical))\b"
             r"|\b(?P<word>TRACE|DEBUG|INFO|WARN|WARNING|ERROR|FATAL|CRITICAL|SEVERE)\b)")


def template_messages(messages: pa.Array) -> pa.Array:
    """Return a masked template string for each message."""
    out = pc.fill_null(messages.cast(pa.string()), "")
    for pattern, repl in _MASKS:
        out = pc.replace_substring_regex(out, pattern=pattern, replacement=repl)
    out = pc.utf8_trim_whitespace(out)
    out = pc.utf8_slice_codeunits(out, 0, _MAX_TEMPLATE_LEN)
    return out


def template_id(service: str, template: str) -> str:
    return "T" + hashlib.sha1(f"{service}|{template}".encode()).hexdigest()[:10]


def extract_level(messages: pa.Array) -> pa.Array:
    """Best-effort level parsed from free text. Parsed levels are UNTRUSTED."""
    s = pc.fill_null(messages.cast(pa.string()), "")
    ext = pc.extract_regex(s, pattern=_LEVEL_RE)
    kv = pc.struct_field(ext, "kv")
    word = pc.struct_field(ext, "word")
    lvl = pc.if_else(pc.greater(pc.utf8_length(pc.fill_null(kv, "")), 0), kv, word)
    lvl = pc.utf8_upper(lvl)
    lvl = pc.if_else(pc.equal(pc.fill_null(lvl, ""), ""), pa.scalar(None, pa.string()), lvl)
    return pc.replace_substring(lvl, "WARNING", "WARN")
