"""Offline tests for scripts/skill_trigger_eval.py: the scoring and the trigger set itself, no model call."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import skill_trigger_eval as evaluation  # noqa: E402


def call(name: str) -> dict:
	return {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Skill", "input": {"skill": name}}]}}


class Scoring(unittest.TestCase):
	def test_the_first_skill_call_decides(self) -> None:
		events = [{"type": "system"}, call("hoi4-events"), call("hoi4-investigate"), {"type": "result"}]
		self.assertEqual(evaluation.skills_called(events), ["hoi4-events", "hoi4-investigate"])
		self.assertTrue(evaluation.verdict({"accept": ["hoi4-events"]}, ["hoi4-events", "hoi4-investigate"]))
		self.assertFalse(evaluation.verdict({"accept": ["hoi4-localisation"]}, ["hoi4-events", "hoi4-localisation"]))

	def test_a_rejected_skill_fails_anywhere_in_the_turn(self) -> None:
		case = {"accept": ["hoi4-events"], "reject": ["hoi4-new-mod"]}
		self.assertFalse(evaluation.verdict(case, ["hoi4-events", "hoi4-new-mod"]))

	def test_an_empty_accept_passes_any_skill_outside_reject_and_none(self) -> None:
		case = {"accept": [], "reject": ["hoi4-new-mod"]}
		self.assertTrue(evaluation.verdict(case, []))
		self.assertTrue(evaluation.verdict(case, ["hoi4-investigate"]))
		self.assertFalse(evaluation.verdict(case, ["hoi4-new-mod"]))

	def test_no_call_fails_a_prompt_that_needs_a_skill(self) -> None:
		self.assertFalse(evaluation.verdict({"accept": ["hoi4-events"]}, []))

	def test_the_stream_parser_skips_broken_lines(self) -> None:
		text = json.dumps(call("hoi4-events")) + "\nnot json\n" + json.dumps({"type": "result", "total_cost_usd": 0.01})
		self.assertEqual(evaluation.skills_called(evaluation.parse_stream(text)), ["hoi4-events"])


	def test_an_error_of_the_client_is_no_answer_of_a_model(self) -> None:
		refused = {"type": "assistant", "message": {"model": "<synthetic>", "content": [{"type": "text", "text": "Sign in"}]}}
		answer = {"type": "assistant", "message": {"model": "haiku", "content": []}}
		self.assertFalse(evaluation.reached_model([{"type": "system"}, refused, {"type": "result"}]))
		self.assertTrue(evaluation.reached_model([refused, answer]))


class TriggerSet(unittest.TestCase):
	def test_every_named_skill_exists_and_the_halves_are_even(self) -> None:
		cases = json.loads((evaluation.ROOT / "scripts" / "skill_triggers.json").read_text(encoding="utf-8"))["prompts"]
		skills = {path.parent.name for path in (evaluation.ROOT / ".claude" / "skills").glob("*/SKILL.md")}
		for case in cases:
			for name in list(case["accept"]) + list(case["reject"]):
				self.assertIn(name, skills, f"{case['id']} names {name}")
		self.assertEqual(len({case["id"] for case in cases}), len(cases))
		halves = [case["set"] for case in cases]
		self.assertEqual(halves.count("tune"), halves.count("holdout"))
		self.assertTrue(any(case["reject"] for case in cases), "the set must hold prompts that must not load a skill")


class Lock(unittest.TestCase):
	def test_every_skill_description_was_seen_by_the_last_recorded_run(self) -> None:
		lock = json.loads(evaluation.LOCK.read_text(encoding="utf-8"))
		changed = sorted(name for name, digest in evaluation.description_hashes().items() if lock["descriptions"].get(name) != digest)
		gone = sorted(set(lock["descriptions"]) - set(evaluation.description_hashes()))
		self.assertFalse(changed + gone, f"skill descriptions changed since the last trigger run ({', '.join(changed + gone)}): "
			"run `python scripts/skill_trigger_eval.py --record` and commit scripts/skill_triggers.lock.json")


if __name__ == "__main__":
	unittest.main()
