"""Example plug-in: search Rich Text (.rtf) files, as written by TextEdit and WordPad.

Run:  kosh serve ~/notes --plugin examples/plugins/rtf_extractor.py

The whole contract: register a function for an extension; it gets the file's path and bytes
and returns searchable text (or raises Skip to say why it couldn't).
"""
from __future__ import annotations

import re

from kosh.model import EMPTY, SKIPPED, ExtractedDoc, Skip
from kosh.registry import extractors

_GROUPS_TO_DROP = re.compile(r"\{\\(?:\*|fonttbl|colortbl|stylesheet|info|pict|header|footer)[^{}]*(?:\{[^{}]*\}[^{}]*)*\}")
_HEX = re.compile(r"\\'([0-9a-fA-F]{2})")
_UNICODE = re.compile(r"\\u(-?\d+)\??")
_BREAKS = re.compile(r"\\(?:par|line|tab)\b ?")
_CONTROL = re.compile(r"\\[a-zA-Z]+-?\d* ?|\\[^a-zA-Z]")


@extractors.register(".rtf", label="Rich Text (.rtf), example plug-in", kind="doc")
def extract_rtf(path, raw):
    text = raw.data.decode("latin-1")
    if not text.startswith("{\\rtf"):
        raise Skip(SKIPPED, "corrupt", "not an RTF file")
    text = _GROUPS_TO_DROP.sub("", text)
    text = _UNICODE.sub(lambda m: chr(int(m.group(1)) % 65536), text)
    text = _HEX.sub(lambda m: bytes([int(m.group(1), 16)]).decode("cp1252", "replace"), text)
    text = _BREAKS.sub("\n", text)
    text = _CONTROL.sub("", text).replace("{", "").replace("}", "")
    text = "\n".join(line.strip() for line in text.splitlines()).strip()
    if not text:
        raise Skip(EMPTY, "empty", "no text in this RTF file")
    return [ExtractedDoc(text=text, title=text.splitlines()[0][:120], kind="doc")]
