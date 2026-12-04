"""The strike sheet: one picture that shows whether an attack reads as a blow, drawn in numpy and Pillow from the exported files. No Blender.

Why. Fresh reviewers judge stills (D-184), and a still frame every half second can miss a 0.15 s blow or show it as two unrelated poses. The
owner failed most attacks for not reading as a strike. A reviewer, and the agent itself, must see the blow's shape at a glance: where the
wind-up is, how fast the weapon comes through, where it ends, and whether the head or the butt leads.

The sheet, per clip:

- Two rows of key frames, a side view (from the striking arm's side) and the map camera's view from the front and above: the stance, the
  wind-up, the middle of the fast stroke, the impact and the recovery. Key frames come from the weapon tip's (or the striking hand's) speed, not
  at even spacing, so the blow is never between two tiles.
- A trail tile per view: the body at the impact, the tip's whole path drawn over it and coloured by speed (blue slow, red fast), and ghosts of
  the weapon over the fast stroke. A real blow is one long red arc ending in front of the unit. Arm waving is a tangle of short loops.
- A speed graph of the tip with the fast stroke marked, and the numbers `lib/strike_path.path_numbers` gives, printed beside it.

The renderer is a painter's algorithm over the skinned triangles (flat shading, no texture), about a second per tile for a 20,000-triangle unit.
It shows pose and motion, not materials: the Blender sheets stay the judge of the look.
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from . import pdx_deform, pdx_motion, strike_path

TILE = 240
MARGIN = 0.08
BODY = (178, 178, 170)
WEAPON = (200, 60, 50)
BACKGROUND = (236, 236, 236)
GROUND = (205, 205, 200)
TEXT = (20, 20, 20)
MAP_PITCH = 50.0  # degrees the map camera looks down
WIND_SECONDS = 1.0  # the wind-up is looked for in this long before the fast stroke


def _view_axes(front: np.ndarray, side_sign: float, kind: str) -> np.ndarray:
    """(3, 3) rows: screen right, screen up, toward the viewer. `side` looks at the striking arm's side, `map` from the front and above."""

    up = np.array([0.0, 1.0, 0.0])
    front = front / max(np.linalg.norm(front), 1e-9)
    lateral = np.cross(up, front)  # the unit's left
    # The game's files are left-handed (the exporter mirrors x), so screen right is the cross product's opposite: a weapon in the
    # unit's LeftHand shows on the viewer's right from the front, as in the unit's picture.
    if kind == "side":
        toward = lateral * side_sign
        right = -np.cross(up, toward)
        return np.stack([right, up, toward])
    pitch = np.radians(MAP_PITCH)
    toward = front * np.cos(pitch) + up * np.sin(pitch)
    right = -np.cross(up, toward)
    right /= np.linalg.norm(right)
    screen_up = -np.cross(toward, right)
    return np.stack([right, screen_up, toward])


def _fit(points: Sequence[np.ndarray], axes: np.ndarray) -> Tuple[np.ndarray, float]:
    """The screen centre and scale that fit every point set into a tile."""

    projected = np.concatenate([np.asarray(p) @ axes[:2].T for p in points])
    low, high = projected.min(axis=0), projected.max(axis=0)
    size = max(float((high - low).max()), 1e-6)
    return (low + high) / 2.0, (1.0 - 2 * MARGIN) * TILE / size


def _screen(points: np.ndarray, axes: np.ndarray, centre: np.ndarray, scale: float) -> np.ndarray:
    xy = (points @ axes[:2].T - centre) * scale
    return np.stack([TILE / 2 + xy[:, 0], TILE / 2 - xy[:, 1]], axis=1)


def draw_body(draw, positions: np.ndarray, triangles: np.ndarray, weapon: np.ndarray, axes: np.ndarray, centre: np.ndarray, scale: float,
              offset: Tuple[int, int] = (0, 0), alpha_weapon_only: bool = False, colour: Optional[Tuple[int, int, int]] = None) -> None:
    """Draw the posed triangles far to near with flat shading. `weapon` is a per-triangle mask drawn in the weapon colour."""

    tri = positions[triangles]
    depth = (tri.mean(axis=1) @ axes[2])
    normal = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    normal /= np.maximum(np.linalg.norm(normal, axis=1, keepdims=True), 1e-12)
    light = np.array([0.35, 0.8, 0.5])
    light = light @ axes / np.linalg.norm(light)  # a light from the viewer's upper right, in world space
    shade = 0.45 + 0.55 * np.abs(normal @ light)
    screen = _screen(tri.reshape(-1, 3), axes, centre, scale).reshape(-1, 3, 2) + np.asarray(offset, float)
    for index in np.argsort(depth):
        if alpha_weapon_only and not weapon[index]:
            continue
        base = colour or (WEAPON if weapon[index] else BODY)
        fill = tuple(int(c * shade[index]) for c in base)
        draw.polygon([tuple(p) for p in screen[index]], fill=fill)


