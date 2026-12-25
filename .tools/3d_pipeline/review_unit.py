"""Render a unit's exported files for an independent visual review, and record the reviewer's verdict.

Usage (from the repository root):

    py -3.13 -B .tools/3d_pipeline/review_unit.py gfx/models/units/<unit> --mod-root . --out <job>/review
    py -3.13 -B .tools/3d_pipeline/review_unit.py gfx/models/units/<unit> --out <job>/review --record reviewer_reply.md

The first form imports the `.mesh` and every `.anim` of the unit into Blender with io_pdx_mesh,
renders each clip from six views (front, left, back, right, the HOI4 map camera, below) at
fixed frames, one every `REVIEW_STEP` frames (half a second) and the last, plus the frames a kit check
flagged (`--findings`) and the clip's worst-stretch and worst-ground frames, and writes the contact
sheets of each clip to `<out>/sheets/` (`SHEET_ROWS` frames a page: `<clip>.png`, `<clip>_p2.png`). Back faces are culled as in the game and the
background is magenta, so holes show. It also writes `<out>/REVIEW_REQUEST.md`: the reviewer
prompt from `config/visual_review_prompt.md` with the sheet paths filled in.

Give that request, and only that request and the sheets, to a reviewer that has not seen how the
unit was made (a fresh subagent or a person). Save its whole reply and record it with the second
form. The unit passes only when the reply says `VERDICT: pass` and `DEFECTS: none`; anything else
records a fail with the reply kept next to the sheets. Put `<out>` in the job's evidence folder, never
under `gfx/`, or the renders ship with the mod.

Each clip also gets a diagnostics sheet (`<clip>_diagnostics.png`) at its worst-stretch, lowest and
highest frames, in flat colours that show what the checks measure: grey is fine, yellow to red is
surface stretched or squashed by 1.3 to 1.5 times or more, cyan is an open edge, blue is below the
ground, magenta is a hole or a back face. `--no-diagnostics` skips them. Both forms print a one-line
stage verdict and write it to `<out>/verdict_render.json` or `<out>/verdict.json`.

Review rounds (decision 3D-7). The bar stays at no defects, and rounds converge because every reviewer
gets the same request:

- `--note TEXT` (repeatable) or `--note-file FILE` adds fixed notes for the unit, the same every round,
  for example that a ragged, torn hem is the unit's intended look. Keep the file in the job folder.
- The reviewer goes through the quality bar item by item and ends the reply with a `CHECKLIST:` block,
  one line per item. A reply without every item is recorded as a fail. `--no-checklist` drops it.
- `--clips attack death` makes an intermediate round: only those clips and the rest pose are rendered
  and judged. Use it after changing some clips. A unit is accepted only after a full round, without
  `--clips`, by a new reviewer. The round is recorded in `<out>/review_scope.json` and in the verdict.

The camera angles are fixed (`VIEWS`), so every round shows the same views. The frames are fixed too: the
spread depends only on the clip's length, so every round shows the same frames of each clip. The frames a
check flagged and the measured extremes (worst stretch, lowest, highest) come on top, captioned with why
they are there, never in place of a fixed frame: the extremes move with small changes (the orc's lowest
attack frame moved from 18 to 38 between two rounds after a grounding change), so a round that showed only
them was not comparable with the one before (2026-11-16).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

PIPELINE_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PIPELINE_ROOT))

import numpy as np

from lib import heavy_job, pdx_binary, pdx_deform, stage_verdict

PROMPT = PIPELINE_ROOT / "config" / "visual_review_prompt.md"
BLENDER_SCRIPT = PIPELINE_ROOT / "blender" / "review_render.py"
VIEWS = ["front", "left", "back", "right", "hoi4", "below"]
DIAGNOSTIC_VIEWS = ["front", "left", "hoi4"]
LABEL_HEIGHT = 18
REVIEW_STEP = 15  # the fixed frames: one every half second at the game's 30 frames a second
SHEET_ROWS = 6  # frames a sheet page, so a long clip's tiles keep their size
LEGEND = "grey fine | yellow to red stretched or squashed 1.3x to 1.5x+ | cyan open edge | blue below ground | magenta hole or back face"


def owned_anims(folder: Path, stem: str, stems: List[str]) -> List[Path]:
    """The `.anim` files of `stem`, when a folder holds several units (a mount and its rider)."""

    owned = []
    for anim in sorted(folder.glob("*.anim")):
        owners = [candidate for candidate in stems if anim.stem.startswith(candidate + "_")]
        if owners and max(owners, key=len) == stem:
            owned.append(anim)
    return owned


def diffuse_maps(mesh_path: Path, gfx_texts: List[str]) -> Dict[str, str]:
    """Shape name -> diffuse texture path, from the `meshsettings` of the `.gfx` that registers the mesh.

    `"*"` holds a fallback: the folder's first `*diffuse*.dds`."""

    maps: Dict[str, str] = {}
    relative = mesh_path.as_posix()
    for text in gfx_texts:
        for block in re.finditer(r"pdxmesh\s*=\s*\{(.*?)\n\t\}", text, re.S):
            body = block.group(1)
            file_match = re.search(r'file\s*=\s*"([^"]+)"', body)
            if not file_match or not relative.lower().endswith(file_match.group(1).lower().lstrip("/")):
                continue
            for settings in re.finditer(r"meshsettings\s*=\s*\{(.*?)\}", body, re.S):
                name = re.search(r'name\s*=\s*"([^"]+)"', settings.group(1))
                index = re.search(r"\bindex\s*=\s*(\d+)", settings.group(1))
                if index and int(index.group(1)) != 0:
                    continue  # a shape's later stream (a tank's scrolling tracks) names its own maps in its mesh material
                texture = re.search(r'texture_diffuse\s*=\s*"([^"]+)"', settings.group(1))
                if name and texture and (mesh_path.parent / Path(texture.group(1)).name).exists():
                    maps[name.group(1)] = str(mesh_path.parent / Path(texture.group(1)).name)
    # the unit's own map first: a burn death's heap has its own `<stem>_ash_diffuse.dds`, which sorts before `<stem>_diffuse.dds`
    own = mesh_path.parent / f"{mesh_path.stem}_diffuse.dds"
    fallback = [own] if own.is_file() else sorted(mesh_path.parent.glob(f"{mesh_path.stem}*diffuse*.dds")) or sorted(mesh_path.parent.glob("*diffuse*.dds"))
    if fallback:
        maps["*"] = str(fallback[0])
    return maps


