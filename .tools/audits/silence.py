"""Remind a live build that the user waits. In a live build the user sits beside the chat and sees nothing but its messages. When the last
one is older than five minutes, the pre-tool hook of `model_ceiling.py` adds one sentence to the next command. It never refuses anything.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

LIMIT = 5 * 60  # seconds without a message
AGAIN = 3 * 60  # seconds between two reminders
TAIL = 600_000  # bytes read from the end of the transcript
STATE = Path(".tmp/silence.json")
TEXT = ("The user is watching this live build and has read nothing from you for {minutes} minutes. Before you go on, write two sentences: "
	"what is finished and what comes next. Link the newest picture, and ask one thing they can decide if there is one.")


def read_by_the_user(entry: Dict[str, Any]) -> bool:
	"""Whether this entry is a message between the user and the agent. Reports of helpers, notes of hooks and pictures the agent reads are
	written down as `user` entries too, and the user sees none of them."""
	message = entry.get("message")
	content = message.get("content") if isinstance(message, dict) else None
	parts = [content] if isinstance(content, str) else [str(part.get("text") or "") for part in content if isinstance(part, dict) and part.get("type") == "text"] if isinstance(content, list) else []
	texts = [part.strip() for part in parts if part.strip()]
	if entry.get("type") != "user":
		return bool(texts)
	origin = entry.get("origin")
	if entry.get("isMeta") or (isinstance(origin, dict) and origin.get("kind") not in (None, "human")):
		return False
	return any(not text.startswith(("<task-notification>", "<system-reminder>", "Stop hook feedback:", "This session is being continued")) for text in texts)


def last_message(transcript: Path) -> Optional[float]:
	"""When the user last wrote or was last written to, as a timestamp. None when the end of the transcript does not say."""
	try:
		with transcript.open("rb") as handle:
			handle.seek(max(0, transcript.stat().st_size - TAIL))
			lines = handle.read().decode("utf-8", errors="replace").splitlines()
	except OSError:
		return None
	oldest = None
	for line in reversed(lines):
		try:
			entry = json.loads(line)
			when = datetime.fromisoformat(str(entry["timestamp"]).replace("Z", "+00:00")).timestamp()
		except (ValueError, KeyError, TypeError):
			continue
		if entry.get("isSidechain"):
			continue
		oldest = when
		if read_by_the_user(entry):
			return when
	return oldest


def reminder(root: Path, payload: Dict[str, Any], now: Optional[float] = None) -> str:
	"""The sentence for the main chat of a live build, or an empty string."""
	transcript = str(payload.get("transcript_path") or "")
	if payload.get("agent_id") or not transcript:
		return ""
	now = datetime.now(timezone.utc).timestamp() if now is None else now
	since = last_message(Path(transcript))
	if since is None or now - since < LIMIT:
		return ""
	state = root / STATE
	try:
		if now - float(json.loads(state.read_text(encoding="utf-8"))["at"]) < AGAIN:
			return ""
	except (OSError, ValueError, KeyError, TypeError):
		pass
	try:
		state.parent.mkdir(parents=True, exist_ok=True)
		state.write_text(json.dumps({"at": now}), encoding="utf-8")
	except OSError:
		return ""  # without the note it would repeat at every command
	return TEXT.format(minutes=round((now - since) / 60))