def speed_colour(share: float) -> Tuple[int, int, int]:
    share = float(np.clip(share, 0.0, 1.0))
    return (int(40 + 215 * share), int(90 * (1 - share) + 30), int(230 * (1 - share) + 25))


def key_frames(track: np.ndarray, reference: np.ndarray, front: np.ndarray, height: float, fps: float) -> Dict[str, int]:
    """stance, wind_up, stroke, impact, recovery: frames picked from the end's speed (see the module text)."""

    count = len(track)
    numbers = strike_path.path_numbers(track, reference, front, height, fps) or {"frames": [0, count - 1]}
    start, end = numbers["frames"]
    relative = (np.asarray(track) - np.asarray(reference)) / max(height, 1e-9)
    direction = relative[end] - relative[start]
    direction = direction / max(np.linalg.norm(direction), 1e-9)
    first = max(0, start - int(WIND_SECONDS * fps))
    before = relative[first : start + 1]
    wind = first + int(((relative[start] - before) @ direction).argmax()) if start > 0 else 0
    stance = max(0, wind - int(0.4 * fps))
    stop = min(end + strike_path.STOP_FRAMES, count - 1)
    return {"stance": stance, "wind_up": wind, "stroke": (start + end) // 2, "impact": stop, "recovery": min(stop + int(0.4 * fps), count - 1)}


def render_sheet(mesh_path: Path, anim_path: Path, out_png: Path, title: str = "", end: Optional[str] = None) -> Dict[str, object]:
    """Write the strike sheet of one clip and return its key frames and numbers. `end` names the tracked end (a `<hand>:tip` or a hand);
    default: the weapon tip with the fastest stroke, else the fastest hand."""

    from PIL import Image, ImageDraw

    mesh = pdx_deform.load_mesh(mesh_path)
    anim = pdx_deform.load_anim(anim_path)
    fps = float(anim.fps or 30.0)
    tracks, reference, front, height = strike_path.end_tracks(mesh, anim)
    matrices = pdx_deform.skinning_matrices(mesh, anim)
    from . import tripo_weapon_strike

    held = tripo_weapon_strike.weapon_bone(mesh)
    head = tripo_weapon_strike.weapon_head(mesh, held[0]) if held else None
    if head is not None:  # the weapon's head (its wider end), which a blow must lead with, not its farthest point from the hand
        tracks[f"{held[1]}:head"] = np.stack([pdx_deform.skin(mesh, matrices[f])[head] for f in range(anim.frames)])
    numbers = {name: strike_path.path_numbers(track, reference, front, height, fps) for name, track in tracks.items()}
    numbers = {name: row for name, row in numbers.items() if row}
    if end is None and head is not None and f"{held[1]}:head" in numbers:
        end = f"{held[1]}:head"
    if end is None:
        tips = [name for name in numbers if name.endswith(":tip")]
        pool = tips or [name for name in numbers if "hand" in name.lower()] or list(numbers)
        end = max(pool, key=lambda name: numbers[name]["speed"])
    track = tracks[end]
    keys = key_frames(track, reference, front, height, fps)
    frames = sorted(set(keys.values()) | set(range(0, anim.frames)))
    posed = {frame: pdx_deform.skin(mesh, matrices[frame]) for frame in frames}
    dominant = pdx_deform.dominant_bones(mesh)
    weapon_bones = {i for i, name in enumerate(mesh.bones) if "weapon" in name.lower()}
    tips = strike_path.weapon_tips(mesh)
    hand = end.split(":")[0]
    if hand in tips and not weapon_bones:
        weapon_bones = set(strike_path._descendants(strike_path._children(mesh), mesh.bones.index(hand)))
    vertex_weapon = np.isin(dominant, sorted(weapon_bones)) if weapon_bones else np.zeros(len(mesh.positions), bool)
    if hand in tips and "weapon" not in " ".join(mesh.bones[b].lower() for b in weapon_bones):
        joints = pdx_motion.rest_joints(mesh)
        far = np.linalg.norm(mesh.positions - joints[mesh.bones.index(hand)], axis=1) > strike_path.TIP_MIN * height * 0.5
        vertex_weapon &= far
    tri_weapon = vertex_weapon[mesh.triangles].sum(axis=1) >= 2
    rest = pdx_motion.rest_joints(mesh)
    side_sign = 1.0
    hand_index = mesh.bones.index(hand) if hand in mesh.bones else None
    if hand_index is not None:
        lateral = np.cross(np.array([0.0, 1.0, 0.0]), front)
        side_sign = 1.0 if float((rest[hand_index] - rest.mean(axis=0)) @ lateral) >= 0 else -1.0
    order = ("stance", "wind_up", "stroke", "impact", "recovery")
    columns = len(order) + 1
    graph_height = 150
    sheet = Image.new("RGB", (TILE * columns, 24 + 2 * (TILE + 16) + graph_height + 24), BACKGROUND)
    draw = ImageDraw.Draw(sheet)
    draw.text((6, 4), f"{title or Path(anim_path).stem}   end: {end}   (strike sheet: pose and motion only, no materials)", fill=TEXT)
    numbers_end = numbers[end]
    speeds = np.zeros(anim.frames)
    relative = (track - reference) / max(height, 1e-9)
    step = min(strike_path.SPEED_FRAMES, anim.frames - 1)
    speeds[step:] = np.linalg.norm(relative[step:] - relative[:-step], axis=1) / (step / fps)
    peak = max(float(speeds.max()), 1e-9)
    for row, kind in enumerate(("side", "map")):
        axes = _view_axes(front, side_sign, kind)
        centre, scale = _fit([posed[f] for f in keys.values()] + [track], axes)
        top = 24 + row * (TILE + 16)
        for column, name in enumerate(order):
            frame = keys[name]
            left = column * TILE
            draw.rectangle([left + 2, top, left + TILE - 2, top + TILE], fill=BACKGROUND, outline=GROUND)
            draw_body(draw, posed[frame], mesh.triangles, tri_weapon, axes, centre, scale, (left, top))
            draw.text((left + 6, top + 4), f"{kind} {name} f{frame}", fill=TEXT)
        left = len(order) * TILE
        draw.rectangle([left + 2, top, left + TILE - 2, top + TILE], fill=BACKGROUND, outline=GROUND)
        draw_body(draw, posed[keys["impact"]], mesh.triangles, tri_weapon, axes, centre, scale, (left, top), colour=(205, 205, 198))
        start, stop = numbers_end["frames"]
        for frame in range(max(start - 2, 0), min(stop + 2, anim.frames - 1) + 1, 2):
            draw_body(draw, posed[frame], mesh.triangles, tri_weapon, axes, centre, scale, (left, top), alpha_weapon_only=True,
                      colour=(150, 110, 110))
        screen = _screen(track, axes, centre, scale) + np.array([left, top])
        for frame in range(1, anim.frames):
            draw.line([tuple(screen[frame - 1]), tuple(screen[frame])], fill=speed_colour(speeds[frame] / peak), width=3)
        draw.text((left + 6, top + 4), f"{kind} trail (blue slow, red fast)", fill=TEXT)
    gtop = 24 + 2 * (TILE + 16)
    gleft, gwidth = 40, TILE * columns - 60
    draw.rectangle([gleft, gtop, gleft + gwidth, gtop + graph_height - 10], outline=GROUND)
    start, stop = numbers_end["frames"]
    x = lambda f: gleft + gwidth * f / max(anim.frames - 1, 1)
    draw.rectangle([x(start), gtop + 1, x(stop), gtop + graph_height - 11], fill=(250, 215, 205))
    for name in order:
        draw.line([x(keys[name]), gtop, x(keys[name]), gtop + graph_height - 10], fill=(150, 150, 150))
    points = [(x(f), gtop + graph_height - 12 - (graph_height - 20) * speeds[f] / peak) for f in range(anim.frames)]
    draw.line(points, fill=(170, 30, 30), width=2)
    draw.text((gleft, gtop + graph_height - 8), f"tip speed over {anim.frames} frames, peak {numbers_end['speed']} heights/s.  " +
              "  ".join(f"{k} {numbers_end[k]}" for k in ("peaks", "sharp", "fast_travel", "toward", "windup", "stop", "reversals")), fill=TEXT)
    out_png = Path(out_png)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_png)
    return {"end": end, "keys": keys, "numbers": numbers_end, "png": str(out_png)}
