"""Short videos of a unit's animations, for the user to look at: the approval step (docs/3d-units.md, step 11) and any request to see a model move.

    py -3.13 -B .tools/3d_pipeline/tripo/clip_videos.py <unit folder> --out <approval folder> --jobs-config <3d_jobs.json> --unit <slug> --sheet
    py -3.13 -B .tools/3d_pipeline/tripo/clip_videos.py <unit folder> --out <folder> --entity-scale 0.8 [--roles attack death move] [--designer] [--grid]

Six still frames hide how a clip moves (a pop, a jump, a foot that slides, a loop that jerks). The user judges a unit by its still image and
by these clips, so the tool makes both, once, on demand. It is not part of `unit_run.py` and the fresh reviewer does not get it: render it
after the automatic checks and the fresh reviewer's fixes, for the user's final pass.

The unit folder holds the runtime `.mesh`, `.anim` and `.dds` files. By default the clips are `attack`, `death` and `move` (`--roles` names
others, `all` for every clip the unit has; a role the unit lacks is skipped with a note). One video per clip, `<unit>_<role>_closeup.mp4`: a front
three-quarter view raised to 20 degrees, 720 px tall, framed on the unit's rest pose (`--closeup-px`, `--closeup-share`). The review renderer
draws every `--step`th frame (the same PBR look as the sheets, on a plain sky, with a ground that fills the frame and takes a soft shadow
from the unit, so a crouch with its feet down does not read as floating) and the video is H.264 at the clip's rate divided by the step, 15
frames a second for the game's 30. Each video runs at least 8 seconds (`--min-seconds`): a looping clip (idle, move, retreat) repeats whole,
a one-shot clip (attack, defend, death) plays at least 3 times (`--plays`) with half a second held on its last frame after each play
(`--hold`). A video is a few megabytes at most.

`--sheet` adds `sheets/preview_size.png`, the still image of the approval: every clip in six frames at the designer preview's size, beside
vanilla's unit of the class (`weapon_sheets.py --sheet preview`, a second Blender start). It judges size, so the videos do not repeat it.
`--designer` adds `<unit>_<role>_designer.mp4` per clip (the designer preview's camera and size, each 249 px tile enlarged 3x with
nearest-neighbour), and `--grid` adds `<unit>_all_clips.mp4` (every clip's designer view in a labelled grid beside the vanilla reference at
the same camera: the job's `vanilla_scale_reference`, else vanilla's infantry soldier). Both are off by default: the approval set is one
video per clip. `videos.json` lists each file with its frame count, rate, pixel size and megabytes, and `strips/<name>_strip.png` is a
filmstrip read back from each encoded video, for a reader that cannot play one. The tiles are deleted when the videos are encoded
(`--keep-tiles` keeps them).

ffmpeg is found by `lib/video_encode.py` (`FFMPEG_EXE`, the PATH, a package manager's folder).
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFont

PIPELINE_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE_ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import weapon_sheets
from lib import designer_preview, heavy_job, pdx_deform, pdx_motion, video_encode, weapon_body

DESIGNER_ZOOM = 3  # each game pixel of the designer preview becomes a 3 by 3 block
CLOSEUP_PX = 720
CLOSEUP_ANGLE = [35, 20]  # (azimuth, elevation): front three-quarter, raised from the sheets' 8 degrees so a crouch with its feet down is not read as floating
CLOSEUP_SHARE = 1.12  # the close-up frame is this many times the larger side of what the unit fills on the screen during the clip (`fit_clip`)
FRAME_STEP = None  # each clip's own step (`weapon_sheets.frame_step`): every second frame of a 30 a second clip (15 a second), every frame of a 24 a second one
DEFAULT_ROLES = ("attack", "death", "move")
GRID_ZOOM = 2
GRID_COLUMNS = 4
BAND = 34  # the caption band's height
GROUND = (30, 30, 30)
ROLE_ORDER = ("idle", "move", "attack", "defend", "retreat", "death")
DEFAULT_REFERENCE = {"mesh": "gfx/models/units/western_european_infantry.mesh", "entity_scale": 0.8}  # vanilla's infantry soldier
GAME_FPS = 30.0
MIN_SECONDS = 8.0  # each video runs at least this long: a short clip played once is too brief to judge
PLAYS = 3  # a one-shot clip plays at least this many times
HOLD_SECONDS = 0.5  # on its last frame after each play of a one-shot clip
LOOP_ROLES = ("idle", "move", "retreat")  # these repeat whole; every other clip is a one-shot
SCENE = {**weapon_sheets.OWNER_LOOK, "follow_views": ["closeup"], "fit_clip": True}  # a close-up that follows a unit travelling out of its frame, and the look made for the user: a sky backdrop, a ground that fills the frame, a lit ground and a soft sun


def font(size: int):
    """A readable font: Pillow's scalable default, else a system face, else the tiny bitmap one."""

    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        for name in ("arial.ttf", "DejaVuSans.ttf", "Helvetica.ttc"):
            try:
                return ImageFont.truetype(name, size)
            except OSError:
                continue
    return ImageFont.load_default()


