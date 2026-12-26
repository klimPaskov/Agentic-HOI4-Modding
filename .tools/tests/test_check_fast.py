"""`check.py` reads a mod once and keeps what it read: the answers must stay those of a run that keeps nothing.

The fixture mod of `test_audits.py` gets three planted faults: a text key and a picture taken away and a closing
bracket deleted. No check of this package reports the bracket by itself (only `script-validate` with Agent Tools does), so
for it the test holds no more than that both runs read the broken file the same way. `changed`, with the
readings of the run before, must report what a run with `HOI4_CHECK_CACHE=0` reports, including the finding that lies
in another file than the one that changed.
"""

from __future__ import annotations

import errno
import json
import os
import pickle
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path
from typing import Dict, List, Tuple

TOOLS = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "audits"
CHECKS = ("localisation", "asset-wiring", "script-rules", "load-rules")
STORES = ("results", "localisation", "asset-wiring", "load-rules", "compat-rules")
sys.path.insert(0, str(TOOLS))
from lib import checkrun, modindex

# One fault for every per-file reading whose result is kept, each under a name of its own.
PLANTED = {
	"common/national_focus/planted.txt": "focus_tree = {\n\tid = planted_tree\n\tfocus = { id = planted_focus icon = GFX_planted_focus"
		" available = { has_country_flag = planted_asked_flag } }\n}\nshared_focus = { id = planted_shared_focus }\n",
	"events/planted.txt": "add_namespace = planted_events\ncountry_event = {\n\tid = planted_events.1\n\tis_triggered_only = yes\n"
		"\tpicture = planted_picture\n\toption = { name = planted_events.1.a }\n}\n",
	"common/decisions/planted.txt": "planted_category = {\n\tplanted_decision = { icon = planted_decision_icon"
		" custom_cost_text = planted_cost_text\n\t\tavailable = { check_variable = { planted_variable > 1 } } }\n}\n",
	"common/decisions/categories/planted.txt": "planted_category = { icon = planted_category_icon }\n",
	"common/ideas/planted.txt": "ideas = {\n\tcountry = {\n\t\tplanted_idea = { picture = planted_idea_picture }\n\t}\n}\n",
	"common/opinion_modifiers/planted.txt": "opinion_modifiers = { planted_opinion = { value = 1 } }\n",
	"common/dynamic_modifiers/planted.txt": "planted_dynamic = { enable = { always = yes } }\n",
	"common/modifier_definitions/planted.txt": "planted_modifier = { value_type = number }\n",
	"common/technologies/planted.txt": "technologies = { planted_technology = { folder = { name = planted_folder } } }\n",
	"common/doctrines/subdoctrines/planted.txt": "planted_subdoctrine = { rewards = { planted_reward = { } } }\n",
	"common/achievements/planted.txt": "planted_achievement = { possible = { always = yes } happened = { always = yes } }\n",
	"common/characters/planted.txt": "characters = {\n\tplanted_character = { name = planted_character_name\n"
		"\t\tportraits = { army = { large = \"gfx/leaders/planted_portrait.dds\" } } }\n}\n",
	"common/country_tags/planted.txt": "PLT = \"countries/Planted.txt\"\n",
	"history/countries/PLT - Planted.txt": "capital = 1\n",
	"common/units/planted.txt": "sub_units = { planted_unit = { sprite = planted_sprite } }\n",
	"common/game_rules/planted.txt": "planted_rule = { name = planted_rule_name default = { name = a text = planted_rule_text } }\n",
	"common/scripted_effects/planted.txt": "planted_effect = { custom_effect_tooltip = planted_tooltip add_stability = $PLANTED_ARGUMENT$ }\n",
	"interface/planted.gui": "guiTypes = { containerWindowType = { name = planted_window instantTextboxType = { name = a text = \"planted_gui_text\" } } }\n",
	"interface/planted.gfx": "spriteTypes = { spriteType = { name = GFX_planted_sprite texturefile = \"gfx/interface/planted_missing.dds\" } }\n",
	"gfx/entities/planted.asset": "entity = { name = planted_entity pdxmesh = planted_mesh }\n",
	"gfx/entities/planted.gfx": "objectTypes = { pdxmesh = { name = planted_mesh2 file = \"gfx/models/planted.mesh\" } }\n",
	"localisation/english/planted_l_english.yml": "\ufeffl_english:\n planted_unused_key: \"[GetPlantedGetter] \u00a3planted_text_icon\"\n",
	# No fault of their own: they make the remaining readings be kept, so the plain-values test sees them.
	"common/countries/planted_cosmetic.txt": "PLT_planted = { color = rgb { 1 2 3 } }\n",
	"common/doctrines/grand_doctrines/planted.txt": "planted_doctrine = { }\n",
	"common/technology_tags/planted.txt": "technology_folders = { planted_tag_folder = { } }\n",
	"common/scripted_localisation/planted.txt": "defined_text = {\n\tname = GetPlantedName\n\ttext = { localisation_key = \"planted_loc_key\" }\n}\n",
	"common/scripted_triggers/planted.txt": "planted_trigger = { has_country_flag = planted_trigger_flag }\n",
	"localisation/english/replace/planted_l_english.yml": "\ufeffl_english:\n planted_replaced_key: \"x\"\n",
}
# Names a run without kept readings must report, so no planted fault stands there unnoticed.
REPORTED = ("planted_focus", "planted_focus_desc", "planted_shared_focus", "planted_events.1.t", "planted_events.1.a",
	"planted_decision", "planted_cost_text", "planted_category", "planted_idea", "planted_opinion", "planted_dynamic",
	"planted_modifier", "planted_technology", "planted_folder", "planted_subdoctrine", "planted_achievement_NAME",
	"planted_character_name", "planted_rule_name", "planted_tooltip", "planted_gui_text", "planted_asked_flag",
	"planted_variable", "planted_unused_key", "GetPlantedGetter", "planted_idea_picture", "planted_decision_icon",
	"planted_category_icon", "planted_picture", "planted_portrait", "planted_missing.dds", "planted_sprite",
	"planted_mesh", "planted_text_icon", "planted_effect", "PLANTED_ARGUMENT", "PLT")

