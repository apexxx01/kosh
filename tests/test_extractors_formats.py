from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import io
import time
import unittest
import zipfile

from kosh import extractors as ex  # noqa: F401  (registers every extractor)
from kosh.ext_email import extract_eml, extract_mbox
from kosh.ext_office import extract_docx, extract_html, html_to_text
from kosh.model import EMPTY, SKIPPED, Skip
from kosh.reader import RawFile
from kosh.registry import extractors


def raw(data: bytes) -> RawFile:
    return RawFile(data=data, size=len(data), mtime=0.0, truncated=False, changed=False)


EML_PLAIN = (
    b"From: Alice <alice@example.com>\r\n"
    b"To: Bob <bob@example.com>\r\n"
    b"Date: Tue, 02 Jan 2024 10:30:00 +0000\r\n"
    b"Subject: Quarterly budget\r\n"
    b"Content-Type: text/plain; charset=utf-8\r\n"
    b"\r\n"
    b"Hello Bob,\r\nthe budget is attached.\r\n"
)


class EmlTests(unittest.TestCase):
    def test_plain(self) -> None:
        docs = extract_eml("a.eml", raw(EML_PLAIN))
        self.assertEqual(len(docs), 1)
        d = docs[0]
        self.assertEqual(d.kind, "email")
        self.assertEqual(d.title, "Quarterly budget")
        self.assertEqual(d.meta["subject"], "Quarterly budget")
        self.assertIn("alice@example.com", d.meta["from"])
        self.assertEqual(d.meta["date"], "Tue, 02 Jan 2024 10:30:00 +0000")
        self.assertEqual(d.date, 1704191400.0)
        self.assertTrue(d.text.startswith("Subject: "))
        self.assertIn("\nFrom: Alice <alice@example.com>\nTo: Bob", d.text)
        self.assertIn("\n\nHello Bob,\nthe budget is attached.", d.text)

    def test_bad_date_is_none(self) -> None:
        data = b"From: a@b.c\nDate: not a date\nSubject: x\n\nhi\n"
        d = extract_eml("a.eml", raw(data))[0]
        self.assertIsNone(d.date)
        self.assertEqual(d.meta["date"], "not a date")

    def test_no_subject_and_empty_body_still_indexed(self) -> None:
        d = extract_eml("a.eml", raw(b"From: a@b.c\nTo: d@e.f\n\n"))[0]
        self.assertEqual(d.title, "(no subject)")
        self.assertIn("From: a@b.c", d.text)

    def test_multipart_alternative_prefers_plain(self) -> None:
        data = (
            b"From: a@b.c\nSubject: Alt\nMIME-Version: 1.0\n"
            b'Content-Type: multipart/alternative; boundary="XX"\n\n'
            b"--XX\nContent-Type: text/plain; charset=utf-8\n\nPLAINBODY words\n"
            b"--XX\nContent-Type: text/html; charset=utf-8\n\n<p>HTMLBODY words</p>\n"
            b"--XX--\n"
        )
        d = extract_eml("a.eml", raw(data))[0]
        self.assertIn("PLAINBODY", d.text)
        self.assertNotIn("HTMLBODY", d.text)

    def test_attachment_is_skipped(self) -> None:
        data = (
            b"From: a@b.c\nSubject: Att\nMIME-Version: 1.0\n"
            b'Content-Type: multipart/mixed; boundary="XX"\n\n'
            b"--XX\nContent-Type: text/plain\n\nthe real body\n"
            b"--XX\nContent-Type: text/plain\nContent-Disposition: attachment; filename=n.txt\n\nSECRETATTACH\n"
            b"--XX--\n"
        )
        d = extract_eml("a.eml", raw(data))[0]
        self.assertIn("the real body", d.text)
        self.assertNotIn("SECRETATTACH", d.text)

    def test_html_only_email_converted(self) -> None:
        data = (
            b"From: a@b.c\nSubject: News\nMIME-Version: 1.0\n"
            b"Content-Type: text/html; charset=utf-8\n\n"
            b"<html><head><style>p{color:red}</style></head>"
            b"<body><p>Hello <b>world</b></p><p>Second&amp;third</p></body></html>\n"
        )
        d = extract_eml("a.eml", raw(data))[0]
        self.assertIn("Hello world", d.text)
        self.assertIn("Second&third", d.text)
        self.assertNotIn("<p>", d.text)
        self.assertNotIn("color:red", d.text)

    def test_bad_charset_label(self) -> None:
        data = (
            b"From: a@b.c\nSubject: Caf\xc3\xa9\nMIME-Version: 1.0\n"
            b"Content-Type: text/plain; charset=bogus-9000\n"
            b"Content-Transfer-Encoding: 8bit\n\n"
            b"caf\xc3\xa9 au lait\n"
        )
        d = extract_eml("a.eml", raw(data))[0]
        self.assertIn("café au lait", d.text)

    def test_wrong_ascii_label_with_cp1252_bytes(self) -> None:
        data = (
            b"From: a@b.c\nSubject: s\nMIME-Version: 1.0\n"
            b"Content-Type: text/plain; charset=us-ascii\n"
            b"Content-Transfer-Encoding: 8bit\n\n"
            b"na\xefve \x93quoted\x94\n"
        )
        d = extract_eml("a.eml", raw(data))[0]
        self.assertIn("naïve", d.text)
        self.assertNotIn("�", d.text)

    def test_encoded_subject(self) -> None:
        data = b"From: a@b.c\nSubject: =?utf-8?q?Caf=C3=A9_menu?=\n\nbody\n"
        d = extract_eml("a.eml", raw(data))[0]
        self.assertEqual(d.title, "Café menu")

    def test_not_an_email(self) -> None:
        for data in (b"\n\n", b"just some words with no headers at all\n"):
            with self.assertRaises(Skip) as cm:
                extract_eml("a.eml", raw(data))
            self.assertEqual(cm.exception.status, SKIPPED)
            self.assertEqual(cm.exception.code, "corrupt")


