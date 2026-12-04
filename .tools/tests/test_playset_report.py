"""Fixture tests for `.tools/audits/playset_report.py`.

Run from the mod root: `python -B .tools/tests/test_playset_report.py`.
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOL = Path(__file__).resolve().parents[1] / "audits" / "playset_report.py"


class PlaysetReportTest(unittest.TestCase):
	def setUp(self):
		self.folder = tempfile.TemporaryDirectory()
		self.base = Path(self.folder.name)
		game = self.base / "game"
		self.put(game, "common/country_tags/00_countries.txt", 'GER = "countries/Germany.txt"\nSOV = "countries/Soviet.txt"\n')
		self.put(game, "common/ideologies/00_ideologies.txt", "ideologies = {\n\tfascism = {\n\t\ttypes = { nazism = {} }\n\t}\n}\n")
		self.put(game, "events/Generic.txt", "add_namespace = generic\n")
		self.put(game, "history/states/64-Berlin.txt", "state = {\n\tid = 64\n\tprovinces = { 1 2 }\n\thistory = { victory_points = { 6521 10 } buildings = { 9999 = { naval_base = 1 } } }\n}\n")
		# a total conversion: own tags, own ideologies, replaces the events and tags folders
		parent = self.base / "parent"
		self.put(parent, "descriptor.mod", 'name = "Parent"\nreplace_path = "common/country_tags"\nreplace_path = "events"\n')
		self.put(parent, "common/country_tags/00_countries.txt", 'GER = "countries/Germany.txt"\nRUS = "countries/Russia.txt"\n')
		self.put(parent, "common/ideologies/00_ideologies.txt", "ideologies = {\n\ttotalist = {\n\t\ttypes = { totalist_subtype = {} }\n\t}\n}\n")
		self.put(parent, "events/Parent.txt", "add_namespace = parent\n")
		# the subject: one same-path file, references to the base game
		subject = self.base / "subject"
		self.put(subject, "descriptor.mod", 'name = "Subject"\n')
		self.put(subject, "events/Generic.txt", "add_namespace = generic\n")
		self.put(subject, "events/s_events.txt", "\n".join([
			"country_event = {",
			"\tid = s.1",
			"\ttrigger = { has_government = fascism }",
			"\toption = {",
			"\t\tSOV = { add_political_power = 1 }",
			"\t\tGER = { add_political_power = 1 }",
			"\t\tset_politics = { ruling_party = ROOT }",
			"\t}",
			"}",
		]) + "\n")
		self.games = game

	def tearDown(self):
		self.folder.cleanup()

	@staticmethod
	def put(base, relative, text):
		path = base / relative
		path.parent.mkdir(parents=True, exist_ok=True)
		path.write_bytes(text.encode("utf-8"))

	def run_tool(self, *mods):
		out = self.base / "report.json"
		args = [sys.executable, "-B", str(TOOL), "--game", str(self.games), "--subject", "Subject", "--baseline", "--json", str(out)]
		for mod in mods:
			args += ["--mod", str(self.base / mod)]
		done = subprocess.run(args, capture_output=True, text=True, timeout=120)
		self.assertEqual(done.returncode, 0, done.stderr)
		return json.loads(out.read_text(encoding="utf-8"))

	def test_the_subject_loaded_after_a_total_conversion_loses_tags_and_ideologies(self):
		report = self.run_tool("parent", "subject")
		self.assertEqual(report["order"], ["base game", "Parent", "Subject"])
		missing = report["unresolved"]["Subject"]
		self.assertEqual(list(missing["tag"]["playset_breaks"]), ["SOV"])
		self.assertEqual(list(missing["ideology"]["playset_breaks"]), ["fascism"])
		# ROOT is a scope, not an ideology, and province ids in state history are not states
		self.assertNotIn("ROOT", json.dumps(missing))
		self.assertNotIn("state", missing)
		removed = report["replace_path_removed"]["Parent"]
		self.assertIn("events/Generic.txt (from base game)", removed)
		self.assertIn("common/country_tags/00_countries.txt (from base game)", removed)

	def test_a_same_path_file_names_its_winner_and_identical_losers(self):
		report = self.run_tool("subject")
		files = {item["path"]: item for item in report["files"]}
		self.assertEqual(files["events/Generic.txt"]["winner"], "Subject")
		self.assertEqual(files["events/Generic.txt"]["losers"], [{"source": "base game", "identical": True}])
		self.assertEqual(report["unresolved"]["Subject"], {})

	def test_a_submod_baseline_includes_the_parents_it_depends_on(self):
		# a submod of Parent names Parent's RUS. A third mod that replaces the tag folder breaks it: a playset break,
		# not the submod's own gap, because the baseline holds the parent the descriptor names
		self.put(self.base / "subject", "descriptor.mod", 'name = "Subject"\ndependencies = { "Parent" }\n')
		self.put(self.base / "subject", "events/s_events.txt", "country_event = {\n\tid = s.1\n\toption = { RUS = { add_political_power = 1 } }\n}\n")
		other = self.base / "other"
		self.put(other, "descriptor.mod", 'name = "Other"\nreplace_path = "common/country_tags"\n')
		self.put(other, "common/country_tags/00_countries.txt", 'GER = "countries/Germany.txt"\n')
		missing = self.run_tool("parent", "other", "subject")["unresolved"]["Subject"]
		self.assertEqual(list(missing["tag"]["playset_breaks"]), ["RUS"])
		self.assertEqual(missing["tag"]["already_missing_on_base_game"], [])

	def test_a_call_of_a_scripted_effect_the_parent_removed_is_reported(self):
		# found on a parent update: the new parent version dropped an effect the submod calls
		self.put(self.games, "documentation/effects_documentation.md", "* [add_political_power](#add_political_power)\n")
		self.put(self.games, "documentation/triggers_documentation.md", "* [has_government](#has_government)\n")
		self.put(self.base / "parent", "common/scripted_effects/parent_effects.txt", "parent_kept_effect = {\n\tadd_political_power = 1\n}\n")
		self.put(self.base / "subject", "descriptor.mod", 'name = "Subject"\ndependencies = { "Parent" }\n')
		self.put(self.base / "subject", "events/s_events.txt", "\n".join([
			"country_event = {",
			"\tid = s.1",
			"\tis_triggered_only = yes",
			"\toption = {",
			"\t\tparent_kept_effect = yes",
			"\t\tparent_removed_effect = yes",
			"\t}",
			"}",
		]) + "\n")
		missing = self.run_tool("parent", "subject")["unresolved"]["Subject"]
		self.assertEqual(missing["scripted_call"]["already_missing_on_base_game"], ["parent_removed_effect"])

	def test_loading_the_subject_first_lets_replace_path_remove_its_events(self):
		report = self.run_tool("subject", "parent")
		self.assertIn("events/s_events.txt (from Subject)", report["replace_path_removed"]["Parent"])


if __name__ == "__main__":
	unittest.main()
