"""The in-game test loop is hands-off by default: the AI plays and the agent observes. Live play by the agent
(taking decisions, answering popups, reading the screen through clicks) is the macOS form only, so a skill must
never send a Windows or Linux agent into it."""
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
PLAYTEST = KIT / ".claude/skills/hoi4-live-playtest"


def section(text, title):
	start = text.index(title)
	end = text.find("\n## ", start + len(title))
	return text[start:end if end != -1 else len(text)]


class HandsOffFormTest(unittest.TestCase):
	def test_skill_states_the_hands_off_run_form(self):
		skill = (PLAYTEST / "SKILL.md").read_text(encoding="utf-8")
		form = section(skill, "## Run form: hands-off")
		for text in ("Windows or Linux", "observe", "-hands_off", "autosave=\"MONTHLY\"", "save_as_binary=no",
				"macOS form only", "never asks for it"):
			self.assertIn(text, form)

	def test_smoke_test_answers_no_popups_and_reads_the_screen_only_on_macos(self):
		smoke = section((PLAYTEST / "SKILL.md").read_text(encoding="utf-8"), "## Smoke test")
		self.assertNotIn("popups answered", smoke)
		self.assertIn("hands-off", smoke)
		sweep = next(line for line in smoke.splitlines() if "hoi4_sweep_loc" in line)
		self.assertIn("macOS live form only", sweep)

	def test_live_recipes_are_marked_macos_only(self):
		tools = (PLAYTEST / "references/hoi4-live-tools.md").read_text(encoding="utf-8")
		self.assertIn("## Hands-off run", tools)
		self.assertIn("## Feature test recipe (macOS live form only)", tools)
		self.assertIn("## Campaign actions (macOS live form only)", tools)
		self.assertLess(tools.index("## Hands-off run"), tools.index("## Feature test recipe"))

	def test_debug_playtest_keeps_live_play_to_macos(self):
		debug = (KIT / ".claude/skills/hoi4-debug-playtest/SKILL.md").read_text(encoding="utf-8")
		self.assertIn("runs only on macOS", debug)
		self.assertIn("hands-off run of `hoi4-live-playtest`", debug)

	def test_report_never_claims_a_load_without_a_record(self):
		skill = (PLAYTEST / "SKILL.md").read_text(encoding="utf-8")
		self.assertIn("never says the mod was seen or loaded in the game unless this run holds", skill)


if __name__ == "__main__":
	unittest.main()