def _msg(n: int, body: str) -> bytes:
    return (
        "From sender%d@example.com Mon Jan  1 00:00:00 2024\n"
        "From: Sender %d <sender%d@example.com>\n"
        "To: me@example.com\n"
        "Date: Mon, 01 Jan 2024 00:00:0%d +0000\n"
        "Subject: Message number %d\n"
        "\n%s\n\n" % (n, n, n, n, n, body)
    ).encode("utf-8")


class MboxTests(unittest.TestCase):
    def test_three_messages_with_escaped_from(self) -> None:
        data = _msg(1, "first body") + _msg(2, "line one\n>From the desk of Bob\nline three") + _msg(3, "third")
        docs = extract_mbox("m.mbox", raw(data))
        self.assertEqual([d.sub_id for d in docs], ["1", "2", "3"])
        self.assertEqual([d.title for d in docs], ["Message number %d" % i for i in (1, 2, 3)])
        self.assertIn("\nFrom the desk of Bob\n", docs[1].text)
        self.assertNotIn(">From", docs[1].text)
        self.assertTrue(all(d.kind == "email" for d in docs))
        self.assertTrue(all(not d.warnings for d in docs))
        self.assertIn("first body", docs[0].text)
        self.assertNotIn("third", docs[1].text)

    def test_garbage_message_gives_warning_on_first_doc(self) -> None:
        data = (
            _msg(1, "good one")
            + b"From garbage@example.com Mon Jan  1 00:00:00 2024\n\n\n"
            + _msg(3, "good three")
        )
        docs = extract_mbox("m.mbox", raw(data))
        self.assertEqual([d.sub_id for d in docs], ["1", "3"])
        self.assertEqual(docs[0].warnings, [("corrupt", "1 message(s) could not be parsed")])
        self.assertEqual(docs[1].warnings, [])

    def test_no_messages(self) -> None:
        for data in (b"this is not a mailbox\n", b"   \n\n"):
            with self.assertRaises(Skip) as cm:
                extract_mbox("m.mbox", raw(data))
            self.assertEqual(cm.exception.status, SKIPPED)
            self.assertEqual(cm.exception.code, "corrupt")
            self.assertIn("no messages", cm.exception.detail)

    def test_many_messages_fast(self) -> None:
        data = b"".join(_msg(i % 10, "body %d" % i) for i in range(60))
        start = time.time()
        docs = extract_mbox("m.mbox", raw(data))
        self.assertEqual(len(docs), 60)
        self.assertEqual(docs[-1].sub_id, "60")
        self.assertLess(time.time() - start, 5.0)


