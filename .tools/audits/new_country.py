#!/usr/bin/env python3
"""Write the name list a new country needs to load (`country_rules.py` reports a mod without it), and a start scenario on request.

Add the tag and the history file first, then run once per tag from the mod root:

	python -B .tools/audits/new_country.py KSM --male "Brannoc,Hale" --female "Ilsa" --surnames "Karrowick,Halloran"

It writes `common/names/<TAG>_names.txt`. The country then stands in the normal 1936 start, where the player picks it on the map.
Only when the user asked for a scenario of its own, add `--scenario --title "..." --desc "..." --country-desc "..."`: that also
writes `common/bookmarks/<TAG>_bookmark.txt` and its English localisation, in the shapes of the base game's `common/names/00_names.txt` and `common/bookmarks/*.txt`. A part the mod already has is
kept, and no existing file is overwritten. Exit 2, with nothing written, when a part cannot be written.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import country_rules
from lib import game as game_folder

REPO_ROOT = Path(__file__).resolve().parents[2]


def words(value: str) -> List[str]:
	found = [word.strip() for word in value.split(",") if word.strip()]
	if not found or any('"' in word for word in found):
		raise argparse.ArgumentTypeError("a comma-separated list of names without double quotes is needed")
	return found


def text(value: str) -> str:
	if not value.strip() or '"' in value or "\n" in value:
		raise argparse.ArgumentTypeError("one line of text without double quotes is needed")
	return value.strip()


def quoted(names: List[str]) -> str:
	return " ".join(f'"{name}"' for name in names)


def names_file(args: argparse.Namespace) -> str:
	return (f"{args.tag} = {{\n\tmale = {{\n\t\tnames = {{ {quoted(args.male)} }}\n\t}}\n"
		f"\tfemale = {{\n\t\tnames = {{ {quoted(args.female)} }}\n\t}}\n"
		f"\tsurnames = {{ {quoted(args.surnames)} }}\n\tcallsigns = {{ }}\n}}\n")


def ruling_party(root: Path, tag: str) -> str:
	for path in country_rules.folder_files(root, "history/countries"):
		if path.name.startswith(tag):
			match = re.search(r"\bruling_party\s*=\s*(\w+)", country_rules.read(path))
			if match:
				return match.group(1)
	return "neutrality"


def bookmark_file(args: argparse.Namespace, ideology: str) -> str:
	tag = args.tag
	lists = "".join(f"\t\t\t{key} = {{ {' '.join(values)} }}\n" for key, values in (("ideas", args.ideas), ("focuses", args.focuses)) if values)
	seed = int.from_bytes(tag.encode("ascii"), "big") % 90000 + 10000  # each bookmark has its own weather seed
	minor = "\t\t\tminor = yes\n" if args.minor else ""
	return (f'bookmarks = {{\n\tbookmark = {{\n\t\tname = "{tag}_BOOKMARK_NAME"\n\t\tdesc = "{tag}_BOOKMARK_DESC"\n'
		f'\t\tdate = {args.date}\n\t\tpicture = "GFX_select_date_1936"\n\t\tdefault_country = "{tag}"\n'
		f'\t\t"{tag}" = {{\n\t\t\thistory = "{tag}_BOOKMARK_COUNTRY_DESC"\n{minor}\t\t\tideology = {ideology}\n{lists}\t\t}}\n'
		'\t\t"---" = {\n\t\t\thistory = "OTHER_GATHERING_STORM_DESC"\n\t\t}\n'  # the base game's "other countries" entry
		f"\t\teffect = {{ randomize_weather = {seed} }}\n\t}}\n}}\n")


def localisation_file(args: argparse.Namespace) -> str:
	entries = (("NAME", args.title), ("DESC", args.desc), ("COUNTRY_DESC", args.country_desc))
	return "﻿l_english:\n" + "".join(f' {args.tag}_BOOKMARK_{key}: "{value}"\n' for key, value in entries)


def planned(args: argparse.Namespace) -> Dict[str, str]:
	"""Relative path -> content of every missing part."""
	files: Dict[str, str] = {}
	block = country_rules.name_blocks(args.root).get(args.tag)
	if block is None:
		files[f"common/names/{args.tag}_names.txt"] = names_file(args)
	elif not country_rules.has_names(block):
		raise ValueError(f"`common/names/` already has a {args.tag} block without male names or surnames: complete it by hand")
	if args.scenario and args.tag not in country_rules.bookmark_tags(args.root):
		files[f"common/bookmarks/{args.tag}_bookmark.txt"] = bookmark_file(args, args.ideology or ruling_party(args.root, args.tag))
		files[f"localisation/english/{args.tag}_bookmark_l_english.yml"] = localisation_file(args)
	return files


def parse(argv: Optional[List[str]]) -> argparse.Namespace:
	parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
	parser.add_argument("tag")
	for flag in ("--male", "--female", "--surnames"):
		parser.add_argument(flag, type=words, required=True, help="comma-separated, from the mod's setting")
	parser.add_argument("--scenario", action="store_true", help="also write a start scenario of its own, only when the user asked for one")
	parser.add_argument("--title", type=text, help="with --scenario: its name")
	parser.add_argument("--desc", type=text, help="with --scenario: its description")
	parser.add_argument("--country-desc", type=text, help="the country's text on the selection screen")
	parser.add_argument("--ideas", type=words, default=[], help="up to 3 idea ids shown on the country card")
	parser.add_argument("--focuses", type=words, default=[], help="up to 4 focus ids shown on the country card")
	parser.add_argument("--ideology", help="default: the history file's ruling_party, else neutrality")
	parser.add_argument("--minor", action="store_true", help="a minor country (its focus tree must not be `default = yes`)")
	parser.add_argument("--date", default="1936.1.1.12", help="the start the mod plays from")
	parser.add_argument("--root", type=Path, default=REPO_ROOT, help=argparse.SUPPRESS)
	parser.add_argument("--game", type=Path, help="base game folder (default: found like the checks)")
	args = parser.parse_args(argv)
	if args.scenario and not (args.title and args.desc and args.country_desc):
		parser.error("--scenario needs --title, --desc and --country-desc")
	return args


def main(argv: Optional[List[str]] = None) -> int:
	args = parse(argv)
	game = args.game or game_folder.game_dir()
	try:
		if not country_rules.vanilla_tags(game):
			raise ValueError("the base game was not found, so a base-game tag cannot be told apart: set HOI4_GAME_DIR or pass --game")
		if args.tag not in country_rules.own_tags(args.root, game):
			raise ValueError(f"{args.tag} is not a new country of this mod: add it to `common/country_tags/` "
				"and write its `history/countries/` file first")
		files = planned(args)
		taken = [name for name in files if (args.root / name).exists()]
		if taken:
			raise ValueError(f"will not overwrite {', '.join(taken)}")
	except ValueError as error:
		print(f"new_country: {error}", file=sys.stderr)
		return 2
	for name, content in files.items():
		path = args.root / name
		path.parent.mkdir(parents=True, exist_ok=True)
		path.write_bytes(content.encode("utf-8"))
		print(f"wrote {name}")
	if not files:
		print(f"{args.tag} already has what it needs")
	return 0


if __name__ == "__main__":
	sys.exit(main())