def specular_maps(mesh_path: Path) -> Dict[str, str]:
    """The packed specular map beside the mesh (`<stem>_specular.dds`, `_spec.dds`, or any `*spec*.dds`), for the PBR review tiles."""

    for pattern in (f"{mesh_path.stem}_specular.dds", f"{mesh_path.stem}_spec.dds", f"{mesh_path.stem}*spec*.dds", "*spec*.dds"):
        found = sorted(mesh_path.parent.glob(pattern))
        if found:
            return {"*": str(found[0])}
    return {}


def rider_attach(rider: Optional[Path], rider_stem: Optional[str], scale: float, roles: Dict[str, str], clip_names: List[str], node: str = "Saddle_Node") -> Optional[Dict[str, object]]:
    """The `attach` block of a render request: the rider entity's mesh, maps and one clip per mount clip, drawn on the mount's node.

    An attached entity's scale multiplies its parent's (lib/mount_size.py), so in the mount's mesh units the rider is scaled by its own
    entity scale. `roles` maps a mount role to the rider role it plays then (a rider's idle while the mount moves); a role not named plays
    the rider's clip of the same role, or its idle."""

    if rider is None:
        return None
    meshes = sorted(rider.glob("*.mesh"))
    mesh = next((m for m in meshes if m.stem == rider_stem), meshes[0] if meshes else None)
    if mesh is None:
        raise SystemExit(f"no rider .mesh in {rider}")
    anims = {anim.stem[len(mesh.stem) + 1:]: anim for anim in owned_anims(rider, mesh.stem, [m.stem for m in meshes])}
    clips = {}
    for name in clip_names:
        role = name.rsplit("_", 1)[-1]
        wanted = roles.get(role, role)
        anim = anims.get(wanted) or anims.get("idle")
        if anim is not None:
            clips[name] = str(anim.resolve())
    return {"mesh": str(mesh.resolve()), "node": node, "scale": float(scale), "diffuse": diffuse_maps(mesh.resolve(), []),
            "specular": specular_maps(mesh.resolve()), "clips": clips}


