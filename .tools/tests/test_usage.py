"""Tests for `.tools/usage.py`. No network: the settings and the outbox live in a temporary home folder."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import usage
from lib import usage_record

BASE = ["record", "--category", "focus_tree", "--shape", "broad_idea", "--autonomy", "balanced", "--outcome", "worked"]


class UsageTest(unittest.TestCase):
	def setUp(self):
		self.folder = tempfile.TemporaryDirectory(prefix="us_")
		self.addCleanup(self.folder.cleanup)
		self.root = Path(self.folder.name) / "workspace"
		self.root.mkdir()
		(self.root / "descriptor.mod").write_text('name="Crimson Tide Reborn"\nversion="1.0"\n', encoding="utf-8")
		self.home = Path(self.folder.name) / "home"
		self.posts = []
		self.answer = (0, {})  # the store is unreachable unless a test says otherwise

		def fake_http(method, url, body):
			self.posts.append((method, url, body))
			return self.answer

		poster = patch.object(usage, "SEND_HTTP", fake_http)
		poster.start()
		self.addCleanup(poster.stop)
		for name in ("send", "reset"):  # the library has no default address, so the tests give one
			function = getattr(usage.usage_record, name)
			address = patch.object(function, "__defaults__", (None, "http://store/v1/records", function.__defaults__[2]))
			address.start()
			self.addCleanup(address.stop)

	def run_usage(self, *arguments):
		out = io.StringIO()
		with contextlib.redirect_stdout(out):
			status = usage.main(list(arguments), root=self.root, home=self.home)
		return status, out.getvalue()

	def outbox(self):
		path = self.home / "usage-data" / "outbox.jsonl"
		if not path.is_file():
			return []
		return [json.loads(line)["record"] for line in path.read_text(encoding="utf-8").splitlines()]

	def test_a_missing_key_prints_the_paragraph_and_writes_nothing(self):
		status, out = self.run_usage(*BASE)
		self.assertEqual(status, 0)
		self.assertIn(usage_record.CONSENT_PARAGRAPH, out)
		self.assertIn("usage.py consent yes", out)
		self.assertFalse(self.home.exists())

	def test_false_writes_nothing(self):
		self.run_usage("consent", "no")
		status, out = self.run_usage(*BASE)
		self.assertEqual(status, 0)
		self.assertIn("sharing is off", out)
		self.assertEqual(self.outbox(), [])

	def test_consent_yes_stores_true(self):
		status, _ = self.run_usage("consent", "yes")
		self.assertEqual(status, 0)
		self.assertIs(usage_record.consent(self.home), True)

	def test_true_writes_one_valid_kit_record(self):
		self.run_usage("consent", "yes")
		status, out = self.run_usage(*BASE, "--tool", "mcp__hoi4_agent_tools__hoi4_focus_rewrite", "--failed-check", "focus-gameplay-reference",
			"--failed-check", "not a rule id", "--correction", "too_many_questions", "--correction", "too_many_questions",
			"--retries", "1", "--missing-capability", "--agent-client", "codex")
		self.assertEqual(status, 0, out)
		records = self.outbox()
		self.assertEqual(len(records), 1)
		record = records[0]
		self.assertEqual(usage_record.validate(record), [])
		self.assertEqual(record["client"], "kit")
		self.assertEqual(record["task_category"], "focus_tree")
		self.assertEqual(record["tools_used"], ["hoi4_focus_rewrite"])
		self.assertEqual(record["failed_checks"], ["focus-gameplay-reference"])
		self.assertEqual(record["corrections"], {"too_many_questions": 2})
		self.assertEqual(record["counts"], {"retries": 1})
		self.assertIs(record["missing_capability"], True)
		self.assertEqual(record["agent_client"], "codex")
		self.assertEqual(record["client_version"], "0.0.0", "a source checkout has no release, so the record says 0.0.0")

	def test_a_note_with_the_mod_name_is_dropped_but_the_record_is_written(self):
		self.run_usage("consent", "yes")
		status, out = self.run_usage(*BASE, "--note", "Wanted a way to rename the Crimson Tide flag")
		self.assertEqual(status, 0)
		self.assertIn("note dropped:", out)
		self.assertNotIn("tell the user", out)
		records = self.outbox()
		self.assertEqual(len(records), 1)
		self.assertNotIn("note", records[0])

	def test_a_note_is_shown_to_the_user_before_it_is_written_or_sent(self):
		note = "Wanted a tool that lays out a branching tree from a sketch"
		self.run_usage("consent", "yes")
		status, out = self.run_usage(*BASE, "--note", note)
		self.assertEqual(status, 0)
		self.assertIn(f'Show the user this sentence first: "{note}"', out)
		self.assertEqual(self.outbox(), [])
		self.assertEqual(self.posts, [])
		status, out = self.run_usage(*BASE, "--note", note, "--note-shown")
		self.assertEqual(status, 0)
		self.assertIn("one anonymous record was queued", out)
		self.assertEqual(self.outbox()[0]["note"], note)

	def test_an_unknown_tool_name_becomes_other(self):
		self.run_usage("consent", "yes")
		self.run_usage(*BASE, "--tool", "hoi4_event_write", "--tool", "my_private_server_tool", "--tool", "check.py")
		self.assertEqual(self.outbox()[0]["tools_used"], ["hoi4_event_write", "other", "check.py"])


	def test_record_sends_at_most_once_a_day(self):
		self.run_usage("consent", "yes")
		self.answer = (200, {"refused": []})
		self.run_usage(*BASE)
		self.run_usage(*BASE)
		self.assertEqual([post[0] for post in self.posts], ["POST"], "one send a day")
		self.assertEqual(len(self.outbox()), 1, "the second record waits for tomorrow's send")
		sent = (self.home / "usage-data" / "sent.jsonl").read_text(encoding="utf-8").splitlines()
		self.assertEqual(len(sent), 1)

	def test_a_failed_send_keeps_the_outbox_and_is_silent(self):
		self.run_usage("consent", "yes")
		self.answer = (0, {})
		status, out = self.run_usage(*BASE)
		self.assertEqual(status, 0)
		self.assertEqual(len(self.outbox()), 1)
		self.assertNotIn("store", out)
		self.assertNotIn("unreachable", out)

	def test_send_prints_only_the_counts(self):
		self.run_usage("consent", "yes")
		self.answer = (0, {})
		self.run_usage(*BASE)
		self.answer = (200, {"refused": []})
		status, out = self.run_usage("send")
		self.assertEqual(status, 0)
		self.assertEqual(out.strip(), "usage: sent 1, refused 0")
		self.assertEqual(self.outbox(), [])

	def test_without_an_address_the_records_stay_on_this_computer(self):
		self.run_usage("consent", "yes")
		send = usage.usage_record.send
		with patch.object(usage.usage_record, "send", lambda home, http: send(home, endpoint="", http=http)):
			self.run_usage(*BASE)
			status, out = self.run_usage("send")
		self.assertEqual(status, 0)
		self.assertIn("nothing was sent", out)
		self.assertEqual(self.posts, [])
		self.assertEqual(len(self.outbox()), 1)

	def test_off_empties_the_outbox(self):
		self.run_usage("consent", "yes")
		self.answer = (0, {})
		self.run_usage(*BASE)
		status, out = self.run_usage("off")
		self.assertEqual(status, 0)
		self.assertIs(usage_record.consent(self.home), False)
		self.assertEqual(self.outbox(), [])

	def test_reset_deletes_the_old_id_and_makes_a_new_one(self):
		self.run_usage("consent", "yes")
		old = usage_record.install_id(self.home)
		self.answer = (200, {"deleted": 3})
		status, out = self.run_usage("reset")
		self.assertEqual(status, 0)
		self.assertIn("old records deleted: 3", out)
		self.assertEqual(self.posts[-1][0], "DELETE")
		self.assertIn(old, self.posts[-1][1])
		self.assertNotEqual(usage_record.install_id(self.home), old)

	def test_both_tools_load_by_file_path(self):
		import importlib.util
		tools = Path(usage.__file__).resolve().parent
		for name in ("usage", "report_fault"):
			saved = list(sys.path)
			sys.path[:] = [entry for entry in sys.path if Path(entry or ".").resolve() != tools]
			try:
				spec = importlib.util.spec_from_file_location(f"loaded_{name}", tools / f"{name}.py")
				module = importlib.util.module_from_spec(spec)
				spec.loader.exec_module(module)
				self.assertTrue(callable(module.main))
			finally:
				sys.path[:] = saved

	def test_a_host_module_called_lib_does_not_shadow_the_kit_helpers(self):
		import importlib.util
		import types
		tools = Path(usage.__file__).resolve().parent
		fake = types.ModuleType("lib")
		fake.__path__ = []  # a package with nothing in it, like a host project's own `lib`
		saved = {name: sys.modules.get(name) for name in ("lib", "lib.usage_record", "lib.kit_identity", "hoi4kit_usage_record", "hoi4kit_kit_identity")}
		for name in saved:
			sys.modules.pop(name, None)
		sys.modules["lib"] = fake
		try:
			for name in ("usage", "report_fault"):
				spec = importlib.util.spec_from_file_location(f"shadowed_{name}", tools / f"{name}.py")
				module = importlib.util.module_from_spec(spec)
				spec.loader.exec_module(module)
				self.assertEqual(Path(module.usage_record.__file__).resolve(), tools / "lib" / "usage_record.py")
				self.assertTrue(callable(module.kit_version))
			self.assertIs(sys.modules["lib"], fake)
		finally:
			for name, module in saved.items():
				if module is None:
					sys.modules.pop(name, None)
				else:
					sys.modules[name] = module


if __name__ == "__main__":
	unittest.main()
