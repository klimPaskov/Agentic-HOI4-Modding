#!/usr/bin/env python3
"""Bring a chat that runs already the lessons and requests saved since it last looked.

A chat reads the learned preferences and lessons once, at its start. Claude Code runs this through `news.sh` after each
step and at each message, so a correction saved in one chat reaches the other chats of the mod, and a preference of the
user the chats of every mod, without being said again. It also brings the new lines of `docs/plans/requests.md`, the
tasks a talk chat leaves for the chat that builds. The chat that saved a line hears nothing of it: the line is in the
step that wrote it. Nothing changed, a file that cannot be read or any fault gives no output.

    news.py start|step <project root>    (the hook's JSON on stdin)
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional

import learn

KEEP_DAYS = 14
MOST = 8
LONGEST = 320
# File times can lag the clock a little, so the memory is dated just before the files were read.
CLOCK_SLACK = 0.05


def memory_path(home: Path, session: str) -> Path:
    return home / "news" / (re.sub(r"[^A-Za-z0-9_-]", "", session) + ".json")


def store_items(path: Path) -> Optional[Dict[str, str]]:
    """Id and text of the items in force, or None when the file is missing or damaged, so nothing counts as withdrawn."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return None
    if not lines or not lines[0].startswith("# "):
        return None
    found: Dict[str, str] = {}
    for line in lines:
        if line.startswith(("<<<<<<< ", ">>>>>>> ")):
            return None
        if line.startswith("- ["):
            item = learn.parse_item(line)
            if item is None:
                return None
            if item.status in learn.VISIBLE:
                found[item.id] = item.text
    return found


def requests(path: Path) -> Optional[Dict[str, str]]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return None
    return {line[2:].strip(): line[2:].strip() for line in lines if line.startswith("- ")}


def read_all(ctx: learn.Context, old: Dict[str, Dict[str, str]]) -> Dict[str, Dict[str, str]]:
    table = learn.stores(ctx)
    found = {
        "user": store_items(table["user"].path),
        "outbox": store_items(learn.outbox_doc(ctx).path),
        "project": store_items(table["project"].path),
        "requests": requests(ctx.root / "docs" / "plans" / "requests.md"),
    }
    return {name: value if value is not None else old.get(name, {}) for name, value in found.items()}


def written_here(text: str, step: str) -> bool:
    """Whether this step's own input or output holds the line, as it does in the chat that wrote or just read it."""
    return any(json.dumps(text[:50], ensure_ascii=plain)[1:-1] in step for plain in (True, False))


def changes(old: Dict[str, Dict[str, str]], new: Dict[str, Dict[str, str]], step: str) -> List[str]:
    before = {text for name in ("user", "outbox", "project", "own") for text in old.get(name, {}).values()}
    after = {text for name in ("user", "outbox", "project") for text in new.get(name, {}).values()}
    lines: List[str] = []
    for name, who in (("user", "preference of the user, every mod"), ("outbox", "preference of the user"),
            ("project", "lesson of this mod")):
        lines += [f"- [{key}] ({who}) {text[:LONGEST]}" for key, text in new.get(name, {}).items()
            if text not in before and not written_here(text, step)]
    for name in ("user", "project"):
        lines += [f"- [{key}] no longer holds: {text[:LONGEST]}" for key, text in old.get(name, {}).items()
            if text not in after and not written_here(text, step)
            and not re.search(rf"\b(?:archive|supersede|patch)\s+{key}\b", step)]
    lines += [f"- Request for the chat that builds this mod (if that is not you, leave it): {text[:LONGEST]}"
        for text in new.get("requests", {}) if text not in old.get("requests", {}) and not written_here(text, step)]
    return lines


def load(path: Path) -> Optional[Dict[str, Dict[str, str]]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not all(isinstance(value, dict) for value in data.values()):
        return None
    return data


def save(path: Path, data: Dict[str, Dict[str, str]], moment: float) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    spare = path.with_name(f"{path.name}.{os.getpid()}")
    with spare.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(data, handle, ensure_ascii=False)
    os.utime(spare, (moment, moment))
    os.replace(spare, path)


def forget_old(folder: Path) -> None:
    for path in folder.iterdir():
        if time.time() - path.stat().st_mtime > KEEP_DAYS * 86400:
            path.unlink()


def heard(ctx: learn.Context, session: str, texts: List[str]) -> None:
    """A hook of this chat saved these rules itself and already told it, so they are no news to it."""
    path = memory_path(ctx.home, session)
    data = load(path)
    if not session or data is None:
        return
    data["own"] = {str(number): text for number, text in enumerate(texts)}
    save(path, data, path.stat().st_mtime - 1)


def look(ctx: learn.Context, event_name: str, step: str) -> str:
    """The hook's answer for one event: the news as JSON, or nothing."""
    event = json.loads(step)
    session = str(event.get("session_id") or "")
    if not session or event.get("agent_id"):
        return ""
    moment = time.time() - CLOCK_SLACK
    path = memory_path(ctx.home, session)
    old = None if event_name == "start" else load(path)
    new = read_all(ctx, old or {})
    lines = changes(old, new, step) if old is not None else []
    save(path, new, moment)
    if old is None:
        forget_old(path.parent)
    if not lines:
        return ""
    if len(lines) > MOST:
        lines[MOST:] = [f"- {len(lines) - MOST} more: run `python -B .tools/learn/learn.py digest`"]
    text = "\n".join(["Saved outside this chat while you work. It holds from your next step, also for work half done. "
        "Do not report it unless it changes your answer."] + lines)
    return json.dumps({"hookSpecificOutput": {"hookEventName": str(event.get("hook_event_name") or "PostToolUse"),
        "additionalContext": text}})


def main() -> int:
	# Information only: a fault of any kind never reaches the chat.
	with contextlib.suppress(Exception):
		step = sys.stdin.buffer.read().decode("utf-8", "replace")
		ctx = learn.Context(Path(sys.argv[2]).resolve(), learn.home_folder(), "")
		answer = look(ctx, sys.argv[1], step)
		if answer:
			sys.stdout.buffer.write(answer.encode("utf-8"))
	return 0


if __name__ == "__main__":
    raise SystemExit(main())