def gfx_texts(mod_root: Optional[Path]) -> List[str]:
    if mod_root is None:
        return []
    texts = []
    for folder in ("gfx/entities", "interface", "gfx"):
        for path in sorted((mod_root / folder).glob("*.gfx")):
            try:
                texts.append(path.read_text(encoding="utf-8-sig", errors="replace"))
            except OSError:
                continue
    return texts


def pick_frames(mesh: pdx_deform.SkinnedMesh, anim_path: Path, count: int) -> List[int]:
    """Evenly spaced sample indices plus the worst-stretch frame, the lowest and highest frames, and the frame where a bone
    moves furthest from its first-frame place (`peak_motion_frame`)."""

    anim = pdx_deform.load_anim(anim_path)
    last = max(anim.frames - 1, 0)
    frames = {round(last * k / max(count - 1, 1)) for k in range(count)}
    peak = peak_motion_frame(anim)
    if peak is not None:
        frames.add(peak)
    if mesh.skinned and anim.frames:
        report = pdx_deform.deformation_report(mesh, anim)
        frames.update((report.worst_frame, report.lowest_frame, report.highest_frame))
    return sorted(frame for frame in frames if 0 <= frame <= last)


def spread_frames(frames: int, step: int = REVIEW_STEP) -> List[int]:
    """The fixed frames of a clip of `frames` samples: 0, `step`, 2 x `step` and so on, and the last."""

    last = max(frames - 1, 0)
    return sorted(set(range(0, last + 1, max(step, 1))) | {last})


def flagged_frames(findings_files: List[Path], clip: str) -> Dict[int, str]:
    """{sample frame: the rules} of the findings in the JSON reports (`{"findings": [...]}`, as `tripo/tripo_checks.py --json` writes)
    whose subject is `clip` (or its role) and that name a frame."""

    out: Dict[int, List[str]] = {}
    role = clip.rsplit("_", 1)[-1]
    for path in findings_files:
        for item in json.loads(Path(path).read_text(encoding="utf-8")).get("findings", []):
            frame = item.get("frame")
            if isinstance(frame, int) and str(item.get("subject")) in (clip, role):
                rules = out.setdefault(frame, [])
                if str(item.get("rule")) not in rules:
                    rules.append(str(item.get("rule")))
    return {frame: " ".join(rules) for frame, rules in out.items()}


def review_frames(mesh: pdx_deform.SkinnedMesh, anim_path: Path, step: int = REVIEW_STEP, flagged: Optional[Dict[int, str]] = None,
                  count: Optional[int] = None) -> Tuple[List[int], Dict[int, str]]:
    """(sample frames, {frame: why it is shown}) of one clip: the fixed spread (`spread_frames`, or `count` evenly spaced frames), then
    the frames a check flagged, the frame a bone moves furthest (`peak_motion_frame`) and the worst-stretch, lowest and highest frames on
    top. A fixed frame is labelled only when a check flagged it or it is an extreme too."""

    anim = pdx_deform.load_anim(anim_path)
    last = max(anim.frames - 1, 0)
    fixed = sorted({round(last * k / max(count - 1, 1)) for k in range(count)}) if count else spread_frames(anim.frames, step)
    labels: Dict[int, List[str]] = {}
    for frame, rules in (flagged or {}).items():
        if 0 <= frame <= last:
            labels.setdefault(frame, []).append(f"flagged {rules}")
    peak = peak_motion_frame(anim)
    if peak is not None and 0 <= peak <= last:
        labels.setdefault(peak, []).append("furthest move")
    if mesh.skinned and anim.frames:
        report = pdx_deform.deformation_report(mesh, anim)
        for frame, why in ((report.worst_frame, "worst stretch"), (report.lowest_frame, "lowest"), (report.highest_frame, "highest")):
            if 0 <= frame <= last:
                labels.setdefault(frame, []).append(why)
    frames = sorted(set(fixed) | set(labels))
    return frames, {frame: ", ".join(labels[frame]) for frame in frames if frame in labels}


