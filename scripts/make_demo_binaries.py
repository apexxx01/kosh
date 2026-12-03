#!/usr/bin/env python3
"""Generate the demo .docx files for src/kosh/demo/semester/docs (stdlib only, idempotent).

Usage: python3 scripts/make_demo_binaries.py
"""
import os
import zipfile
from xml.sax.saxutils import escape

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(ROOT, "src", "kosh", "demo", "semester", "docs")

CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>
</Types>"""

RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>
</Relationships>"""


def paragraph_xml(text, bold=False):
    rpr = "<w:rPr><w:b/></w:rPr>" if bold else ""
    return ('<w:p><w:r>%s<w:t xml:space="preserve">%s</w:t></w:r></w:p>'
            % (rpr, escape(text)))


def document_xml(paragraphs):
    body = "".join(paragraph_xml(t, b) for t, b in paragraphs)
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            '<w:body>%s</w:body></w:document>' % body)


def core_xml(title, author):
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
            'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
            '<dc:title>%s</dc:title><dc:creator>%s</dc:creator>'
            '<dcterms:created xsi:type="dcterms:W3CDTF">2024-11-01T10:00:00Z</dcterms:created>'
            '</cp:coreProperties>' % (escape(title), escape(author)))


def write_docx(path, title, author, paragraphs):
    # Fixed timestamps so repeated runs produce identical bytes.
    parts = [
        ("[Content_Types].xml", CONTENT_TYPES),
        ("_rels/.rels", RELS),
        ("word/document.xml", document_xml(paragraphs)),
        ("docProps/core.xml", core_xml(title, author)),
    ]
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in parts:
            info = zipfile.ZipInfo(name, date_time=(2024, 11, 1, 10, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, data.encode("utf-8"))


PROPOSAL = [
    ("Group Project Proposal: Campus Lost & Found Portal", True),
    ("Northfield Institute of Technology, Department of Computer Science, Semester 1", False),
    ("Team: Riya Menon, Neha Sharma, Dev Patel. Course: Introduction to Computing Projects", False),
    ("1. Problem statement", True),
    ("Every week, students at Northfield lose water bottles, ID cards, calculators and umbrellas. At present, found items are handed over to the security desk or posted in scattered WhatsApp groups, and owners rarely get them back. There is no single place to look.", False),
    ("2. Proposed solution", True),
    ("We propose a simple web portal where anyone can post a found item with a photo, a short description and the place where it was found. Owners can search the listings using plain words, for example blue umbrella near library, and get the closest matches first.", False),
    ("3. Key features", True),
    ("Post a found or lost item with photo, category and location.", False),
    ("Keyword search tolerant of small spelling mistakes.", False),
    ("Email notification when a matching item is posted.", False),
    ("Simple verification question so that only the real owner can claim an item.", False),
    ("Admin view for the security desk to mark items as returned.", False),
    ("4. Technology plan", True),
    ("Backend in Python with Flask and SQLite, frontend in plain HTML and CSS. The search module will use word matching with ranking, so that short and precise descriptions rank above long rambling ones. We plan to package the project in a container so that it runs the same on every laptop.", False),
    ("5. Work division and timeline", True),
    ("Riya: search and matching logic. Neha: frontend pages. Dev: database, backend and deployment.", False),
    ("Week 1: finalise requirements and wireframes. Weeks 2-3: build core features. Week 4: testing with 50 sample listings. Week 5: presentation and demo.", False),
    ("6. Expected outcome", True),
    ("A working prototype that can be demonstrated to the hostel office and the security desk, and a short report describing the search approach and its limitations.", False),
]

COVER_LETTER = [
    ("Riya Menon", True),
    ("Room 214, B-Block, Northfield Institute of Technology", False),
    ("riya.menon@northfield.example.edu", False),
    ("2 November 2024", False),
    ("The Hiring Manager, BrightLeaf Systems", False),
    ("Subject: Application for Summer Intern, Backend", True),
    ("Dear Hiring Manager,", False),
    ("I am a first-year Computer Science student at Northfield Institute of Technology, and I am writing to apply for the Summer Intern position in backend development at BrightLeaf Systems.", False),
    ("This semester I studied data structures and algorithms, including recursion, linked lists, binary search and merge sort. I applied them in a group project, a Campus Lost & Found Portal, where I wrote the search and matching module in Python and tested it on fifty sample listings. Our team presented it at the intra-college hackathon and won the second prize.", False),
    ("I am also an active member of the college Coding Club. I helped organise registration for a machine learning workshop and I am learning to use Docker to package projects. I enjoy breaking a problem into small parts, writing tests, and explaining my solution to teammates.", False),
    ("I am a quick learner, comfortable with Python, C, SQL basics and Git, and I can commit full time during the summer break. I would be grateful for the opportunity to learn from your engineers and contribute to real projects.", False),
    ("I have attached my resume. Thank you for your time and consideration.", False),
    ("Sincerely,", False),
    ("Riya Menon", False),
]

DOCS = [
    ("project-proposal.docx", "Campus Lost & Found Portal - Project Proposal", "Riya Menon", PROPOSAL),
    ("internship-cover-letter.docx", "Internship Cover Letter - BrightLeaf Systems", "Riya Menon", COVER_LETTER),
]


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    for filename, title, author, paragraphs in DOCS:
        path = os.path.join(OUT_DIR, filename)
        write_docx(path, title, author, paragraphs)
        print("wrote", os.path.relpath(path, ROOT))


if __name__ == "__main__":
    main()
