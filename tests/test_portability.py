"""Portable distribution must stay in sync with the review workflow and its rule tables."""

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from export_skill import OUTPUT, render
from policy import Policy


class Portability(unittest.TestCase):
    def test_entry_and_links(self):
        skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        header, text = skill.removeprefix("---\n").split("\n---\n", 1)
        metadata = dict(line.split(": ", 1) for line in header.splitlines())
        self.assertEqual(metadata["name"], "java-code-review")
        self.assertLessEqual(len(metadata["description"]), 1024)
        self.assertTrue(metadata["description"].strip())
        self.assertLess(len(text.splitlines()), 500)
        for doc in ("SKILL.md", "rules/README.md", "README.md"):
            path = ROOT / doc
            for dest in re.findall(r"\]\(([^)]+)\)", path.read_text(encoding="utf-8")):
                if not dest.startswith(("https://", "#")):
                    file = (path.parent / dest.split("#")[0]).resolve()
                    self.assertTrue(file.is_relative_to(ROOT) and file.is_file(), dest)

    def test_standalone_has_all_rules_once(self):
        rules = Policy()
        text = OUTPUT.read_text(encoding="utf-8")
        self.assertEqual(render(), text)
        self.assertIn(rules.version, text)
        ids = re.findall(r"^\| (ALI-[A-Z]+-[0-9.]+) \|", text, re.MULTILINE)
        self.assertCountEqual(ids, list(rules.rules))
        for rid, rule in rules.rules.items():
            self.assertIn(f"| {rid} | {rule['grade']} |", text)
            self.assertIn(rule["check"], text)

    def test_standalone_needs_no_local_resources(self):
        text = OUTPUT.read_text(encoding="utf-8")
        self.assertNotIn("scripts/review.py", text)
        self.assertNotIn("$SKILL_ROOT", text)
        for dest in re.findall(r"\]\(([^)]+)\)", text):
            self.assertTrue(dest.startswith(("https://", "#")), dest)
        self.assertNotIn("/Users/", text)
        self.assertNotIn("file://", text)