def peak_motion_frame(anim) -> Optional[int]:
    """The frame where one bone's translation is furthest from its first frame, or None when nothing moves.

    A tank's gun recoil peaks at frame 4 of a 149-frame attack and lasts about 20 frames, so evenly spaced frames missed it
    and two fresh reviewers saw no shot fired."""

    best, frame = 1e-6, None
    for channel in anim.channels.values():
        moves = np.asarray(channel.get("t", []), dtype=float)
        if moves.ndim != 2 or len(moves) < 2:
            continue
        distance = np.linalg.norm(moves - moves[0], axis=1)
        if float(distance.max()) > best:
            best, frame = float(distance.max()), int(distance.argmax())
    return frame


def diagnostic_frames(mesh: pdx_deform.SkinnedMesh, anim_path: Path) -> List[int]:
    """The frames the checks care most about: the worst stretch, the lowest point and the highest."""

    anim = pdx_deform.load_anim(anim_path)
    if not mesh.skinned or not anim.frames:
        return []
    report = pdx_deform.deformation_report(mesh, anim)
    return sorted({report.worst_frame, report.lowest_frame, report.highest_frame})


def find_blender() -> Path:
    explicit = os.environ.get("BLENDER_EXE", "").strip()
    if explicit:
        return Path(explicit)
    import bootstrap_3d_workflow as bootstrap

    executable, _shortcut, _version = bootstrap.select_supported_blender(
        bootstrap.discover_blender_installs(), bootstrap.supported_blender_minors()
    )
    return executable


def build_sheets(render_dir: Path, sheet_dir: Path, labels: Optional[Dict[str, Dict[int, str]]] = None) -> List[Path]:
    """The sheets of each clip: a row per frame, a column per view, each tile labelled, at most `SHEET_ROWS` rows a page. `labels`
    ({clip: {sample frame: why}}) adds why a frame is shown to the first caption of its row (a frame of the fixed spread has none)."""

    from PIL import Image, ImageDraw

    index = json.loads((render_dir / "index.json").read_text(encoding="utf-8"))
    sheet_dir.mkdir(parents=True, exist_ok=True)
    sheets = []
    for clip in index["clips"]:
        why = (labels or {}).get(clip["name"], {})
        views = list(clip["rows"][0]["tiles"])
        with Image.open(render_dir / clip["rows"][0]["tiles"][views[0]]) as first:
            width, height = first.size
        for page, start in enumerate(range(0, len(clip["rows"]), SHEET_ROWS)):
            rows = clip["rows"][start:start + SHEET_ROWS]
            sheet = Image.new("RGB", (width * len(views), (height + LABEL_HEIGHT) * len(rows)), (30, 30, 30))
            draw = ImageDraw.Draw(sheet)
            for r, row in enumerate(rows):
                note = why.get(int(row["frame"]) - 1)  # `.anim` sample k is Blender frame k + 1
                for c, view in enumerate(views):
                    with Image.open(render_dir / row["tiles"][view]) as tile:
                        sheet.paste(tile.convert("RGB"), (c * width, r * (height + LABEL_HEIGHT) + LABEL_HEIGHT))
                    caption = f"{clip['name']} f{row['frame']} {view}" + (f" ({note})" if note and c == 0 else "")
                    draw.text((c * width + 4, r * (height + LABEL_HEIGHT) + 3), caption, fill=(230, 230, 230))
            path = sheet_dir / (f"{clip['name']}.png" if page == 0 else f"{clip['name']}_p{page + 1}.png")
            sheet.save(path)
            sheets.append(path)
        if clip.get("diagnostic_rows"):
            sheets.append(build_diagnostic_sheet(render_dir, sheet_dir, clip))
    return sheets


