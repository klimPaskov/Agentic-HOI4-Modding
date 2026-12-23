"""Refuse a file search that starts at the root of a disk.

An agent looked for one small file with `find / -name ...`. The answer was not needed any more, the search went on for half an hour
beside the build and took a tenth of the processor. The pre-tool hook of `model_ceiling.py` sees every command and asks here.
"""

import re

ROOT = r"[\"']?(?:/|/[a-zA-Z]/?|[a-zA-Z]:[\\/]*|/(?:mnt/[a-z]|Users|home)/?)[\"']?(?=\s|$|[;|&)])"
FIND = re.compile(rf"(?:^|[;|&(\n]|\bsudo\s)\s*find\s+(?:-[HLP]\s+)*{ROOT}([^;|&\n]*)")
LIST = re.compile(rf"\b(?:Get-ChildItem|gci|dir|ls)\b(?=[^;|\n]*-Recurse)[^;|\n]*?\s{ROOT}", re.IGNORECASE)
REASON = ("This searches the whole disk and can run for half an hour beside the build. Search in the mod folder, the game folder or the "
	"folder the tool named in its answer, or limit it with `-maxdepth 3`. A picture of HOI4 Agent Tools has its full path in the answer.")


def refusal(command: str) -> str:
	"""Why this command is refused, or an empty string."""
	found = FIND.search(command)
	if (found and "-maxdepth" not in found.group(1)) or LIST.search(command):
		return REASON
	return ""
