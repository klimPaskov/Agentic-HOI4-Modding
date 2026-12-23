"""Tests for the news of running chats (`.tools/learn/news.py` and `news.sh`)."""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

LEARN = Path(__file__).resolve().parents[1] / "learn"
sys.path.insert(0, str(LEARN))

import learn
import news


class News(unittest.TestCase):
	def setUp(self) -> None:
		temp = tempfile.TemporaryDirectory()
		self.addCleanup(temp.cleanup)
		base = Path(temp.name)
		self.home, self.mod, self.other = base / "home", base / "mod", base / "other"
		self.mod.mkdir()
		self.other.mkdir()
		for chat, root in (("a", self.mod), ("b", self.mod), ("c", self.other)):
			self.assertEqual(self.look(chat, root, event="start"), "")

	def look(self, chat: str, root: Path, step: str = "", event: str = "step") -> str:
		ctx = learn.Context(root, self.home, "2026-11-01")
		payload = json.dumps({"session_id": chat, "hook_event_name": "PostToolUse", "tool_response": step})
		answer = news.look(ctx, event, payload)
		return json.loads(answer)["hookSpecificOutput"]["additionalContext"] if answer else ""

	def note(self, root: Path, rule: str, scope: str = "project", command: str = "note") -> str:
		out = io.StringIO()
		args = ["note", "--scope", scope, "--origin", "user", rule] if command == "note" else command.split() + [rule]
		with contextlib.redirect_stdout(out):
			self.assertEqual(learn.main(["--root", str(root), *args], home=self.home, today="2026-11-01"), 0)
		return out.getvalue()

	def test_a_lesson_reaches_the_other_chat_once_and_not_its_writer(self) -> None:
		written = self.note(self.mod, "The capital is state 64.")
		self.assertEqual(self.look("a", self.mod, step=written), "")
		self.assertIn("The capital is state 64.", self.look("b", self.mod))
		self.assertEqual(self.look("b", self.mod), "")
		self.assertEqual(self.look("c", self.other), "")

	def test_a_user_preference_reaches_a_chat_of_another_mod(self) -> None:
		self.note(self.mod, "Keep commit messages short.", "user")
		self.assertIn("Keep commit messages short.", self.look("c", self.other))

	def test_a_changed_rule_arrives_with_the_one_it_replaces(self) -> None:
		self.note(self.mod, "The capital is state 42.")
		self.look("b", self.mod)
		written = self.note(self.mod, "The capital is state 64.", command="supersede P-001")
		text = self.look("b", self.mod)
		self.assertIn("state 64", text)
		self.assertIn("[P-001] no longer holds", text)
		self.assertEqual(self.look("a", self.mod, step=written + "learn.py supersede P-001"), "")

	def test_a_request_line_reaches_the_running_chats(self) -> None:
		path = self.mod / "docs" / "plans" / "requests.md"
		path.parent.mkdir(parents=True)
		path.write_text("- 2026-11-01 docs/plans/x/brief.md: fix the flag first\n", encoding="utf-8")
		self.assertIn("fix the flag first", self.look("b", self.mod))

	def test_nothing_changed_gives_no_output(self) -> None:
		self.assertEqual(self.look("b", self.mod), "")

	def test_a_damaged_file_disturbs_nothing(self) -> None:
		self.note(self.mod, "The capital is state 64.")
		self.look("b", self.mod)
		lessons = self.mod / "docs" / "mod" / "lessons.md"
		whole = lessons.read_bytes()
		for damaged in (b"\xff\xfe\x00", b"", whole[:-30], b"<<<<<<< ours\n" + whole):
			lessons.write_bytes(damaged)
			self.assertEqual(self.look("b", self.mod), "", damaged[:20])
		news.memory_path(self.home, "b").write_text("{broken", encoding="utf-8")
		self.assertEqual(self.look("b", self.mod), "")

	def test_a_rule_the_prompt_hook_saved_is_no_news_to_its_chat(self) -> None:
		self.note(self.mod, "Run the gate first.")
		news.heard(learn.Context(self.mod, self.home, "2026-11-01"), "a", ["Run the gate first."])
		self.assertEqual(self.look("a", self.mod), "")

	@unittest.skipUnless(shutil.which("sh"), "needs sh")
	def test_the_launcher_reports_news_and_is_silent_otherwise(self) -> None:
		env = dict(os.environ, HOI4_AGENT_HOME=self.home.as_posix())

		def launch() -> str:
			payload = json.dumps({"session_id": "b", "hook_event_name": "PostToolUse"}, separators=(",", ":"))
			done = subprocess.run(["sh", (LEARN / "news.sh").as_posix(), "step", self.mod.as_posix()], input=payload, env=env,
				capture_output=True, text=True, encoding="utf-8", timeout=60)
			self.assertEqual(done.returncode, 0, done.stderr)
			return done.stdout

		self.assertEqual(launch(), "")
		time.sleep(1.1)
		self.note(self.mod, "The capital is state 64.")
		self.assertIn("state 64", launch())
		self.assertEqual(launch(), "")

	@unittest.skipUnless(shutil.which("sh"), "needs sh")
	def test_no_hook_disturbs_a_session_without_python(self) -> None:
		root = LEARN.parents[1]
		settings = json.loads((root / ".claude" / "settings.json").read_text(encoding="utf-8"))
		commands = [hook["command"] for groups in settings["hooks"].values() for group in groups for hook in group["hooks"]]
		tools = "/usr/bin"
		if os.name != "nt":
			tools = str(self.home.parent / "bin")
			os.mkdir(tools)
			for name in ("sh", "cat", "dirname"):
				os.symlink(shutil.which(name), os.path.join(tools, name))
		env = dict(os.environ, HOI4_AGENT_HOME=self.home.as_posix(), CLAUDE_PROJECT_DIR=root.as_posix())
		payload = json.dumps({"session_id": "new", "tool_name": "Bash", "tool_input": {"command": "git commit"}}, separators=(",", ":"))
		for command in commands:
			done = subprocess.run(["sh", "-c", f"PATH='{tools}'; export PATH; {command}"], input=payload, env=env,
				capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
			self.assertEqual((done.returncode, done.stdout), (0, ""), (command, done.stderr))


if __name__ == "__main__":
	unittest.main()