def build_diagnostic_sheet(render_dir: Path, sheet_dir: Path, clip: dict) -> Path:
    """The clip's diagnostic tiles with a legend line on top."""

    from PIL import Image, ImageDraw

    rows = clip["diagnostic_rows"]
    views = list(rows[0]["tiles"])
    with Image.open(render_dir / rows[0]["tiles"][views[0]]) as first:
        width, height = first.size
    top = LABEL_HEIGHT
    sheet = Image.new("RGB", (max(width * len(views), 8 * len(LEGEND)), top + (height + LABEL_HEIGHT) * len(rows)), (30, 30, 30))
    draw = ImageDraw.Draw(sheet)
    draw.text((4, 3), LEGEND, fill=(230, 230, 230))
    for r, row in enumerate(rows):
        y = top + r * (height + LABEL_HEIGHT)
        for c, view in enumerate(views):
            with Image.open(render_dir / row["tiles"][view]) as tile:
                sheet.paste(tile.convert("RGB"), (c * width, y + LABEL_HEIGHT))
            draw.text((c * width + 4, y + 3), f"{clip['name']} f{row['frame']} {view} diagnostics (worst edge change {row['worst_share']:.1%} of height)", fill=(230, 230, 230))
    path = sheet_dir / f"{clip['name']}_diagnostics.png"
    sheet.save(path)
    return path


CHECKLIST_ITEMS = 7  # the quality bar's items in config/visual_review_prompt.md
SCOPE_FILE = "review_scope.json"


def select_clips(anims: List[Path], stem: str, wanted: Optional[List[str]]) -> List[Path]:
    """The `.anim` files named by role (`attack`) or by file stem (`<unit>_attack`); all when `wanted` is empty."""

    if not wanted:
        return anims
    names = {name.lower() for name in wanted}
    chosen = [anim for anim in anims if anim.stem.lower() in names or anim.stem[len(stem) + 1 :].lower() in names]
    found = {anim.stem.lower() for anim in chosen} | {anim.stem[len(stem) + 1 :].lower() for anim in chosen}
    missing = sorted(names - found)
    if missing:
        raise SystemExit(f"no clip of {stem} is named {', '.join(missing)}; its clips are {', '.join(anim.stem for anim in anims)}")
    return chosen


def scope_text(notes: List[str], checklist: bool, clips: Optional[List[str]]) -> str:
    """The fixed part of the request that 3D-7 adds: notes, the checklist and the round's scope."""

    parts = []
    if notes:
        lines = "\n".join(f"- {note.strip()}" for note in notes if note.strip())
        parts.append(
            "## Fixed notes for this unit (the same every round)\n\n"
            f"{lines}\n\n"
            "These notes describe the unit's intended design. Judge everything they do not name as usual, including any hole in the body."
        )
    if checklist:
        items = "\n".join(f"{number}: ok | defects" for number in range(1, CHECKLIST_ITEMS + 1))
        parts.append(
            "## Checklist\n\n"
            f"Go through the quality bar item by item, 1 to {CHECKLIST_ITEMS}, for every sheet you open. After the DEFECTS list, "
            "end your reply with this block, one line per item: `ok` when you found nothing of that kind, `defects` when you listed some.\n\n"
            f"```\nCHECKLIST:\n{items}\n```"
        )
    if clips:
        parts.append(
            "## This round\n\n"
            f"This is an intermediate round. The sheets below are the rest pose and only these clips: {', '.join(clips)}. "
            "Judge only them. The other clips are judged again in a later full round."
        )
    else:
        parts.append("## This round\n\nThis is a full review. Open every sheet below.")
    return "\n\n".join(parts)


