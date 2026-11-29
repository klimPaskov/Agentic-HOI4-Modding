"""How a retreat moves, and a mod's share of backward walks (TRIPO-RETREAT-VARIETY).

The maintainer saw too many retreats that are the move played as a backward walk and asked for variety per type (2026-11-29). `retreat_kind`
classifies one clip from its feet. When a foot is on the ground it slides back against the hips in a forward walk and forward in a backward
walk (`stance_slide`), and the shoulder line's turn from its first frame (`turn_degrees`) tells a unit that has turned round to run.

- `backward`: the stance feet slide the opposite way to the move clip's (each at least `MIN_SLIDE`) and the unit stays within `MAX_TURN` of its first facing.
- `turned`: the unit turns at least `TURNED` degrees in the clip (it runs away facing away).
- `other`: neither (a stagger, a crawl, a hover, wheels, no feet).
"""

from __future__ import annotations

from typing import Dict, List, Optional

import numpy as np

from . import map_read, pdx_deform, pdx_motion

MAX_TURN = 60.0
TURNED = 100.0
MIN_SLIDE = 0.02  # heights a second: a stance foot that slides less than this reads as no gait
CONTACT_BAND = 0.08  # a foot within this share of the height of its lowest point is on the ground


def _feet(mesh: pdx_deform.SkinnedMesh) -> List[int]:
    return [i for i, n in enumerate(mesh.bones) if "foot" in n.lower() and "control" not in n.lower()]


def _hips(mesh: pdx_deform.SkinnedMesh) -> int:
    return next((i for i, n in enumerate(mesh.bones) if n.lower() in ("hips", "pelvis")), 0)


def stance_slide(mesh: pdx_deform.SkinnedMesh, anim: pdx_deform.Animation) -> Optional[float]:
    """Mean velocity along the front, in heights a second, of the feet while on the ground, against the hips. Negative for a forward walk."""

    feet = _feet(mesh)
    if not feet:
        return None
    joints = pdx_motion.posed_joints(mesh, anim)
    front = map_read.front_of(mesh)
    height = max(mesh.height, 1e-6)
    along = (joints[:, feet] - joints[:, [_hips(mesh)]]) @ front / height
    ground = joints[:, feet, 1]
    velocity = np.gradient(along, axis=0) * float(anim.fps or 30.0)
    low = ground <= ground.min(axis=0, keepdims=True) + CONTACT_BAND * height
    return float(velocity[low].mean()) if low.any() else None


def turn_degrees(mesh: pdx_deform.SkinnedMesh, anim: pdx_deform.Animation) -> float:
    """The largest angle the line across the hips and shoulders turns from its first frame, in degrees, on the ground plane."""

    names = [n.lower() for n in mesh.bones]

    def side(prefix: str) -> Optional[int]:
        for word in ("upleg", "thigh", "hip", "shoulder", "arm"):
            for i, n in enumerate(names):
                if (n.startswith(prefix) or n.endswith("_" + prefix[0])) and word in n:
                    return i
        return None

    left, right = side("left"), side("right")
    if left is None or right is None:
        return 0.0
    joints = pdx_motion.posed_joints(mesh, anim)
    across = joints[:, left] - joints[:, right]
    heading = np.degrees(np.arctan2(across[:, 2], across[:, 0]))
    return float(np.abs((heading - heading[0] + 180.0) % 360.0 - 180.0).max())


def retreat_kind(mesh: pdx_deform.SkinnedMesh, retreat: pdx_deform.Animation, move: Optional[pdx_deform.Animation] = None) -> Dict[str, object]:
    """The retreat's kind. With the unit's move clip, a backward walk is a retreat whose stance feet slide the opposite way to the move's (both at
    least `MIN_SLIDE`): that holds whichever way the rig faces, which the foot-to-toe or head direction does not always tell. Without it the sign
    of the slide against the rig's front decides."""

    slide = stance_slide(mesh, retreat)
    turn = turn_degrees(mesh, retreat)
    move_slide = stance_slide(mesh, move) if move is not None else None
    if turn >= TURNED:
        kind = "turned"
    elif slide is not None and abs(slide) >= MIN_SLIDE and turn <= MAX_TURN and (
            (move_slide is not None and abs(move_slide) >= MIN_SLIDE and slide * move_slide < 0) or (move is None and slide > 0)):
        kind = "backward"
    else:
        kind = "other"
    return {"kind": kind, "slide": None if slide is None else round(slide, 3), "move_slide": None if move_slide is None else round(move_slide, 3),
            "turn": round(turn, 1)}
