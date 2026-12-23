"""Refuse two kinds of command that stand still for minutes: a file search from the root of a disk, and a waiting loop.

An agent looked for one small file with `find / -name ...`. The answer was not needed any more, the search went on for half an hour
beside the build and took a tenth of the processor. Another asked every five seconds whether a reviewer had written "pass" and slept five
minutes, because the answer was "needs-fix". The end of a helper or a background command wakes the chat by itself. The pre-tool hook of `model_ceiling.py` sees every command and asks here.
"""

import re

ROOT = r"[\"']?(?:/|/[a-zA-Z]/?|[a-zA-Z]:[\\/]*|/(?:mnt/[a-z]|Users|home)/?)[\"']?(?=\s|$|[;|&)])"
FIND = re.compile(rf"(?:^|[;|&(\n]|\bsudo\s)\s*find\s+(?:-[HLP]\s+)*{ROOT}([^;|&\n]*)")
LIST = re.compile(rf"\b(?:Get-ChildItem|gci|dir|ls)\b(?=[^;|\n]*-Recurse)[^;|\n]*?\s{ROOT}", re.IGNORECASE)
LOOP = re.compile(r"(?:^|[;|&({\n])\s*(?:until\b|while\b|for\b[^;\n]*?(?:\bseq\b|\{\d+\.\.\d+|\(\())(?:(?![;\n]\s*done\b).)*?(?:\bsleep\s+[\d.$\"]|\bStart-Sleep\b)", re.IGNORECASE | re.DOTALL)
WAIT = ("This loop blocks the chat, and it never ends when the word it looks for is not written. The end of a helper or of a background "
	"command wakes you by itself. Go on with the next piece, show the user what is finished, or end your turn. To watch something that "
	"cannot wake you, run the loop with `run_in_background: true`.")
REASON = ("This searches the whole disk and can run for half an hour beside the build. Search in the mod folder, the game folder or the "
	"folder the tool named in its answer, or limit it with `-maxdepth 3`. A picture of HOI4 Agent Tools has its full path in the answer.")


def refusal(command: str, background: bool = False) -> str:
	"""Why this command is refused, or an empty string."""
	found = FIND.search(command)
	if (found and "-maxdepth" not in found.group(1)) or LIST.search(command):
		return REASON
	if not background and LOOP.search(command):
		return WAIT
	return ""