def write_request(
    out: Path,
    unit: str,
    sheets: List[Path],
    tile_dir: Path,
    notes: Optional[List[str]] = None,
    checklist: bool = True,
    clips: Optional[List[str]] = None,
) -> Path:
    prompt = PROMPT.read_text(encoding="utf-8")
    listing = "\n".join(f"- `{sheet.resolve()}`" for sheet in sheets if not sheet.stem.endswith("_diagnostics"))
    diagnostics = "\n".join(f"- `{sheet.resolve()}`" for sheet in sheets if sheet.stem.endswith("_diagnostics"))
    if diagnostics:
        listing += f"\n\nDiagnostic sheets (flat colours; {LEGEND}):\n\n{diagnostics}"
    request = (
        f"{prompt.rstrip()}\n\n{scope_text(notes or [], checklist, clips)}\n\n## This review\n\nUnit: `{unit}`\n\nSheets (open every one):\n\n{listing}\n\n"
        f"Single tiles, if a sheet is too small to judge a region: `{tile_dir.resolve()}` (`<clip>_<frame>_<view>.png`). "
        "Open nothing else.\n"
    )
    path = out / "REVIEW_REQUEST.md"
    path.write_text(request, encoding="utf-8", newline="\n")
    scope = {"round": "intermediate" if clips else "full", "clips": list(clips or []), "checklist": bool(checklist), "notes": list(notes or [])}
    (out / SCOPE_FILE).write_text(json.dumps(scope, indent=1) + "\n", encoding="utf-8", newline="\n")
    return path