def role_of(clip: str, stem: str) -> str:
    return clip[len(stem) + 1:] if clip.startswith(stem + "_") else clip


def ordered(roles: List[str]) -> List[str]:
    """The game's roles first in their usual order, then any other clip alphabetically."""

    known = [role for role in ROLE_ORDER if role in roles]
    return known + sorted(role for role in roles if role not in ROLE_ORDER)


def video_settings(jobs_config: Optional[Path], unit: Optional[str], entity_scale: Optional[float], reference: Optional[str],
                   reference_scale: Optional[float]) -> Dict:
    """`weapon_sheets.preview_settings`, except that a unit whose job names no reference gets vanilla's infantry soldier, not the light tank."""

    job_reference = None
    if jobs_config and unit:
        job_reference = (json.loads(Path(jobs_config).read_text(encoding="utf-8"))["jobs"][unit]).get("vanilla_scale_reference")
    if not reference and not job_reference:
        reference, reference_scale = DEFAULT_REFERENCE["mesh"], reference_scale if reference_scale is not None else DEFAULT_REFERENCE["entity_scale"]
    return weapon_sheets.preview_settings(jobs_config, unit, entity_scale, reference, reference_scale)


def clip_rate(folder: Path, clip: str) -> float:
    """The clip's frame rate from its `.anim` (the game's 30 when the file names none)."""

    try:
        return float(pdx_deform.load_anim(folder / f"{clip}.anim").fps) or GAME_FPS
    except (OSError, ValueError, KeyError, AttributeError):
        return GAME_FPS


