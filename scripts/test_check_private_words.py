"""Tests for scripts/check_private_words.py, on a small Git repository with an invented private word."""

from __future__ import annotations

import contextlib
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_private_words as cpw


class PrivateWordsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        self.hashes = self.root / "hashes.sha256"
        self.hashes.write_text("# invented\n" + cpw.word_hash("qorvath") + "\n", encoding="utf-8")

    def tearDown(self):
        self.temp.cleanup()

    def add(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        subprocess.run(["git", "add", name], cwd=self.root, check=True)

    def run_check(self, local=None):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cpw.main(["--root", str(self.root), "--hashes", str(self.hashes), "--local", str(local or self.root / "none.txt")])
        return code, out.getvalue()

    def test_a_listed_word_fails_in_any_case_and_inside_identifiers_without_printing_it(self):
        self.add("notes.md", "Measured on the QORVATH devil.\nclean line\n")
        self.add("units/qorvath_men_infantry.json", '{"unit": "qorvath_men_infantry"}\n')
        code, output = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("notes.md:1:", output)
        self.assertIn("units/qorvath_men_infantry.json: the path names a private mod", output)
        self.assertIn("units/qorvath_men_infantry.json:1:", output)
        self.assertNotIn("qorvath", output.lower().replace("units/qorvath_men_infantry.json", ""))
        self.assertIn("hashes only", output)

    def test_clean_text_and_longer_words_pass(self):
        self.add("notes.md", "A total conversion mod's devil. Qorvathian is another word.\n")
        code, output = self.run_check()
        self.assertEqual(code, 0, output)
        self.assertIn("0 finding(s)", output)

    def test_the_local_word_list_adds_words(self):
        self.add("notes.md", "The brindlemark knight.\n")
        local = self.root / "local.txt"
        local.write_text("brindlemark\n", encoding="utf-8")
        code, output = self.run_check(local)
        self.assertEqual(code, 1)
        self.assertIn("local word list", output)

    def test_the_kit_itself_is_clean(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cpw.main([]), 0)


if __name__ == "__main__":
    unittest.main()
