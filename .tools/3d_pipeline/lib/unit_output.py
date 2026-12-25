"""Copy a checked unit from its private build into a mod, without replacing an earlier unit."""

from __future__ import annotations

import re
import shutil
import time
from contextlib import contextmanager
from pathlib import Path

from . import pdx_script

IDENTIFIER = re.compile(r"[a-z][a-z0-9_]*")
DEFINITION = re.compile(r"\b(?:entity|pdxmesh|animation)\s*=\s*\{", re.I)


def named_blocks(text):
    """Read direct names only. Nested state and attachment names are not definitions."""
    stack = [pdx_script.parse(text)]
    while stack:
        for kind, value in stack.pop():
            if isinstance(value, list):
                if kind.casefold() in ("entity", "pdxmesh", "animation"):
                    for key, name in value:
                        if key.casefold() == "name" and isinstance(name, str):
                            yield kind.casefold(), name, value
                else:
                    stack.append(value)


def names_in(text):
    for kind, name, _ in named_blocks(text):
        yield kind, name


def definitions(source: Path, wanted: set[str] | None = None) -> set[str]:
    """Collect actual definitions even when states or other blocks precede their name."""
    text = source.read_text(encoding="utf-8-sig", errors="replace")
    if wanted:
        folded = text.casefold()
        if not any(identifier in folded for identifier in wanted):
            return set()
    if not DEFINITION.search(text):
        return set()
    return {name.casefold() for _, name in names_in(text)}


def check_destination(mod: Path, name: str, aliases: list[str], filenames=()) -> None:
    """Check user files both before spending build time and immediately before install."""
    if not IDENTIFIER.fullmatch(name):
        raise ValueError(f"use small letters, digits and underscores for the unit name: {name}")
    if not (mod / "descriptor.mod").is_file():
        raise ValueError(f"no descriptor.mod in {mod}. Give --mod the root folder of the mod")
    gfx = mod / "gfx"
    if not gfx.resolve().is_relative_to(mod.resolve()):
        raise ValueError(f"{gfx} leads outside the mod. Use a mod with a local gfx folder")
    files = {f"{name}.asset", f"{name}.gfx", *filenames}
    if aliases:
        files.add(f"zz_{name}.asset")
    for path in (gfx / "entities").glob("*"):
        if path.name.casefold() in files:
            raise ValueError(f"{path} exists already. Use a new unit name")
    wanted = {s.casefold() for s in [*aliases, f"{name}_entity", f"{name}_mesh"]}
    for path in gfx.rglob("*"):
        if path.suffix.lower() not in (".asset", ".gfx") or not path.is_file():
            continue
        overlap = wanted.intersection(definitions(path, wanted))
        if overlap:
            raise ValueError(f"{path} already defines {sorted(overlap)[0]}. Choose an unused unit name or country")


def _files(build: Path, mod: Path, name: str) -> list[tuple[Path, Path]]:
    files = []
    identifiers = set()
    for source in sorted((build / "gfx").rglob("*")):
        if not source.is_file():
            continue
        if not source.resolve().is_relative_to(build.resolve()):
            raise ValueError(f"source outside the build: {source}")
        files.append((source, mod / source.relative_to(build)))
        if source.suffix.lower() in (".asset", ".gfx"):
            identifiers.update(definitions(source))
    if not files or not any(src.suffix == ".mesh" for src, _ in files):
        raise ValueError(f"no exported mesh in {build}/gfx. Build the unit before installing it")
    filenames = {p.name.casefold() for p, _ in files if p.parent == build / "gfx/entities"}
    check_destination(mod, name, sorted(identifiers), filenames)
    if (build / "CREDITS.md").is_file():
        files.append((build / "CREDITS.md", mod / "docs" / f"CREDITS-{name}.md"))
    for _, target in files:
        if not target.resolve().is_relative_to(mod.resolve()):
            raise ValueError(f"{target} leads outside the mod. Use a local destination")
        if target.exists() or target.is_symlink():
            raise ValueError(f"{target} already exists. Use a new unit name")
    return files


@contextmanager
def _installing(mod: Path):
    """Serialize the short installation so different names cannot race for one sprite."""
    lock = mod / ".unit-install"
    for _ in range(100):
        try:
            lock.mkdir()
            break
        except FileExistsError:
            time.sleep(.1)
    else:
        raise ValueError(f"{mod} is busy. Retry after the other install, or remove {lock} if it was interrupted")
    try:
        yield
    finally:
        lock.rmdir()


def install(build: Path, mod: Path, name: str) -> None:
    """Copy only game files and credits. Fail without changing existing files."""
    with _installing(mod):
        _copy(_files(build, mod, name), name)


def _copy(files: list[tuple[Path, Path]], name: str) -> None:
    created = []
    try:
        for source, target in files:
            target.parent.mkdir(parents=True, exist_ok=True)
            with source.open("rb") as src, target.open("xb") as dst:
                created.append(target)
                shutil.copyfileobj(src, dst)
    except (OSError, KeyboardInterrupt) as error:
        for target in reversed(created):
            target.unlink(missing_ok=True)
        if isinstance(error, KeyboardInterrupt):
            raise
        raise ValueError(f"could not install {name}. Check the mod folder and available space. {error}") from error