# Runs one audit and writes what it saw to the file of its first argument. `cut`: the store is written after every
# reading and the process ends hard at the fifth write. `count`: the readings that came out of the store.
WRAPPER = """import json, os, sys
_mode, _seen = sys.argv[1], sys.argv[2]
sys.argv = sys.argv[3:]
sys.path[:0] = [".tools", os.path.join(".tools", "audits")]
from lib import modindex
_save, _whole, _keys = modindex.Store.save, modindex.Store.whole, []

def _write(keys):
	with open(_seen, "w", encoding="utf-8") as handle:
		json.dump(sorted(keys), handle)

def _cut(self, prune=True):
	_save(self, prune)
	_keys.append(1)
	if len(_keys) == 5:
		_write("|".join(key) for key in self.rows)
		os._exit(9)

def _count(self, kind, name, stamp, build):
	built = []
	value = _whole(self, kind, name, stamp, lambda: (built.append(1), build())[1])
	if not built:
		_keys.append(kind + "|" + name)
	return value

if _mode == "cut":
	modindex.SAVE_SECONDS, modindex.Store.save = 0, _cut
else:
	modindex.Store.whole = _count
__file__ = os.path.abspath(sys.argv[0])
try:
	exec(compile(open(__file__, encoding="utf-8").read(), __file__, "exec"))
finally:
	if _mode == "count":
		_write(_keys)
"""


def git(root: Path, *arguments: str) -> None:
	subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "core.autocrlf=false", *arguments],
		cwd=root, check=True, capture_output=True)


