"""Answers, privacy scan, versions and dates: the features beyond search."""
import os
import shutil
import tempfile
import unittest

from kosh import insight
from kosh.engine import Engine

HERE = os.path.dirname(os.path.abspath(__file__))
OFFICE = os.path.join(HERE, "..", "src", "kosh", "demo", "office")


def engine_for(files):
    d = tempfile.mkdtemp()
    for name, text in files.items():
        p = os.path.join(d, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
    e = Engine(d, persist=False)
    e.refresh(save=False)
    return e, d


class OfficeDemo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.e = Engine(OFFICE, persist=False)
        cls.e.refresh(save=False)

    def test_answers_copy_the_sentence_with_its_line(self):
        a = insight.answer(self.e, "When is GSTR-3B due?")
        self.assertEqual(a["type"], "date")
        self.assertIn("20 December 2026", a["answer"]["text"])
        self.assertTrue(a["answer"]["path"].endswith("gst-notes.md"))
        s, t = a["answer"]["span"]
        self.assertEqual(a["answer"]["text"][s:t], "20 December 2026")

    def test_money_question_finds_the_amount(self):
        a = insight.answer(self.e, "What is the late fee for a belated return?")
        self.assertIn("Rs 5,000", a["answer"]["text"])

    def test_abbreviations_do_not_split_sentences(self):
        a = insight.answer(self.e, "When is the Kapoor draft report due?")
        self.assertTrue(a["answer"]["text"].startswith("Draft report to be shared with Dr. Anjali Kapoor"))

    def test_privacy_scan_finds_and_masks(self):
        p = insight.privacy(self.e)
        counts = {d["code"]: d["count"] for d in p["detectors"]}
        for code in ("aadhaar", "pan", "card", "secret", "bank"):
            self.assertGreater(counts[code], 0, code)
        shown = " ".join(f["masked"] for r in p["files"] for f in r["findings"])
        self.assertNotIn("ZZZPZ9999Z", shown)          # never repeats the full value
        self.assertNotIn("Grain@2026demo", shown)
        self.assertNotIn("4111 1111 1111 1111", shown)
        self.assertEqual(p["files"][0]["path"], "clients/sharma-traders/kyc-notes.txt")

    def test_versions_group_the_engagement_letters(self):
        v = insight.versions(self.e)
        self.assertEqual(len(v["groups"]), 1)
        paths = [m["path"] for m in v["groups"][0]["members"]]
        self.assertEqual(paths[0], "clients/sharma-traders/engagement-letter-FINAL.md")
        self.assertEqual(len(paths), 3)
        self.assertLess(v["candidate_pairs"], v["all_pairs"])

    def test_dates_roll_into_next_year_and_flag_deadlines(self):
        d = insight.dates(self.e)
        texts = {i["text"]: i for i in d["items"]}
        jan = [i for t, i in texts.items() if "10 January" in t][0]
        self.assertEqual(jan["date"], "2027-01-10")
        tds = [i for t, i in texts.items() if "TDS returns are due" in t][0]
        self.assertTrue(tds["deadline"])


class Validators(unittest.TestCase):
    def test_checksums_cut_false_alarms(self):
        e, d = engine_for({"a.txt": "Order 1234 5678 9012 shipped. Card 4111 1111 1111 1112 failed. Aadhaar 9999 9999 9999 ok.\n"})
        try:
            counts = {x["code"]: x["count"] for x in insight.privacy(e)["detectors"]}
            self.assertEqual(counts["card"], 0)       # fails Luhn
            self.assertEqual(counts["aadhaar"], 1)    # 999999999999 passes Verhoeff
        finally:
            shutil.rmtree(d)

    def test_no_answer_is_said_plainly(self):
        e, d = engine_for({"a.txt": "Shopping list: milk, bread, eggs.\n"})
        try:
            a = insight.answer(e, "When is the physics exam?")
            self.assertIsNone(a["answer"])
            self.assertTrue(a["reason"])
            self.assertIsNone(insight.answer(e, "")["answer"])
        finally:
            shutil.rmtree(d)

    def test_unrelated_files_are_not_versions(self):
        e, d = engine_for({"a.md": "Recursion is when a function calls itself on a smaller input until a base case stops it. " * 3,
                           "b.md": "Inflation is the rate at which the general level of prices for goods and services rises. " * 3})
        try:
            self.assertEqual(insight.versions(e)["groups"], [])
        finally:
            shutil.rmtree(d)

    def test_results_are_cached_per_index_version(self):
        e, d = engine_for({"a.txt": "email me at someone@example.com\n"})
        try:
            self.assertIs(insight.privacy(e), insight.privacy(e))
        finally:
            shutil.rmtree(d)


if __name__ == "__main__":
    unittest.main()
