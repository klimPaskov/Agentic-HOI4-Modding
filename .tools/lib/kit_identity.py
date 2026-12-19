"""Which kit release or revision this workspace runs. Shared by `report_fault.py` and `usage.py`."""

from __future__ import annotations

import contextlib
import json
import re
from pathlib import Path
from typing import List

KIT_REPOSITORY = "agentic-hoi4-modding"


def kit_version(root: Path) -> str:
	"""The kit release or revision Setup installed (from `.hoi4-mod-setup/`), `source checkout` in the kit's own
	repository, else `unknown`. Only a release name or a short revision ever goes out."""
	found: List[str] = []

	def walk(item: object) -> None:
		if isinstance(item, dict):
			if KIT_REPOSITORY in str(item.get("repository", "")).lower():
				release = item.get("release")
				revision = item.get("resolved_revision") or item.get("revision")
				if isinstance(release, str) and re.fullmatch(r"v?\d+(?:\.\d+){1,3}(?:-[0-9A-Za-z.]+)?", release):
					found.append(release)
				elif isinstance(revision, str) and re.fullmatch(r"[0-9a-f]{40}", revision):
					found.append(revision[:12])
			for value in item.values():
				walk(value)
		elif isinstance(item, list):
			for value in item:
				walk(value)

	folder = root / ".hoi4-mod-setup"
	if folder.is_dir():
		for path in sorted(folder.glob("*.json")):
			with contextlib.suppress(OSError, ValueError):
				walk(json.loads(path.read_text(encoding="utf-8")))
	if found:
		return found[0]
	return "source checkout" if (root / "hoi4-mod-setup.manifest.json").is_file() else "unknown"


def semver_or_zero(version: str) -> str:
	"""The version as semver for a usage record: a release name such as `v2.4.0` becomes `2.4.0`, and anything else
	(`source checkout`, `unknown`, a short revision) becomes `0.0.0`."""
	found = re.fullmatch(r"v?(\d{1,6}\.\d{1,6}\.\d{1,6})(-[0-9A-Za-z.-]{1,32})?", version.strip())
	return found.group(1) + (found.group(2) or "") if found else "0.0.0"