class FastCheck(unittest.TestCase):
	def setUp(self) -> None:
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		self.root = Path(folder.name) / "mod"
		shutil.copytree(FIXTURES / "mod", self.root)
		for name in ("check.py", "lib", "audits", "gfx/gfx.py", "gfx/settings.json", "gfx/profiles.json"):
			source, target = TOOLS / name, self.root / ".tools" / name
			target.parent.mkdir(parents=True, exist_ok=True)
			if source.is_dir():
				shutil.copytree(source, target, ignore=shutil.ignore_patterns("__pycache__"))
			else:
				shutil.copy(source, target)
		(self.root / ".gitignore").write_text(".tools/\n.hoi4-agent/\n", encoding="utf-8")
		git(self.root, "init", "-q")
		git(self.root, "add", "-A")
		git(self.root, "commit", "-qm", "base")

	def check(self, mode: str, cache: str = "1") -> List[str]:
		"""The errors and warnings one run of `check.py` prints."""
		environment: Dict[str, str] = dict(os.environ, HOI4_GAME_DIR=str(FIXTURES / "game"), HOI4_CHECK_CACHE=cache)
		environment.pop("HOI4_CHECK_LOCKED", None)
		completed = subprocess.run([sys.executable, "-B", ".tools/check.py", mode, "--verbose", "--only", *CHECKS], cwd=self.root,
			env=environment, capture_output=True, text=True, encoding="utf-8", errors="replace")
		self.assertIn(completed.returncode, (0, 1), completed.stdout + completed.stderr)
		return sorted(line for line in completed.stdout.splitlines() if ": error " in line or ": warning " in line)

	def findings(self, cache: str = "1", checks: Tuple[str, ...] = CHECKS) -> Tuple[int, List[str]]:
		"""The exit status of a full run and every finding of it, the review candidates too."""
		report = self.root / ".tmp" / "findings.json"
		environment: Dict[str, str] = dict(os.environ, HOI4_GAME_DIR=str(FIXTURES / "game"), HOI4_CHECK_CACHE=cache)
		environment.pop("HOI4_CHECK_LOCKED", None)
		completed = subprocess.run([sys.executable, "-B", ".tools/check.py", "full", "--json", str(report), "--only", *checks],
			cwd=self.root, env=environment, capture_output=True, text=True, encoding="utf-8", errors="replace")
		self.assertIn(completed.returncode, (0, 1), completed.stdout + completed.stderr)
		rows = json.loads(report.read_text(encoding="utf-8"))["findings"]
		return completed.returncode, sorted(json.dumps(row, sort_keys=True) for row in rows)

	def test_kept_readings_report_every_kind_of_finding(self) -> None:
		self.plant()
		cold = self.findings()
		(self.root / "unrelated.md").write_bytes(b"")
		warm = self.findings()
		expected = self.findings(cache="0")
		self.assertEqual([name for name in REPORTED if not any(name in row for row in expected[1])], [])
		for run in (cold, warm):
			self.assertEqual((run[0], sorted(set(expected[1]) - set(run[1])), sorted(set(run[1]) - set(expected[1]))),
				(expected[0], [], []))
			self.assertEqual(run[1], expected[1])

	def test_a_name_outside_the_windows_code_page_stops_no_check(self) -> None:
		path = self.root / "interface" / "accent.gfx"
		path.parent.mkdir(parents=True, exist_ok=True)
		path.write_bytes('spriteTypes = { spriteType = { name = GFX_accent texturefile = "gfx/interface/accent_\u0107.dds" } }\n'.encode("utf-8"))
		environment = dict(os.environ, HOI4_GAME_DIR=str(FIXTURES / "game"), PYTHONIOENCODING="cp1252")
		environment.pop("HOI4_CHECK_LOCKED", None)
		completed = subprocess.run([sys.executable, "-B", ".tools/check.py", "full", "--only", "asset-wiring"], cwd=self.root,
			env=environment, capture_output=True, text=True, encoding="cp1252", errors="replace")
		self.assertEqual(completed.returncode, 1, completed.stdout + completed.stderr)
		self.assertIn("accent_?.dds", completed.stdout)

	def test_the_same_file_names_a_sprite_registered_twice(self) -> None:
		for name in ("_twice.gfx", "Twice.gfx"):
			path = self.root / "interface" / name
			path.parent.mkdir(parents=True, exist_ok=True)
			path.write_bytes(b'spriteTypes = { spriteType = { name = GFX_twice texturefile = "gfx/interface/twice.dds" } }\n')
		rows = [json.loads(row) for row in self.findings(checks=("asset-wiring",))[1]]
		self.assertEqual([row["path"] for row in rows if row["message"] == "GFX_twice is referenced nowhere"], ["interface/Twice.gfx"])

	def plant(self) -> None:
		for name, text in PLANTED.items():
			path = self.root / name
			path.parent.mkdir(parents=True, exist_ok=True)
			path.write_bytes(text.encode("utf-8"))

	def audit(self, script: str, mode: str, cache: str = "1") -> Tuple[int, List[str], List[str]]:
		"""One audit through `WRAPPER`: its exit status, its findings and the store keys it saw."""
		(self.root / ".tmp").mkdir(exist_ok=True)
		wrapper, seen, report = (self.root / ".tmp" / name for name in ("wrapper.py", "seen.json", "audit.json"))
		wrapper.write_text(WRAPPER, encoding="utf-8")
		for old in (seen, report):
			if old.exists():
				old.unlink()
		environment: Dict[str, str] = dict(os.environ, HOI4_GAME_DIR=str(FIXTURES / "game"), HOI4_CHECK_CACHE=cache)
		completed = subprocess.run([sys.executable, "-B", str(wrapper), mode, str(seen), f".tools/audits/{script}.py",
			"--json", str(report), "--fail-on", "error"], cwd=self.root, env=environment, capture_output=True, text=True,
			encoding="utf-8", errors="replace")
		self.assertIn(completed.returncode, (0, 1, 9), completed.stdout + completed.stderr)
		rows = json.loads(report.read_text(encoding="utf-8"))["findings"] if report.exists() else []
		keys = json.loads(seen.read_text(encoding="utf-8")) if seen.exists() else []
		return completed.returncode, sorted(json.dumps(row, sort_keys=True) for row in rows), keys

	def test_a_run_that_is_killed_keeps_its_readings(self) -> None:
		self.plant()
		for script in ("audit_localisation_static", "audit_asset_wiring_static", "audit_load_rules"):
			with self.subTest(script):
				status, _, kept = self.audit(script, "cut")
				self.assertEqual(status, 9)
				self.assertTrue(kept)
				status, rows, reused = self.audit(script, "count")
				self.assertEqual([key for key in kept if key not in reused], [])
				self.assertEqual((status, rows), self.audit(script, "off", cache="0")[:2])
				self.assertTrue(rows)

	def test_a_kept_file_from_elsewhere_runs_nothing(self) -> None:
		marker = self.root.parent / "ran"

		class Payload:
			def __reduce__(self):
				return (open, (str(marker), "w"))

		folder = self.root / ".hoi4-agent" / "check-cache"
		folder.mkdir(parents=True)
		for name in STORES:
			(folder / f"{name}.pickle").write_bytes(pickle.dumps(Payload()))
		self.plant()
		found = self.findings()
		self.assertFalse(marker.exists())
		self.assertEqual(found, self.findings(cache="0"))

	def test_every_store_holds_plain_values_only(self) -> None:
		self.plant()
		folder = self.root / ".hoi4-agent" / "check-cache"
		folder.mkdir(parents=True)
		ended = subprocess.Popen([sys.executable, "-B", "-c", ""])
		ended.wait()
		gone, running = folder / f"results.{ended.pid}.tmp", folder / f"results.{os.getpid()}.tmp"
		gone.write_bytes(b"")
		running.write_bytes(b"")
		self.findings(checks=(*CHECKS, "compat-rules", "gui-rules"))
		for name in STORES:
			with self.subTest(name), open(folder / f"{name}.pickle", "rb") as handle:
				self.assertTrue(modindex.load_plain(handle)[1])
		self.assertEqual((gone.exists(), running.exists()), (False, True))

	def test_changed_finds_what_a_run_without_readings_finds(self) -> None:
		self.assertEqual([line for line in self.check("full") if ": error " in line], [])
		for name in ("results", "localisation", "asset-wiring"):
			self.assertTrue((self.root / ".hoi4-agent" / "check-cache" / f"{name}.pickle").is_file(), name)
		localisation = self.root / "localisation" / "english" / "fixture_l_english.yml"
		localisation.write_bytes(localisation.read_bytes().replace(b" fixture_decision: \"Fixture decision\"", b""))
		(self.root / "gfx" / "interface" / "decisions" / "fixture_icon.dds").unlink()
		events = self.root / "events" / "fixture_events.txt"
		text = events.read_bytes().rstrip()
		self.assertTrue(text.endswith(b"}"))
		events.write_bytes(text[:-1])
		expected = self.check("full", cache="0")
		self.assertTrue(any("fixture_decision " in line for line in expected), expected)
		self.assertTrue(any("fixture_icon.dds" in line for line in expected), expected)
		self.assertEqual(self.check("changed"), expected)
		self.assertEqual(self.check("full"), expected)