class HtmlTests(unittest.TestCase):
    def test_strips_script_style_keeps_title(self) -> None:
        html = (
            "<html><head><title>My &amp; Page</title><style>body{x:y}</style></head>"
            "<body><script>var secret = 1;</script><h1>Heading</h1>"
            "<p>First para</p><p>Second&nbsp;para &copy;</p><noscript>enable js</noscript>"
            "</body></html>"
        )
        text, title = html_to_text(html)
        self.assertEqual(title, "My & Page")
        self.assertIn("Heading", text)
        self.assertIn("First para", text)
        self.assertIn("©", text)
        for bad in ("secret", "body{x:y}", "enable js", "My & Page"):
            self.assertNotIn(bad, text)

    def test_block_elements_make_lines(self) -> None:
        text, _ = html_to_text("<div>one</div><div>two<br>three</div><ul><li>a</li><li>b</li></ul>")
        lines = [ln for ln in text.split("\n") if ln]
        self.assertEqual(lines, ["one", "two", "three", "a", "b"])

    def test_whitespace_collapsed(self) -> None:
        text, _ = html_to_text("<p>a     b\n\n   c</p><p></p><p></p><p></p><p>d</p>")
        self.assertEqual(text, "a b c\n\nd")

    def test_malformed_html_does_not_raise(self) -> None:
        for html in (
            "<p>unclosed <b>bold <i>x",
            "a < b and c > d <<<>>> <div",
            "<html><head><title>T",
            "<script>never closed",
            "</p></div></span>stray closers",
            "<a href='x>broken",
            "<!-- unterminated comment",
            "&#xZZ; &bogus; &#99999999999;",
        ):
            text, _title = html_to_text(html)
            self.assertIsInstance(text, str)

    def test_stray_lt_keeps_text(self) -> None:
        text, _ = html_to_text("<p>1 < 2 and 3 > 2</p>")
        self.assertIn("2 and 3", text)

    def test_extractor_title_and_kind(self) -> None:
        data = b"<html><head><title>Hello Title</title></head><body><p>content here</p></body></html>"
        d = extract_html("p.html", raw(data))[0]
        self.assertEqual(d.kind, "web")
        self.assertEqual(d.title, "Hello Title")
        self.assertEqual(d.text, "content here")

    def test_title_falls_back_to_heading_then_first_line(self) -> None:
        d = extract_html("p.htm", raw(b"<body><p>intro</p><h2>The Heading</h2></body>"))[0]
        self.assertEqual(d.title, "The Heading")
        d = extract_html("p.htm", raw(b"<body><p>just a line</p></body>"))[0]
        self.assertEqual(d.title, "just a line")

    def test_meta_charset_honoured(self) -> None:
        data = b'<html><head><meta charset="iso-8859-2"></head><body>\xb1\xe6</body></html>'
        d = extract_html("p.html", raw(data))[0]
        self.assertEqual(d.text, "ąć")

    def test_cp1252_fallback(self) -> None:
        d = extract_html("p.html", raw(b"<p>caf\xe9 \x93hi\x94</p>"))[0]
        self.assertIn("café", d.text)

    def test_empty_html(self) -> None:
        with self.assertRaises(Skip) as cm:
            extract_html("p.html", raw(b"<html><head><title>t</title></head><body><script>x</script></body></html>"))
        self.assertEqual(cm.exception.status, EMPTY)
        self.assertEqual(cm.exception.code, "whitespace_only")