def parse_verdict(reply: str, checklist: bool = False) -> dict:
    """Read one unit's block of a reviewer reply. Pass needs `VERDICT: pass` and `DEFECTS: none`.

    With `checklist`, the reply must also answer every quality-bar item in a `CHECKLIST:` block.
    """

    verdict = re.search(r"^\s*VERDICT:\s*(pass|fail)\b", reply, re.I | re.M)
    defects = re.findall(r"^\s*-\s*\[[^\]]*\].*$", reply, re.M)
    none = re.search(r"^\s*DEFECTS:\s*none\b", reply, re.I | re.M)
    passed = bool(verdict and verdict.group(1).lower() == "pass" and none and not defects)
    result = {"verdict": "pass" if passed else "fail", "stated_verdict": verdict.group(1).lower() if verdict else None, "defects": len(defects)}
    if checklist:
        block = reply[reply.upper().rfind("CHECKLIST:"):] if "CHECKLIST:" in reply.upper() else ""
        answers = {int(number): answer.lower() for number, answer in re.findall(r"^\s*([1-9])\s*[:.]\s*(ok|defects?)\b", block, re.I | re.M)}
        missing = [number for number in range(1, CHECKLIST_ITEMS + 1) if number not in answers]
        result["checklist"] = {str(number): answers[number] for number in sorted(answers)}
        if missing:
            result["checklist_missing"] = missing
        if missing or any(answer != "ok" for answer in answers.values()):
            result["verdict"] = "fail"
    return result


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_scope(out: Path) -> dict:
    try:
        return json.loads((out / SCOPE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"round": "full", "clips": [], "checklist": False, "notes": []}


def record(out: Path, reply_path: Path) -> dict:
    reply = reply_path.read_text(encoding="utf-8")
    scope = read_scope(out)
    result = parse_verdict(reply, bool(scope.get("checklist")))
    result.update({"round": scope.get("round", "full"), "clips": scope.get("clips", [])})
    sheets = sorted((out / "sheets").glob("*.png"))
    if not sheets:
        raise SystemExit(f"no sheets in {out / 'sheets'}; render the unit first")
    (out / "review_reply.md").write_text(reply, encoding="utf-8", newline="\n")
    result.update(
        {
            "recorded_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "reply_sha256": sha256(out / "review_reply.md"),
            "sheets": {sheet.name: sha256(sheet) for sheet in sheets},
        }
    )
    (out / "verdict.json").write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8", newline="\n")
    return result


def render(
    folder: Path,
    stem: Optional[str],
    out: Path,
    mod_root: Optional[Path],
    step: int,
    size: int,
    diagnostics: bool = True,
    notes: Optional[List[str]] = None,
    checklist: bool = True,
    only: Optional[List[str]] = None,
    ground_z: Optional[float] = None,
    ground_alpha: float = 1.0,
    attach: Optional[Dict[str, object]] = None,
    texture_anim_speed: Optional[float] = None,
    findings: Optional[List[Path]] = None,
    count: Optional[int] = None,
    sun_shadow: bool = True,
) -> List[Path]:
    meshes = sorted(folder.glob("*.mesh"))
    stems = [mesh.stem for mesh in meshes]
    mesh_path = next((mesh for mesh in meshes if mesh.stem == stem), meshes[0] if meshes else None)
    if mesh_path is None:
        raise SystemExit(f"no .mesh in {folder}")
    mesh = pdx_deform.load_mesh(mesh_path)
    clips, labels = [], {}
    for anim in select_clips(owned_anims(folder, mesh_path.stem, stems), mesh_path.stem, only):
        try:
            flagged = flagged_frames(list(findings or []), anim.stem)
            frames, labels[anim.stem] = review_frames(mesh, anim, step, flagged, count)
            entry = {"name": anim.stem, "path": str(anim.resolve()), "frames": frames}
            if diagnostics:
                entry["diagnostic_frames"] = sorted(set(diagnostic_frames(mesh, anim)) | {f for f in flagged if 0 <= f <= max(frames)})
            clips.append(entry)
        except (pdx_binary.PdxFormatError, ValueError, IndexError) as error:
            print(f"skipped {anim.name}: {error}")
    tile_dir = out / "tiles"
    request = {
        "out": str(tile_dir.resolve()),
        "mesh": str(mesh_path.resolve()),
        "diffuse": diffuse_maps(mesh_path.resolve(), gfx_texts(mod_root)),
        "specular": specular_maps(mesh_path.resolve()),
        "clips": clips,
        "views": VIEWS,
        "diagnostic_views": DIAGNOSTIC_VIEWS if diagnostics else [],
        "size": size,
        "ground_z": ground_z,
        "ground_alpha": ground_alpha,
        "texture_anim_speed": texture_anim_speed,
    }
    if not sun_shadow:
        request["sun_shadow"] = False
    if attach:
        request["attach"] = attach
    out.mkdir(parents=True, exist_ok=True)
    request_path = out / "render_request.json"
    request_path.write_text(json.dumps(request, indent=1), encoding="utf-8", newline="\n")
    completed = heavy_job.run(
        [str(find_blender()), "-b", "--python", str(BLENDER_SCRIPT), "--", str(request_path.resolve())],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    (out / "blender.log").write_text(completed.stdout[-20000:] + completed.stderr[-20000:], encoding="utf-8")
    if "REVIEW_RENDERED" not in completed.stdout:
        raise SystemExit(f"Blender did not finish the renders; see {out / 'blender.log'}")
    sheets = build_sheets(tile_dir, out / "sheets", labels)
    write_request(out, mesh_path.stem, sheets, tile_dir, notes, checklist, only)
    return sheets


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder", type=Path, help="the folder that holds the unit's .mesh and .anim files")
    parser.add_argument("--stem", help="review only <stem>.mesh and its animations (a mount and its rider share a folder)")
    parser.add_argument("--mod-root", type=Path, help="read the .gfx meshsettings for each shape's diffuse map")
    parser.add_argument("--out", type=Path, required=True, help="where the tiles, sheets, request and verdict go (outside gfx/)")
    parser.add_argument("--step", type=int, default=REVIEW_STEP, help="the fixed frames: one every STEP frames of each clip and the last (default half a second)")
    parser.add_argument("--frames", type=int, help="instead of --step, this many evenly spaced fixed frames per clip")
    parser.add_argument("--findings", type=Path, action="append", default=[],
                        help="a check report whose findings name a clip and a frame (tripo/tripo_checks.py --json): those frames are shown too (repeatable)")
    parser.add_argument("--size", type=int, default=384, help="tile size in pixels")
    parser.add_argument("--record", type=Path, help="record a reviewer's reply instead of rendering")
    parser.add_argument("--no-diagnostics", action="store_true", help="skip the flat-colour diagnostics sheets")
    parser.add_argument("--note", action="append", default=[], help="a fixed note for the reviewer, the same every round, such as a torn hem that is the intended look (repeatable)")
    parser.add_argument("--note-file", type=Path, help="a file of fixed notes, one per line (keep it in the job folder so every round uses it)")
    parser.add_argument("--checklist", action=argparse.BooleanOptionalAction, default=True, help="ask for the quality bar item by item and fail a reply without it (default on)")
    parser.add_argument("--clips", nargs="+", metavar="CLIP", help="an intermediate round: render and judge only these clips (roles or file stems) and the rest pose")
    parser.add_argument("--rider", type=Path, help="a mount's rider: the folder of the rider entity's .mesh and .anim files, drawn on the mount's Saddle_Node")
    parser.add_argument("--rider-stem", help="the rider's file stem, when its folder holds several")
    parser.add_argument("--rider-scale", type=float, default=1.0, help="the rider entity's scale (it multiplies the mount's, so it is the rider's size in the mount's mesh units)")
    parser.add_argument("--rider-roles", nargs="*", default=[], metavar="ROLE=RIDER_ROLE", help="the rider clip each mount role plays, for example move=idle")
    heavy_job.add_argument(parser)
    args = parser.parse_args(argv)
    heavy_job.apply(args)
    out = args.out
    unit = args.stem or next((mesh.stem for mesh in sorted(args.folder.glob("*.mesh"))), args.folder.name)
    if args.record:
        result = record(out, args.record)
        passed = result["verdict"] == "pass"
        if passed and result["round"] == "intermediate":
            steps = [
                f"The changed clips pass. Before acceptance, run a full round with a new reviewer: {stage_verdict.PY} {stage_verdict.PIPELINE}/review_unit.py "
                f"{stage_verdict.quote(args.folder.as_posix())} --out <a new review folder> (no --clips, the same notes)"
            ]
        elif passed:
            steps = []
        elif result.get("checklist_missing"):
            steps = [f"The reply does not answer checklist item(s) {', '.join(map(str, result['checklist_missing']))}: ask a new reviewer with the same request."]
        else:
            steps = ["Fix every listed defect at its cause, export again, then render the changed clips (--clips) and ask a new reviewer."]
        stage_verdict.write(
            stage_verdict.verdict(
                "review", passed, unit,
                outputs={"verdict": str(out / "verdict.json"), "reply": str(out / "review_reply.md"), "round": result["round"], "clips": result["clips"]},
                findings=[{"rule": "REVIEW-DEFECT", "file": "review_reply.md", "message": f"{result['defects']} defect(s) listed by the reviewer"}] if not passed else [],
                next_steps=steps,
            ),
            None,
        )
        return 0 if passed else 1
    notes = list(args.note)
    if args.note_file:
        notes += [line.strip().lstrip("-").strip() for line in args.note_file.read_text(encoding="utf-8").splitlines() if line.strip()]
    attach = None
    if args.rider:
        mount = next((m for m in sorted(args.folder.glob("*.mesh")) if m.stem == (args.stem or m.stem)), None)
        names = [anim.stem for anim in owned_anims(args.folder, mount.stem, [m.stem for m in sorted(args.folder.glob("*.mesh"))])] if mount else []
        attach = rider_attach(args.rider, args.rider_stem, args.rider_scale, dict(pair.split("=", 1) for pair in args.rider_roles), names)
    sheets = render(args.folder, args.stem, out, args.mod_root, args.step, args.size, not args.no_diagnostics, notes, args.checklist, args.clips,
                    attach=attach, findings=args.findings, count=args.frames)
    request = out / "REVIEW_REQUEST.md"
    stage_verdict.write(
        stage_verdict.verdict(
            "render", True, unit,
            outputs={"sheets": str(out / "sheets"), "tiles": str(out / "tiles")},
            sheets=[str(sheet) for sheet in sheets],
            checklist=str(request),
            next_steps=[
                f"Give {request} and the sheets, and nothing else, to a reviewer with a fresh context.",
                f"{stage_verdict.PY} {stage_verdict.PIPELINE}/review_unit.py {stage_verdict.quote(args.folder.as_posix())} --out {stage_verdict.quote(out.as_posix())} --record <reply.md>",
            ],
        ),
        out / "verdict_render.json",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