class RunLock(unittest.TestCase):
	def test_only_a_held_lock_makes_a_run_wait(self) -> None:
		with tempfile.TemporaryDirectory() as folder:
			path = Path(folder) / "run.lock"
			with open(path, "a+b") as first, open(path, "a+b") as second:
				self.assertTrue(checkrun._try_lock(first))
				self.assertFalse(checkrun._try_lock(second))
			call = "msvcrt.locking" if sys.platform == "win32" else "fcntl.flock"
			refused = mock.patch(call, side_effect=OSError(errno.ENOLCK, "no locks on this file system"))
			with refused, mock.patch("time.sleep", side_effect=AssertionError("waited")), checkrun.one_run(Path(folder)):
				pass


class FolderLinks(unittest.TestCase):
	def link(self, target: Path, link: Path) -> None:
		try:
			os.symlink(target, link, target_is_directory=True)
		except OSError:
			if sys.platform != "win32":
				self.skipTest("this system does not allow making links")
			import _winapi
			_winapi.CreateJunction(str(target), str(link))  # needs no right, unlike a symbolic link

	def test_links_are_read_through_and_a_loop_ends(self) -> None:
		with tempfile.TemporaryDirectory() as folder:
			root, outside = Path(folder) / "mod", Path(folder) / "shared"
			(root / "common" / "ideas").mkdir(parents=True)
			(root / "common" / "ideas" / "x.txt").write_bytes(b"")
			outside.mkdir()
			(outside / "y.txt").write_bytes(b"")
			self.link(outside, root / "linked")
			self.link(root / "common", root / "aa_alias")
			self.link(root / "common", root / "zz_alias")
			self.link(root / "common", root / "common" / "ideas" / "back")
			self.link(root, root / "common" / "top")
			self.assertEqual(sorted(modindex.walk(root)),
				["aa_alias/ideas/x.txt", "common/ideas/x.txt", "linked/y.txt", "zz_alias/ideas/x.txt"])


if __name__ == "__main__":
	unittest.main()