W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def make_docx(body_xml: str, title: str = "", with_document: bool = True) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        if with_document:
            zf.writestr(
                "word/document.xml",
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<w:document xmlns:w="%s"><w:body>%s</w:body></w:document>' % (W, body_xml),
            )
        if title:
            zf.writestr(
                "docProps/core.xml",
                '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties"'
                ' xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>%s</dc:title></cp:coreProperties>' % title,
            )
    return buf.getvalue()


def para(*runs: str) -> str:
    return "<w:p>" + "".join("<w:r><w:t>%s</w:t></w:r>" % r for r in runs) + "</w:p>"


class DocxTests(unittest.TestCase):
    def test_minimal_text_and_first_paragraph_title(self) -> None:
        data = make_docx(para("Annual ", "report") + para("Second paragraph"))
        d = extract_docx("a.docx", raw(data))[0]
        self.assertEqual(d.kind, "doc")
        self.assertEqual(d.text, "Annual report\nSecond paragraph")
        self.assertEqual(d.title, "Annual report")

    def test_core_title_wins(self) -> None:
        data = make_docx(para("Body text"), title="Official Title")
        d = extract_docx("a.docx", raw(data))[0]
        self.assertEqual(d.title, "Official Title")

    def test_tab_and_break(self) -> None:
        xml = "<w:p><w:r><w:t>a</w:t><w:tab/><w:t>b</w:t><w:br/><w:t>c</w:t></w:r></w:p>"
        d = extract_docx("a.docx", raw(make_docx(xml)))[0]
        self.assertEqual(d.text, "a\tb\nc")

    def test_table_text(self) -> None:
        xml = (
            para("Before")
            + "<w:tbl><w:tr><w:tc>" + para("Cell A1") + "</w:tc><w:tc>" + para("Cell B1") + "</w:tc></w:tr>"
            + "<w:tr><w:tc>" + para("Cell A2") + "</w:tc><w:tc>" + para("Cell B2") + "</w:tc></w:tr></w:tbl>"
            + para("After")
        )
        d = extract_docx("a.docx", raw(make_docx(xml)))[0]
        for cell in ("Cell A1", "Cell B1", "Cell A2", "Cell B2", "Before", "After"):
            self.assertIn(cell, d.text)

    def test_nested_textbox_not_duplicated(self) -> None:
        xml = "<w:p><w:r><w:t>outer</w:t></w:r><w:r><w:txbxContent>%s</w:txbxContent></w:r></w:p>" % para("boxed")
        d = extract_docx("a.docx", raw(make_docx(xml)))[0]
        self.assertEqual(d.text.count("boxed"), 1)
        self.assertEqual(d.text.count("outer"), 1)

    def test_bad_zip(self) -> None:
        with self.assertRaises(Skip) as cm:
            extract_docx("a.docx", raw(b"PK\x03\x04" + b"\x00garbage" * 50))
        self.assertEqual(cm.exception.status, SKIPPED)
        self.assertEqual(cm.exception.code, "corrupt")
        self.assertIn("damaged zip", cm.exception.detail)

    def test_missing_document_xml(self) -> None:
        with self.assertRaises(Skip) as cm:
            extract_docx("a.docx", raw(make_docx("", with_document=False)))
        self.assertEqual(cm.exception.code, "corrupt")

    def test_bad_xml(self) -> None:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("word/document.xml", "<w:document><unclosed>")
        with self.assertRaises(Skip) as cm:
            extract_docx("a.docx", raw(buf.getvalue()))
        self.assertEqual(cm.exception.code, "corrupt")

    def test_empty_document(self) -> None:
        with self.assertRaises(Skip) as cm:
            extract_docx("a.docx", raw(make_docx(para(""))))
        self.assertEqual(cm.exception.status, EMPTY)


class RegistryTests(unittest.TestCase):
    def test_all_registered(self) -> None:
        for ext in (".eml", ".mbox", ".html", ".htm", ".docx"):
            self.assertIn(ext, extractors, ext)
            self.assertIsNotNone(extractors.get(ext))

    def test_dispatch_through_registry(self) -> None:
        fn = extractors.get(".eml")
        self.assertEqual(fn("x.eml", raw(EML_PLAIN))[0].title, "Quarterly budget")


if __name__ == "__main__":
    unittest.main()
