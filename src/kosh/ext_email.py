"""E-mail extractors: single messages (.eml) and mailboxes (.mbox)."""
from __future__ import annotations

import email
import email.policy
import email.utils
import re
from typing import List, Optional, Tuple

from .ext_office import html_to_text
from .model import SKIPPED, ExtractedDoc, Skip
from .reader import RawFile
from .registry import extractors
from .text import INVISIBLE_RE

_WS_RE = re.compile(r"\s+")
_FROM_LINE_RE = re.compile(rb"^From ", re.M)
_ESCAPED_FROM_RE = re.compile(rb"^>(>*From )", re.M)
_MAX_DEPTH = 20


class _NotAnEmail(Exception):
    pass


def _raw_header(msg: "email.message.Message", name: str) -> str:
    lname = name.lower()
    try:
        for key, value in msg.raw_items():
            if key.lower() == lname:
                return _WS_RE.sub(" ", str(value)).strip()
    except Exception:
        pass
    return ""


def _header(msg: "email.message.Message", name: str) -> str:
    try:
        value = msg.get(name)
        text = _WS_RE.sub(" ", str(value)).strip() if value is not None else ""
    except Exception:
        text = ""
    # Some Python versions blank out (or choke on) headers they cannot parse, such as a
    # bad Date:; keep the original string as written.
    return text or _raw_header(msg, name)


def _bytes_to_str(data: bytes) -> str:
    """Bytes of unknown charset -> text: UTF-8, then Windows-1252, then lossy UTF-8."""
    for enc in ("utf-8", "cp1252"):
        try:
            return data.decode(enc)
        except UnicodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _part_text(part: "email.message.Message") -> str:
    try:
        content = part.get_content()
        if isinstance(content, str):
            if "�" not in content:
                return content
            # The charset label lied (or was wrong); see if the raw bytes read better.
            payload = part.get_payload(decode=True)
            if isinstance(payload, bytes):
                alt = _bytes_to_str(payload)
                if alt.count("�") < content.count("�"):
                    return alt
            return content
    except (LookupError, UnicodeError):
        pass
    except Exception:
        pass
    try:
        payload = part.get_payload(decode=True)
    except Exception:
        return ""
    if isinstance(payload, bytes):
        return _bytes_to_str(payload)
    return ""


def _collect(part: "email.message.Message", plain: List[str], html: List[str], depth: int = 0) -> None:
    if depth > _MAX_DEPTH:
        return
    if part.is_multipart():
        for sub in part.get_payload():
            if hasattr(sub, "get_content_type"):
                _collect(sub, plain, html, depth + 1)
        return
    disposition = (part.get_content_disposition() or "").lower()
    if disposition == "attachment":
        return
    ctype = part.get_content_type()
    if ctype == "text/plain":
        plain.append(_part_text(part))
    elif ctype == "text/html":
        html.append(_part_text(part))


def _clean_body(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    text = INVISIBLE_RE.sub("", text)
    return text.strip()


def _body(msg: "email.message.Message") -> str:
    plain: List[str] = []
    html: List[str] = []
    _collect(msg, plain, html)
    body = _clean_body("\n\n".join(p for p in plain if p.strip()))
    if not body and html:
        pieces = [html_to_text(h)[0] for h in html]
        body = _clean_body("\n\n".join(p for p in pieces if p))
    return body


def _timestamp(date_header: str) -> Optional[float]:
    if not date_header:
        return None
    try:
        return email.utils.parsedate_to_datetime(date_header).timestamp()
    except Exception:
        return None


MAX_HEADER_LINE = 16 * 1024   # Python's header parser slows down sharply on giant header lines


def _cap_headers(data: bytes) -> Tuple[bytes, bool]:
    """Shorten absurdly long header lines (a 3 MB Subject took a minute to parse)."""
    m = re.search(rb"\r?\n\r?\n", data)
    end = m.start() if m else len(data)
    head = data[:end]
    if len(head) <= MAX_HEADER_LINE or all(len(l) <= MAX_HEADER_LINE for l in head.split(b"\n")):
        return data, False
    lines = [l[:MAX_HEADER_LINE] for l in head.split(b"\n")]
    return b"\n".join(lines) + data[end:], True


def _parse_message(data: bytes) -> ExtractedDoc:
    """One RFC 822 message -> ExtractedDoc. Raises _NotAnEmail if it has no headers."""
    data, capped = _cap_headers(data)
    msg = email.message_from_bytes(data, policy=email.policy.default)
    if not msg.keys():
        raise _NotAnEmail("no headers")
    sender = _header(msg, "From")
    to = _header(msg, "To")
    date = _header(msg, "Date")
    subject = _header(msg, "Subject")
    body = _body(msg)
    text = "Subject: %s\nFrom: %s\nTo: %s\nDate: %s\n\n%s" % (subject, sender, to, date, body)
    meta = {"from": sender, "to": to, "date": date, "subject": subject}
    return ExtractedDoc(
        text=text,
        title=subject or "(no subject)",
        kind="email",
        date=_timestamp(date),
        meta=meta,
        warnings=[("partial", "a header line over 16 KB was shortened")] if capped else [],
    )


@extractors.register(".eml", label="Email (.eml)", kind="email")
def extract_eml(path: str, raw: RawFile) -> List[ExtractedDoc]:
    try:
        return [_parse_message(raw.data)]
    except _NotAnEmail:
        raise Skip(SKIPPED, "corrupt", "not an email")
    except Exception as e:
        raise Skip(SKIPPED, "corrupt", "email could not be parsed: " + type(e).__name__)


def split_mbox(data: bytes) -> List[bytes]:
    """Split mbox bytes into raw messages (From_ line removed, '>From ' un-escaped)."""
    starts = [m.start() for m in _FROM_LINE_RE.finditer(data)]
    if not starts:
        return [data] if data.strip() else []
    chunks: List[bytes] = []
    if starts[0] > 0 and data[: starts[0]].strip():
        chunks.append(data[: starts[0]])  # stray text before the first From_ line
    bounds = starts + [len(data)]
    for i in range(len(starts)):
        chunk = data[bounds[i]:bounds[i + 1]]
        nl = chunk.find(b"\n")
        chunk = chunk[nl + 1:] if nl >= 0 else b""
        chunks.append(_ESCAPED_FROM_RE.sub(rb"\1", chunk))
    return chunks


@extractors.register(".mbox", label="Mailbox (.mbox)", kind="email")
def extract_mbox(path: str, raw: RawFile) -> List[ExtractedDoc]:
    try:
        chunks = split_mbox(raw.data)
    except Exception as e:
        raise Skip(SKIPPED, "corrupt", "mailbox could not be split: " + type(e).__name__)
    docs: List[ExtractedDoc] = []
    failures = 0
    for number, chunk in enumerate(chunks, start=1):
        try:
            doc = _parse_message(chunk)
        except Exception:
            failures += 1
            continue
        doc.sub_id = str(number)
        docs.append(doc)
    if not docs:
        raise Skip(SKIPPED, "corrupt", "no messages found")
    if failures:
        docs[0].warnings.append(("partial", "%d message(s) could not be parsed" % failures))
    return docs