def caption(draw: ImageDraw.ImageDraw, box: Tuple[int, int, int, int], text: str, size: int = 18, fill=(255, 255, 255)) -> None:
    """`text` in the left of `box`, vertically centred (the caption band)."""

    left, top, _right, bottom = box
    face = font(size)
    height = draw.textbbox((0, 0), text, font=face)[3]
    draw.text((left + 8, top + max((bottom - top - height) // 2 - 2, 0)), text, fill=fill, font=face)


def designer_frame(tile: Image.Image, text: str, zoom: int = DESIGNER_ZOOM) -> Image.Image:
    """The designer tile enlarged by `zoom` with nearest-neighbour, under a caption band; the canvas sides are even (yuv420p)."""

    big = tile.convert("RGB").resize((tile.width * zoom, tile.height * zoom), Image.Resampling.NEAREST)
    canvas = Image.new("RGB", (video_encode.even(big.width), video_encode.even(big.height + BAND)), GROUND)
    canvas.paste(big, (0, BAND))
    caption(ImageDraw.Draw(canvas), (0, 0, canvas.width, BAND), text)
    return canvas


def closeup_frame(tile: Image.Image, text: str) -> Image.Image:
    """The close-up tile, exactly as rendered, with the caption on a dark band over its top edge."""

    frame = tile.convert("RGB")
    draw = ImageDraw.Draw(frame)
    draw.rectangle((0, 0, frame.width, BAND), fill=GROUND)
    caption(draw, (0, 0, frame.width, BAND), text, size=20)
    return frame


def grid_frame(cells: List[Tuple[Image.Image, str]], columns: int = GRID_COLUMNS, zoom: int = GRID_ZOOM) -> Image.Image:
    """The cells' tiles (each with its label) in a grid, `columns` wide, tiles enlarged by `zoom` with nearest-neighbour."""

    side = cells[0][0].width * zoom
    rows = -(-len(cells) // columns)
    canvas = Image.new("RGB", (video_encode.even(side * min(columns, len(cells))), video_encode.even((side + BAND) * rows)), GROUND)
    draw = ImageDraw.Draw(canvas)
    for number, (tile, label) in enumerate(cells):
        left, top = (number % columns) * side, (number // columns) * (side + BAND)
        canvas.paste(tile.convert("RGB").resize((side, side), Image.Resampling.NEAREST), (left, top + BAND))
        caption(draw, (left, top, left + side, top + BAND), label, size=17)
    return canvas


def time_label(role: str, row: dict, rate: float, seconds: float, extra: str = "") -> str:
    """`role   t s / T s`: the tile's time in the clip (Blender frame k + 1 is `.anim` sample k)."""

    return f"{role}   {(int(row['frame']) - 1) / rate:.2f} s / {seconds:.2f} s" + (f"   {extra}" if extra else "")


def render(folder: Path, work: Path, settings: Dict, roles: List[str], designer: bool, step: Optional[int], closeup_px: int, reference: bool,
           closeup_share: float = CLOSEUP_SHARE) -> Tuple[dict, Optional[dict]]:
    """(the unit's index, the reference's index or None): every `step`th frame of each clip in one Blender start, then the reference's rest pose."""

    views = {"designer": list(designer_preview.VIEW), "closeup": CLOSEUP_ANGLE}
    names = (["designer"] if designer else []) + ["closeup"]
    index = weapon_sheets.render_tiles(
        folder, work, roles, None, names, views, closeup_px, 1.0, tiles_name="video_tiles", step=step,
        view_sizes={"designer": designer_preview.PREVIEW_PX, "closeup": closeup_px}, view_formats={"designer": "png", "closeup": "jpg"},
        view_ortho={"designer": designer_preview.ortho_for(settings["entity_scale"])}, view_share={"closeup": closeup_share}, extra=SCENE)
    if not reference:
        return index, None
    ref_index = weapon_sheets.render_tiles(
        settings["reference"].parent, work, [], 1, ["designer"], {"designer": list(designer_preview.VIEW)}, designer_preview.PREVIEW_PX, 1.0,
        ortho=designer_preview.ortho_for(settings["reference_scale"]), tiles_name="video_reference_tiles",
        reference=weapon_sheets.reference_maps(settings["reference"]), extra=SCENE)
    return index, ref_index


def play_sequence(count: int, fps: float, loop: bool, min_seconds: float = MIN_SECONDS, plays: int = PLAYS, hold: float = HOLD_SECONDS) -> List[int]:
    """The order in which a clip of `count` frames is shown at `fps`, so that a video runs at least `min_seconds`.

    A looping clip (idle, move, retreat) repeats whole, without a hold, so the loop's own seam shows. A one-shot clip (attack, defend,
    death) plays `plays` times at least, with `hold` seconds on its last frame after each play, and more plays when that is still short."""

    if count <= 0:
        return []
    if loop:
        cycles = max(1, -(-int(min_seconds * fps) // count))
        return list(range(count)) * cycles
    held = max(int(round(hold * fps)), 0)
    one_play = list(range(count)) + [count - 1] * held
    cycles = max(plays, -(-int(min_seconds * fps) // len(one_play)))
    return one_play * cycles


def encode_clip(rows: List[dict], tiles: Path, view: str, out: Path, make_frame, fps: float, sequence: Optional[List[int]] = None) -> dict:
    """Encode one clip's tiles of `view` as `out`, in the order of `sequence` (row indices; default each once); `make_frame(tile image,
    row)` draws each frame."""

    sequence = list(range(len(rows))) if sequence is None else sequence
    first = make_frame(Image.open(tiles / rows[0]["tiles"][view]), rows[0])
    with video_encode.Encoder(out, first.size, fps) as encoder:
        for number in sequence:
            with Image.open(tiles / rows[number]["tiles"][view]) as tile:
                encoder.write(make_frame(tile, rows[number]))
    return {"file": out.name, "frames": len(sequence), "clip_frames": len(rows), "seconds": round(len(sequence) / fps, 2), "fps": fps,
            "pixels": list(first.size), "mb": round(video_encode.size_mb(out), 2)}


def encode_grid(clips: List[Tuple[str, List[dict], float, float]], tiles: Path, reference: Tuple[str, Path], out: Path, fps: float) -> dict:
    """The all-clips video: the reference's cell then each clip's, looping in its cell for as long as the longest clip runs."""

    total = max(len(rows) for _name, rows, _fps, _seconds in clips)
    still = Image.open(reference[1]).convert("RGB")
    loaded = {name: [None] * len(rows) for name, rows, _, _ in clips}

    def tile_of(name: str, rows: List[dict], at: int) -> Image.Image:
        if loaded[name][at] is None:
            with Image.open(tiles / rows[at]["tiles"]["designer"]) as tile:
                loaded[name][at] = tile.convert("RGB")
        return loaded[name][at]

    def make(at: int) -> Image.Image:
        cells = [(still, reference[0])]
        for name, rows, rate, seconds in clips:
            number = at % len(rows)
            cells.append((tile_of(name, rows, number), time_label(name, rows[number], rate, seconds, "(loops)" if len(rows) < total else "")))
        return grid_frame(cells)

    first = make(0)
    with video_encode.Encoder(out, first.size, fps) as encoder:
        encoder.write(first)
        for at in range(1, total):
            encoder.write(make(at))
    return {"file": out.name, "frames": total, "fps": fps, "pixels": list(first.size), "mb": round(video_encode.size_mb(out), 2),
            "clips": [name for name, _rows, _fps, _seconds in clips]}


HAND_PX = 360  # a hand close-up tile's side in pixels
HAND_SHARE = 0.22  # its frame's width as a share of the unit's height (the renderer's `focus_share`)
HAND_ELEVATION = 20
HAND_AZIMUTH = 35  # the front three-quarter's azimuth; the palm view is its mirror across the body
HAND_ROLES = ("idle", "attack")
HAND_FRAMES = 3


def hand_bones(bones: List[str]) -> List[str]:
    """The unit's hand bones: a standard humanoid's `LeftHand` and `RightHand`, else every bone whose name has "hand" in it."""

    standard = [name for name in ("LeftHand", "RightHand") if name in bones]
    return standard or [name for name in bones if "hand" in name.lower()]


def hand_side(bone: str) -> int:
    """+1 for a hand on the unit's left (the +X side, the unit faces -Y), -1 for the right, +1 when the name does not say."""

    return -1 if "right" in bone.lower() or bone.lower().startswith("r_") else 1


def hand_views(bones: List[str]) -> Tuple[List[str], Dict[str, List[float]], Dict[str, str]]:
    """(view names, view -> [azimuth, elevation], view -> focus bone): two views per hand. `<bone>_front` is the front three-quarter from the
    hand's own side, `<bone>_palm` its mirror across the body, which sees the hand from the other side."""

    names: List[str] = []
    angles: Dict[str, List[float]] = {}
    focus: Dict[str, str] = {}
    for bone in bones:
        side = hand_side(bone)
        for kind, sign in (("front", side), ("palm", -side)):
            name = f"{bone}_{kind}"
            names.append(name)
            angles[name] = [sign * HAND_AZIMUTH, HAND_ELEVATION]
            focus[name] = bone
    return names, angles, focus


def hand_request(bones: List[str], px: int = HAND_PX, share: float = HAND_SHARE) -> dict:
    """The arguments `weapon_sheets.render_tiles` takes for the hand close-ups: the views and the extra request keys that centre each on its bone."""

    names, angles, focus = hand_views(bones)
    return {"views": names, "angles": angles, "size": px,
            "extra": {**weapon_sheets.OWNER_LOOK, "view_focus": focus, "focus_share": share}}


def hands_sheet(folder: Path, out: Path, roles: List[str], px: int = HAND_PX, share: float = HAND_SHARE) -> Optional[Path]:
    """`sheets/hands_closeup.png`: one row per hand and clip (the rest pose first), the columns the frames, each in both views. A reviewer and the
    user judge hands, fingers and the direction of the grip on it. One Blender start."""

    meshes = sorted(folder.glob("*.mesh"))
    if not meshes:
        raise SystemExit(f"no .mesh in {folder}")
    hands = hand_bones(list(pdx_deform.load_mesh(meshes[0]).bones))
    if not hands:
        print(f"skipped the hand close-ups: {meshes[0].stem} has no hand bone")
        return None
    request = hand_request(hands, px, share)
    index = weapon_sheets.render_tiles(folder, out, roles, HAND_FRAMES, request["views"], request["angles"], px, 1.0,
                                       tiles_name="hand_tiles", extra=request["extra"])
    tiles = out / "hand_tiles"
    names = [clip["name"] for clip in index["clips"]]
    parts = []
    for bone in hands:
        views = [view for view in request["views"] if view.startswith(bone + "_")]
        label = {"front": "front 3/4", "palm": "mirrored"}
        parts.append(weapon_sheets.sheet(
            index, tiles, views, names,
            lambda name, frame, view, bone=bone, label=label: f"{bone}{weapon_sheets.CAPTION_BREAK}frame {frame}, {label[view.rsplit('_', 1)[1]]}"))
    image = Image.new("RGB", (max(part.width for part in parts), sum(part.height for part in parts)), GROUND)
    top = 0
    for part in parts:
        image.paste(part, (0, top))
        top += part.height
    target = out / "sheets" / "hands_closeup.png"
    target.parent.mkdir(parents=True, exist_ok=True)
    image.save(target)
    shutil.rmtree(tiles, ignore_errors=True)
    return target


WEAPON_PX = 360  # a weapon close-up tile's side in pixels
WEAPON_FRAMES = 5
WEAPON_MARGIN = 2.4  # the frame's width is this many times the weapon's reach from the hand, so the whole weapon stays in it at any turn
WEAPON_MIN_SHARE = 0.3
WEAPON_VIEWS = (("front", 35, 20), ("side", 90, 10), ("high", 0, 60))  # (name, azimuth toward the weapon's side, elevation)


def weapon_hands(mesh: pdx_deform.SkinnedMesh) -> Dict[str, float]:
    """Hand bone -> the reach of the weapon it carries (its farthest point from the hand joint at rest), as a share of the unit's height."""

    joints = pdx_motion.rest_joints(mesh)
    height = max(mesh.height, 1e-6)
    return {hand: float(np.linalg.norm(mesh.positions[vertices] - joints[mesh.bones.index(hand)], axis=1).max()) / height
            for hand, vertices in weapon_body.weapon_vertices(mesh).items() if len(vertices)}


def weapon_request(hand: str, reach: float, px: int = WEAPON_PX) -> dict:
    """The render arguments for one weapon's close-ups: three views centred on the hand that holds it, framed on the weapon's reach."""

    side = hand_side(hand)
    names = [f"{hand}_{name}" for name, _azimuth, _elevation in WEAPON_VIEWS]
    angles = {f"{hand}_{name}": [side * azimuth, elevation] for name, azimuth, elevation in WEAPON_VIEWS}
    share = max(WEAPON_MIN_SHARE, WEAPON_MARGIN * reach)
    return {"views": names, "angles": angles, "size": px,
            "extra": {**weapon_sheets.OWNER_LOOK, "view_focus": {name: hand for name in names}, "focus_share": share}}


def weapon_sheet(folder: Path, out: Path, roles: List[str], px: int = WEAPON_PX) -> Optional[Path]:
    """`sheets/weapon_closeup.png`: for each weapon a hand carries, one row per clip (the rest pose first), five frames across the clip, each from
    the front three-quarter on the weapon's side, from the side and from above. A reviewer and the user judge which end is gripped, the hand on
    the grip, the second hand on a two-handed weapon, the strike made with the business end, and the weapon clear of the body, the other arm
    and the ground. One Blender start per weapon."""

    meshes = sorted(folder.glob("*.mesh"))
    if not meshes:
        raise SystemExit(f"no .mesh in {folder}")
    weapons = weapon_hands(pdx_deform.load_mesh(meshes[0]))
    if not weapons:
        print(f"skipped the weapon close-ups: {meshes[0].stem} carries no weapon")
        return None
    parts = []
    for hand, reach in sorted(weapons.items()):
        request = weapon_request(hand, reach, px)
        index = weapon_sheets.render_tiles(folder, out, roles, WEAPON_FRAMES, request["views"], request["angles"], px, 1.0,
                                           tiles_name="weapon_closeup_tiles", extra=request["extra"])
        tiles = out / "weapon_closeup_tiles"
        names = [clip["name"] for clip in index["clips"]]
        parts.append(weapon_sheets.sheet(
            index, tiles, request["views"], names,
            lambda name, frame, view, hand=hand: f"weapon in {hand}{weapon_sheets.CAPTION_BREAK}frame {frame}, {view.rsplit('_', 1)[1]}"))
        shutil.rmtree(tiles, ignore_errors=True)
    image = Image.new("RGB", (max(part.width for part in parts), sum(part.height for part in parts)), GROUND)
    top = 0
    for part in parts:
        image.paste(part, (0, top))
        top += part.height
    target = out / "sheets" / "weapon_closeup.png"
    target.parent.mkdir(parents=True, exist_ok=True)
    image.save(target)
    return target


def make_videos(folder: Path, out: Path, settings: Dict, roles: List[str], designer: bool = False, grid: bool = False, step: Optional[int] = FRAME_STEP,
                closeup_px: int = CLOSEUP_PX, keep_tiles: bool = False, strips: bool = True, closeup_share: float = CLOSEUP_SHARE,
                min_seconds: float = MIN_SECONDS, plays: int = PLAYS, hold: float = HOLD_SECONDS) -> dict:
    meshes = sorted(folder.glob("*.mesh"))
    if not meshes:
        raise SystemExit(f"no .mesh in {folder}")
    stem = meshes[0].stem
    have = {role_of(anim.stem, stem) for anim in review_anims(folder, stem)}
    roles = ordered(sorted(have)) if [role.lower() for role in roles] == ["all"] else roles  # `--roles all`: every clip the unit has
    missing = [role for role in roles if role not in have]
    roles = [role for role in roles if role in have]
    if not roles:
        raise SystemExit(f"{stem} has none of the clips {', '.join(missing) or 'asked for'}; its clips are {', '.join(sorted(have))}")
    for role in missing:
        print(f"skipped: {stem} has no {role} clip")
    out.mkdir(parents=True, exist_ok=True)
    work = out / "_tiles"
    try:
        index, ref_index = render(folder, work, settings, roles, designer or grid, step, closeup_px, grid, closeup_share)
        tiles, ref_tiles = work / "video_tiles", work / "video_reference_tiles"
        zoom_note = f"designer view x{DESIGNER_ZOOM}, entity scale {settings['entity_scale']:g}"
        clips = {role_of(clip["name"], stem): (clip["name"], clip["rows"]) for clip in index["clips"] if clip["name"] != "rest"}
        files: List[dict] = []
        grid_clips = []
        for role in ordered(list(clips)):
            name, rows = clips[role]
            source_fps = clip_rate(folder, name)
            every = weapon_sheets.frame_step(source_fps) if step is None else max(step, 1)
            fps = source_fps / every
            seconds = pdx_deform.load_anim(folder / f"{name}.anim").frames / source_fps
            sequence = play_sequence(len(rows), fps, role in LOOP_ROLES, min_seconds, plays, hold)
            if designer:
                files.append({"kind": "designer", "clip": role, **encode_clip(
                    rows, tiles, "designer", out / f"{stem}_{role}_designer.mp4",
                    lambda tile, row, role=role, rate=source_fps, seconds=seconds: designer_frame(tile, time_label(role, row, rate, seconds, zoom_note)), fps, sequence)})
            files.append({"kind": "closeup", "clip": role, **encode_clip(
                rows, tiles, "closeup", out / f"{stem}_{role}_closeup.mp4",
                lambda tile, row, role=role, rate=source_fps, seconds=seconds: closeup_frame(tile, time_label(role, row, rate, seconds, "close-up, 3/4 front")), fps, sequence)})
            grid_clips.append((role, rows, source_fps, seconds))
        if grid and ref_index is not None:
            reference = settings["reference"]
            ref_tile = ref_tiles / ref_index["clips"][0]["rows"][0]["tiles"]["designer"]
            label = f"vanilla {reference.stem} (scale {settings['reference_scale']:g})"
            files.append({"kind": "all_clips", "clip": "all", **encode_grid(grid_clips, tiles, (label, ref_tile), out / f"{stem}_all_clips.mp4", grid_clips[0][2] / (weapon_sheets.frame_step(grid_clips[0][2]) if step is None else max(step, 1)))})
        if strips:
            for entry in files:
                strip = video_encode.strip(out / entry["file"], out / "strips" / (Path(entry["file"]).stem + "_strip.png"),
                                           width=480 if entry["kind"] == "all_clips" else 360)
                entry["strip"] = f"strips/{strip.name}"
    finally:
        if not keep_tiles:
            shutil.rmtree(work, ignore_errors=True)
    manifest = {"unit": stem, "entity_scale": settings["entity_scale"], "frame_step": step, "roles": roles,
                "reference": {"mesh": str(settings["reference"]), "entity_scale": settings["reference_scale"]},
                "designer_camera": {"view": list(designer_preview.VIEW), "frame_world": designer_preview.FRAME_WORLD, "zoom": DESIGNER_ZOOM},
                "closeup": {"angle": CLOSEUP_ANGLE, "px": closeup_px, "share": closeup_share}, "videos": files}
    (out / "videos.json").write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8", newline="\n")
    return manifest


def review_anims(folder: Path, stem: str) -> List[Path]:
    """The unit's own `.anim` files (a folder may hold a mount and its rider)."""

    meshes = sorted(folder.glob("*.mesh"))
    return [anim for anim in sorted(folder.glob("*.anim")) if anim.stem.startswith(stem + "_") and
            max((m.stem for m in meshes if anim.stem.startswith(m.stem + "_")), key=len) == stem]


def fire_note(folder: Path, stem: str, roles: List[str]) -> Optional[str]:
    """FIRE-NEEDS-GAME-CAPTURE for videos that show a stand-in flame. The stand-in places and times the fire, but its puffs are not
    the game's flame: its look, length and thickness are judged from a capture of the game."""

    from lib import unit_effects

    plan = unit_effects.read_plan(folder, stem) or {}
    fired = sorted({event["role"] for event in plan.get("events", []) if event.get("standin") == "fire" and ("all" in roles or event["role"] in roles)})
    if not fired:
        return None
    return (f"FIRE-NEEDS-GAME-CAPTURE: the flame in {', '.join(fired)} is a stand-in that shows where and when it fires. These videos do not "
            "approve the fire: capture the unit attacking in the game and have that reviewed (docs/3d-effects.md)")


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder", type=Path, help="the folder that holds the unit's .mesh and .anim files")
    parser.add_argument("--out", type=Path, required=True, help="where the videos go (outside gfx/)")
    parser.add_argument("--roles", nargs="+", default=list(DEFAULT_ROLES), help=f"the clips to film (default {' '.join(DEFAULT_ROLES)}; `all` for every clip the unit has)")
    parser.add_argument("--mod-root", type=Path, help="the mod whose .gfx meshsettings name each shape's diffuse map (a unit with several maps in its folder)")
    parser.add_argument("--jobs-config", type=Path, help="the job file whose entry gives the entity scale and vanilla reference")
    parser.add_argument("--unit", help="the unit's slug in --jobs-config")
    parser.add_argument("--entity-scale", type=float, help="the unit entity's scale, when no job gives it")
    parser.add_argument("--reference", help="the class's vanilla .mesh (a path in the game folder, or absolute); default the job's, else vanilla's infantry")
    parser.add_argument("--reference-scale", type=float, help="that vanilla entity's scale")
    parser.add_argument("--step", type=int, default=FRAME_STEP, help="film every STEP-th frame, at the clip's rate divided by STEP (default: each clip's own, 15 a second or more)")
    parser.add_argument("--closeup-px", type=int, default=CLOSEUP_PX, help="the close-up's height in pixels")
    parser.add_argument("--closeup-share", type=float, default=CLOSEUP_SHARE, help="the close-up frame is this many times the rest pose's largest extent (smaller fills the frame more, a swing may leave it)")
    parser.add_argument("--designer", action="store_true", help="also make the designer-size videos (the still sheet already shows the size, so the approval set has one video per clip)")
    parser.add_argument("--grid", action="store_true", help="also make the all-clips grid with the vanilla reference beside the clips")
    parser.add_argument("--sheet", action="store_true", help="also make the still image of the approval, sheets/preview_size.png (a second Blender start)")
    parser.add_argument("--hands", action="store_true", help="also make the hand close-up sheet, sheets/hands_closeup.png (the idle and the attack, or every clip with --roles all; --sheet makes it too)")
    parser.add_argument("--weapons", action="store_true", help="also make the weapon close-up sheet, sheets/weapon_closeup.png (every clip; --sheet makes it too)")
    parser.add_argument("--stills-only", action="store_true", help="make only the still sheets (--sheet, --hands, --weapons) and no videos")
    parser.add_argument("--min-seconds", type=float, default=MIN_SECONDS, help="every video runs at least this long (default 8)")
    parser.add_argument("--plays", type=int, default=PLAYS, help="a one-shot clip (attack, defend, death) plays at least this often (default 3)")
    parser.add_argument("--hold", type=float, default=HOLD_SECONDS, help="seconds held on the last frame after each play of a one-shot clip (default 0.5)")
    parser.add_argument("--keep-tiles", action="store_true", help="keep the rendered tiles")
    parser.add_argument("--no-strips", action="store_true", help="skip the filmstrip PNG of each video")
    parser.add_argument("--rider", type=Path, help="a mount's rider folder, drawn on the mount's Saddle_Node (as review_unit.py --rider)")
    parser.add_argument("--rider-stem")
    parser.add_argument("--rider-scale", type=float, default=1.0)
    parser.add_argument("--rider-roles", nargs="*", default=[], metavar="ROLE=RIDER_ROLE")
    heavy_job.add_argument(parser)
    args = parser.parse_args(argv)
    if (args.folder / "GEOMETRY_ONLY.txt").exists():  # static_model.py --geometry-only: flat grey placeholder maps
        raise SystemExit(f"GEOMETRY-ONLY: {args.folder} holds placeholder textures from an untextured source, so it is no model to approve. "
                         "Texture it, rerun static_model.py without --geometry-only, then film that folder. static_sheets.py still shows its geometry.")
    heavy_job.apply(args)
    video_encode.find_ffmpeg()  # fail before the Blender start when there is no ffmpeg
    if args.rider:
        weapon_sheets.RIDER.update(folder=str(args.rider), stem=args.rider_stem, scale=args.rider_scale, roles=dict(pair.split("=", 1) for pair in args.rider_roles))
    if args.mod_root:
        weapon_sheets.MOD_ROOT = args.mod_root.resolve()
    if args.entity_scale is None and not args.jobs_config and not (args.designer or args.grid or args.sheet or args.hands or args.weapons):
        args.entity_scale = 1.0  # the close-up is framed on the unit itself: the entity scale only sizes the designer view
    settings = video_settings(args.jobs_config, args.unit, args.entity_scale, args.reference, args.reference_scale)
    if args.jobs_config and args.unit:
        from lib import unit_effects

        meshes = sorted(args.folder.glob("*.mesh"))
        gap = unit_effects.fire_gap(json.loads(Path(args.jobs_config).read_text(encoding="utf-8"))["jobs"][args.unit], args.folder,
                                    meshes[0].stem) if meshes else None
        if gap:
            raise SystemExit(f"FIRE-EFFECTS-MISSING: {gap}")
    if not args.stills_only:
        manifest = make_videos(args.folder.resolve(), args.out.resolve(), settings, args.roles, args.designer, args.grid, args.step,
                               args.closeup_px, args.keep_tiles, not args.no_strips, args.closeup_share,
                               args.min_seconds, args.plays, args.hold)
        note = fire_note(args.folder, manifest.get("unit", ""), args.roles)
        if note:
            manifest["fire_review"] = note
            (args.out / "videos.json").write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8", newline="\n")
            print(note)
        for entry in manifest["videos"]:
            print(f"{entry['file']}: {entry['frames']} frames at {entry['fps']:g}/s, {entry['pixels'][0]}x{entry['pixels'][1]}, {entry['mb']} MB")
    if args.hands or args.sheet:
        every = [role.lower() for role in args.roles] == ["all"]
        print(hands_sheet(args.folder.resolve(), args.out.resolve(), [] if every else list(HAND_ROLES)))
    if args.weapons or args.sheet:
        print(weapon_sheet(args.folder.resolve(), args.out.resolve(), []))
    if args.sheet:
        weapon_sheets.LOOK.update(SCENE)  # the still sheet for the user has the videos' look; weapon_sheets.py --sheet preview alone keeps the reviewers' magenta
        weapon_sheets.PREVIEW.update(settings)
        print(weapon_sheets.preview_sheet(args.folder.resolve(), args.out.resolve()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
