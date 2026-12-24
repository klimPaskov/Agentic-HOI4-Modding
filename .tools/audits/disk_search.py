"""Refuse commands that stand still for minutes (a file search from the root of a disk, a waiting loop) and the undo of too much.

An agent looked for one small file with `find / -name ...`. The answer was not needed any more, the search went on for half an hour
beside the build and took a tenth of the processor. Another asked every five seconds whether a reviewer had written "pass" and slept five
minutes, because the answer was "needs-fix". A map helper undid its own land with `rm -rf map history` and took the country file that
another agent had just finished. The end of a helper or a background command wakes the chat by itself. The pre-tool hook of `model_ceiling.py` sees every command and asks here.
"""

import re

ROOT = r"[\"']?(?:/|/[a-zA-Z]/?|[a-zA-Z]:[\\/]*|/(?:mnt/[a-z]|Users|home)/?)[\"']?(?=\s|$|[;|&)])"
FIND = re.compile(rf"(?:^|[;|&(\n]|\bsudo\s)\s*find\s+(?:-[HLP]\s+)*{ROOT}([^;|&\n]*)")
LIST = re.compile(rf"\b(?:Get-ChildItem|gci|dir|ls)\b(?=[^;|\n]*-Recurse)[^;|\n]*?\s{ROOT}", re.IGNORECASE)
LOOP = re.compile(r"(?:^|[;|&({\n])\s*(?:until\b|while\b|for\b[^;\n]*?(?:\bseq\b|\{\d+\.\.\d+|\(\())(?:(?![;\n]\s*done\b).)*?(?:\bsleep\s+[\d.$\"]|\bStart-Sleep\b)", re.IGNORECASE | re.DOTALL)
WAIT = ("This loop blocks the chat, and it never ends when the word it looks for is not written. The end of a helper or of a background "
	"command wakes you by itself. Go on with the next piece, show the user what is finished, or end your turn. To watch something that "
	"cannot wake you, run the loop with `run_in_background: true`.")
PARTS = r"(?:common|events|gfx|history|interface|localisation|map|music|portraits|sound)(?:/(?:countries|states|units|english|national_focus))?"
FOLDER = rf"[\"']?(?:\./)?(?:{PARTS}/?(?:\*+)?|\.|\./?\*)[\"']?(?=\s|$|[;|&)])"
WIPE = re.compile(rf"(?:^|[;|&(\n])\s*(?:rm\s+(?=[^;|&\n]*-[a-zA-Z]*[rR])|(?:Remove-Item|ri)\b(?=[^;|\n]*-Recurse))[^;|&\n]*?(?<=\s){FOLDER}", re.IGNORECASE)
RESET = re.compile(r"\bgit\s+(?:clean\s+-[a-zA-Z]*f|reset\s+--hard|(?:checkout(?:\s+HEAD)?\s+--|restore)\s+\.(?:\s|$)|stash(?:\s+push)?\s*(?:$|[;|&]))")
ELSEWHERE = re.compile(r"(?:^|[;|&(\n])\s*cd\s+[^;|&\n]*(?:tmp|temp|scratch)", re.IGNORECASE)
UNDO = ("This removes more than your own work: other helpers write in the same folders at this moment. Undo only the files you wrote, one by "
	"one. `git status --short` lists the new and changed ones, and the answer of a map or write tool names the files it wrote.")
REASON = ("This searches the whole disk and can run for half an hour beside the build. Search in the mod folder, the game folder or the "
	"folder the tool named in its answer, or limit it with `-maxdepth 3`. A picture of HOI4 Agent Tools has its full path in the answer.")


def refusal(command: str, background: bool = False) -> str:
	"""Why this command is refused, or an empty string."""
	found = FIND.search(command)
	if (found and "-maxdepth" not in found.group(1)) or LIST.search(command):
		return REASON
	if (WIPE.search(command) or RESET.search(command)) and not ELSEWHERE.search(command):
		return UNDO
	if not background and LOOP.search(command):
		return WAIT
	return ""
