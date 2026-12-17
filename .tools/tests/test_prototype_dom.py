"""Every prototype kind played in a real headless browser: every control clicked, every slider moved, Reset clicked.

Needs Chrome, Chromium or Edge (`PROTOTYPE_BROWSER` names one). Without a browser the test is skipped on a
developer machine and fails under CI, so the check never passes by not running.
"""

from __future__ import annotations

import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Optional

PREVIEW = Path(__file__).resolve().parents[1] / "preview"
sys.path.insert(0, str(PREVIEW))
import prototype

SELFTEST = (PREVIEW / "prototype_assets" / "selftest.js").read_text(encoding="utf-8")


def browser() -> Optional[str]:
	named = os.environ.get("PROTOTYPE_BROWSER")
	if named:
		return named
	for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome", "msedge"):
		found = shutil.which(name)
		if found:
			return found
	for path in (
		r"C:\Program Files\Google\Chrome\Application\chrome.exe",
		r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
		r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
		"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
		"/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
	):
		if Path(path).is_file():
			return path
	return None


def run_page(exe: str, page: Path, profile: Path) -> dict:
	args = [exe, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check", "--disable-extensions",
		f"--user-data-dir={profile}", "--virtual-time-budget=20000", "--dump-dom", page.resolve().as_uri()]
	if sys.platform.startswith("linux"):
		args.insert(1, "--no-sandbox")
	result = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
	# The last match: the script's own comment names the element too.
	found = re.findall(r'<pre id="selftest">(\{.*?)</pre>', result.stdout, re.S)
	if not found:
		raise AssertionError(f"{page.name}: no self-test result (exit {result.returncode}): {result.stderr[-800:]}")
	return json.loads(html.unescape(found[-1]))


class EveryKindInABrowser(unittest.TestCase):
	def check_extra(self, name: str, kind: str, extra: dict) -> None:
		for check in ("dayText", "shownVs", "spaceToggled", "spaceSwallowed", "spaceStartsNothing", "noOneDays"):
			self.assertTrue(extra.get(check), f"{name}: {check} failed: {extra}")
		if "spaceLeavesInputs" in extra:
			self.assertTrue(extra["spaceLeavesInputs"], f"{name}: Space was taken from a slider")
		if kind == "tech_tree":
			self.assertTrue(extra.get("slotsRelease"), f"{name}: fewer slots did not release the technologies: {extra}")
			self.assertTrue(extra.get("fitAfterFolder"), f"{name}: Fit after a folder switch gives a wrong zoom: {extra}")
			self.assertGreaterEqual(extra.get("metaContrast", 0), 4.5, f"{name}: text on a technology box is under 4.5:1")
		if kind == "decisions":
			self.assertTrue(extra.get("tipFollows") and extra.get("topBarMatchesRefusal"), f"{name}: tooltip or top bar out of date: {extra}")
		if kind == "focus_tree":
			self.assertTrue(extra.get("andLinesApart") and extra.get("linksAvoidBoxes"), f"{name}: links overlap or run through a box: {extra}")
		if kind == "balance_of_power":
			self.assertTrue(extra.get("mergesCrossings") and extra.get("noMargin"), f"{name}: crossings are not merged into one line: {extra}")
		if kind == "balance_sheet":
			for check in ("winterStalls", "summerFlows", "takenDecisionsListed", "topBarFirst", "logInOrder"):
				self.assertTrue(extra.get(check), f"{name}: {check} failed: {extra}")

	def test_controls_play_and_reset_returns_to_the_start(self) -> None:
		exe = browser()
		if not exe:
			if os.environ.get("CI"):
				self.fail("no headless browser found: set PROTOTYPE_BROWSER (the DOM check must run in CI)")
			self.skipTest("no Chrome, Chromium or Edge found (set PROTOTYPE_BROWSER)")
		with tempfile.TemporaryDirectory() as folder:
			root = Path(folder)
			for path in sorted(prototype.SAMPLES.glob("*.json")):
				design = json.loads(path.read_text(encoding="utf-8"))
				with self.subTest(sample=path.stem):
					page = prototype.build(path, root, design)
					text = page.read_text(encoding="utf-8").replace("</body>", f"<script>{SELFTEST}</script></body>", 1)
					test_page = page.with_name(f"{design['slug']}-selftest.html")
					test_page.write_text(text, encoding="utf-8")
					profile = root / f"profile-{design['slug']}"
					out = run_page(exe, test_page, profile)
					shutil.rmtree(profile, ignore_errors=True)
					self.assertEqual(out["errors"], [], f"{path.stem}: script errors")
					self.assertIn("date", out["changed"], f"{path.stem}: the clock did not move")
					self.assertTrue(set(out["changed"]) - {"date", "log"}, f"{path.stem}: playing changed nothing but the date")
					self.assertTrue(out["oneClickKeepsState"], f"{path.stem}: one click on Reset already reset")
					self.assertNotEqual(out["armedText"], "Reset", f"{path.stem}: the first click does not ask for a second")
					self.assertTrue(out["otherClickDisarms"], f"{path.stem}: Reset stayed armed through another click")
					self.assertTrue(out["pauseResumes"], f"{path.stem}: the pause button does not resume at the last speed")
					self.assertEqual(out["resetDiff"], [], f"{path.stem}: Reset left state behind")
					self.assertEqual(out["logAfterReset"], out["logAtStart"], f"{path.stem}: the log was not cleared")
					self.assertEqual(out["buttonText"], "Reset")
					self.check_extra(path.stem, design["kind"], out.get("extra") or {})
					if design["kind"] in prototype.TREE_KINDS:
						tree = out.get("tree") or {}
						self.assertTrue(tree.get("panned"), f"{path.stem}: dragging the background does not pan: {tree}")
						self.assertTrue(tree.get("movedNode"), f"{path.stem}: no node could be dragged to another cell: {tree}")
						self.assertTrue(tree.get("exportParses") and tree.get("exportDiffers") and tree.get("exportHasNoInternals"),
							f"{path.stem}: the export is not the design with the new places: {tree}")
						if design["kind"] == "focus_tree":
							self.assertTrue(tree.get("rewriteReady"), f"{path.stem}: the export is not ready for hoi4.focus_rewrite: {tree}")
						self.assertTrue(tree.get("layoutSurvivesReset"), f"{path.stem}: Reset lost the arranged layout")
						self.assertTrue(tree.get("undone"), f"{path.stem}: Undo did not put the node back")
						self.assertTrue(tree.get("layoutCleared"), f"{path.stem}: Reset layout left moved nodes")
						self.assertTrue(tree.get("relayoutAsks"), f"{path.stem}: Reset layout did not ask first or does not say it clears the undo history: {tree}")
						self.assertTrue(tree.get("keyAfterToolbarClick"), f"{path.stem}: the tree keys stopped after a toolbar click: {tree}")
						self.assertTrue(tree.get("keyLeavesSlidersAlone"), f"{path.stem}: a tree key was taken from a slider: {tree}")
						if design["kind"] == "tech_tree":
							self.assertTrue(tree.get("staysInYear"), f"{path.stem}: a technology left its year column: {tree}")


if __name__ == "__main__":
	unittest.main()
