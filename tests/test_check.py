"""Offline acceptance checks. No client data, network, or third-party dependencies."""
import json
import runpy
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
CHECKER = ROOT / "skills" / "check-customer-answers" / "scripts" / "check.py"
module = runpy.run_path(str(CHECKER))
check = module["check"]
approved_records = module["approved_records"]
read_input = module["read_input"]
FEE = {"id": "fee", "label": "Visit fee", "answer": "$89."}


def compare(text, row=FEE, html=True):
    return check(json.dumps([row]), text, html)["results"][0]


def cli(*args):
    return subprocess.run(
        [sys.executable, "-I", "-B", str(CHECKER), *args],
        capture_output=True, encoding="utf-8", check=False, timeout=10,
    )


class AnswerCheck(unittest.TestCase):
    def test_demo_evidence_and_strict_mode(self):
        demo = cli("--demo", "--json")
        self.assertEqual(demo.returncode, 0, demo.stderr)
        report = json.loads(demo.stdout)
        self.assertEqual((report["checked"], report["needs_review"]), (5, 4))
        self.assertEqual([item["status"] for item in report["results"]],
                         ["changed", "matched", "changed", "missing", "conflict"])
        self.assertEqual([[e["answer_line"] for e in r["evidence"]] for r in report["results"]],
                         [[12], [14], [16], [], [18, 21]])
        self.assertEqual(cli("--demo", "--strict").returncode, 1)

    def test_explicit_paths(self):
        folder = CHECKER.parent.parent / "examples"
        output = cli(str(folder / "approved.json"), str(folder / "redesign.html"))
        self.assertEqual(output.returncode, 0)
        self.assertIn("Line 12  $119 per visit.", output.stdout)
        self.assertIn("Label not found.", output.stdout)

    def test_file_limits(self):
        class Reader:
            def read(self, size):
                return b"x" * size

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        with patch.object(Path, "open", return_value=Reader()):
            with self.assertRaisesRegex(ValueError, "MiB"):
                read_input(CHECKER, {".py"})

    def test_input_errors_stop(self):
        self.assertEqual(cli("--demo", "other.json").returncode, 2)
        self.assertEqual(cli("file.json", "https://example.invalid/").returncode, 2)
        self.assertEqual(cli().returncode, 2)

    def test_disallow_web_share_and_symlink(self):
        with self.assertRaises(ValueError):
            read_input(Path("https://example.invalid/abc.html"), {".html"})
        with patch.object(Path, "is_symlink", return_value=True):
            with self.assertRaisesRegex(ValueError, "regular"):
                read_input(CHECKER, {".py"})

    def test_markup_and_whitespace_variations(self):
        row = compare("<h2>VISIT&nbsp;FEE</h2>\r\n<p>\r\n  <b>$89</b>.</p>")
        self.assertEqual(row["status"], "matched")
        self.assertEqual(row["evidence"][0]["answer_line"], 3)

    def test_unchanged_duplicate(self):
        row = compare("<p>Visit fee: $89.</p><p>visit fee $89.</p>")
        self.assertEqual(row["status"], "matched")
        self.assertEqual(len(row["evidence"]), 2)

    def test_br_keeps_price_qualifiers_in_the_same_answer(self):
        for html in ["<p>Visit fee: $89.<br>First hour only.</p>",
                     "<h2>Visit fee</h2>\n<p>$89.<br/>First hour only.</p>",
                     "<p>Visit fee<br>$89.<br />First hour only.</p>"]:
            with self.subTest(page=html):
                row = compare(html)
                self.assertEqual(row["status"], "changed")
                self.assertEqual(row["evidence"][0]["excerpt"], "$89. First hour only.")

    def test_br_can_wrap_labels_and_answers(self):
        for html in ["<p>Visit<br>fee: $89.</p>", "<p>Visit fee<br>$89.</p>",
                     "<p>Visit fee:<br/>\n<strong>$89.</strong></p>"]:
            with self.subTest(page=html):
                self.assertEqual(compare(html)["status"], "matched")
        record = dict(FEE, answer="$89. First hour only.")
        page = "<p>Visit fee: $89.<br><br>First hour only.</p>"
        self.assertEqual(compare(page, record)["status"], "matched")

    def test_new_label_after_a_break_remains_independent(self):
        records = [FEE, {"id": "hours", "label": "Hours", "answer": "24/7"}]
        page = "<p>Visit fee: $89.<br>Hours: 24/7<br>\nVisit fee: $99.</p>"
        results = check(json.dumps(records), page)["results"]
        self.assertEqual([row["status"] for row in results], ["conflict", "matched"])
        self.assertEqual([h["label_line"] for h in results[0]["evidence"]], [1, 2])

    def test_changed_term_never_matches_a_substring(self):
        for text in ["$89. First visit only.", "$890.", "Not $89.", "$89", "$-89."]:
            with self.subTest(answer=text):
                self.assertEqual(compare(f"Visit fee: {text}")["status"], "changed")

    def test_label_boundaries(self):
        for text in ["Visit fees: $89.", "Other visit fee: $89.", "Visit feeX: $89."]:
            self.assertEqual(compare(text)["status"], "missing")

    def test_escapes_label_punctuation_and_keeps_other_words(self):
        record = {"id": "c", "label": "Cable (parts) + labor?", "answer": "Not included."}
        self.assertEqual(compare("Cable (parts) + labor? Not included.", record)["status"], "matched")

    def test_separate_hidden_blocks_and_scripts(self):
        for tag in ["style", "script", "template", "noscript", "svg", "iframe"]:
            markup = f"<{tag}>Visit fee: $89.</{tag}><p>Other text</p>"
            self.assertEqual(compare(markup)["status"], "missing")
        page = """<div hidden><div>Visit fee: $89.</div></div>
        <p aria-hidden="true">Visit fee: $79.</p>
        <p>Visit fee: $99.</p>"""
        row = compare(page)
        self.assertEqual(row["status"], "changed")
        self.assertEqual(row["evidence"][0]["answer_line"], 3)

    def test_headings_and_known_labels_do_not_become_an_answer(self):
        page = "<h2>Visit fee</h2><h3>Other heading</h3><p>Not applicable</p>"
        self.assertEqual(compare(page)["status"], "missing")
        records = [FEE, {"id": "hours", "label": "Hours", "answer": "24/7"}]
        results = check(json.dumps(records), "Visit fee\nHours: 24/7", False)["results"]
        self.assertEqual([row["status"] for row in results], ["missing", "matched"])
        self.assertIsNone(results[0]["evidence"][0]["answer_line"])

    def test_plain_text_preserves_line_numbers(self):
        row = compare("\n\nVisit fee\n\n$89.\n", html=False)
        self.assertEqual(row["status"], "matched")
        self.assertEqual(row["evidence"][0]["label_line"], 3)
        self.assertEqual(row["evidence"][0]["answer_line"], 5)

    def test_one_blank_is_a_conflict(self):
        row = compare("<p>Visit fee: $89.</p><h2>Visit fee</h2>")
        self.assertEqual(row["status"], "conflict")
        self.assertIsNone(row["evidence"][1]["answer_line"])

    def test_truncated_excerpts_are_compared_in_full(self):
        page = "Visit fee: " + "a" * 201 + "\nVisit fee: " + "a" * 200 + "b"
        row = compare(page, html=False)
        self.assertEqual(row["status"], "conflict")
        self.assertTrue(all(hit["truncated"] for hit in row["evidence"]))

    def test_invalid_records(self):
        for records in [[], {}, [FEE, FEE], [FEE, dict(FEE, id="second", label="Visit fee:")],
                        [dict(FEE, id="bad id")], [dict(FEE, answer=" ")],
                        [dict(FEE, answer="\x1b[0m")], [dict(FEE, answer="x" * 501)],
                        [dict(FEE, label=":")], [dict(FEE, extra="data")]]:
            with self.assertRaises(ValueError):
                approved_records(json.dumps(records))

    def test_does_not_silently_classify_unreadable_pages(self):
        for page in ["", "<script>secret</script>", "<p>Body</p><div hidden>unterminated"]:
            with self.assertRaises(ValueError):
                compare(page)

    def test_respects_report_cap(self):
        with self.assertRaisesRegex(ValueError, "occurrences"):
            compare("Visit fee: $89.\n" * 1001, html=False)

    def test_plugin_paths_and_asset(self):
        manifest = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["name"], "aeo-inspector-answer-check")
        self.assertEqual(manifest["license"], "MIT")
        logo = (ROOT / manifest["logo"]).read_bytes()
        self.assertEqual(logo[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(logo[16:20], logo[20:24])
        self.assertGreaterEqual(int.from_bytes(logo[16:20], "big"), 128)
        skill_path = CHECKER.parent.parent / "SKILL.md"
        self.assertIn(f"name: {skill_path.parent.name}", skill_path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
