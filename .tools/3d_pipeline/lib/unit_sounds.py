"""Every animated unit plays sounds, as the game's own units do (D-60, D-233 in the HOI4 Factory decisions).

A game unit's sounds are events in its entity's states: `event = { time = <seconds> sound = { soundeffect = "<name>" } }`. The
soundeffect is defined in a sound `.asset` file of the game or the mod. The game's land units play one on move and on attack (and on
defend and support_attack, which reuse the attack); ships also play one on death. No sound file is made here and none is fetched: the
default plan names only soundeffects the base game defines (`config/unit_sounds.json`), and a job's own `sound_plan` may name the mod's own.

- `default_plan` gives a unit with no `sound_plan` its sound events: the move sound at the clip's start (as the game's units do), the
  attack sound on the frame the stroke lands (the fastest end's speed peak, then the frame it has slowed to a third), and the death sound
  on the frame the body reaches the ground.
- `sound_findings` fails an entity whose move, attack or death state plays no sound (UNIT-SOUND-MISSING), so no unit is wired silent.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple  # noqa: F401

import numpy as np

from . import pdx_deform

CONFIG = Path(__file__).resolve().parents[1] / "config" / "unit_sounds.json"
REQUIRED_ROLES = ("move", "attack", "death")  # a state of these names, when the entity has one, plays at least one sound
ATTACK_ROLES = ("attack", "defend", "support_attack")
LANDED_SHARE = 1.0 / 3.0  # the stroke has landed once the end's speed falls to this share of its peak
GROUND_SHARE = 0.9  # the body has reached the ground once it has made this share of its whole drop
MIN_STROKE = 0.02  # a blow moves its hand or weapon at least this share of the body's height in a frame (the devil's 0.12, a still rider's 0.006)
STROKE_SHARE = 0.6  # another blow in the same clip is at least this share of the fastest
STROKE_GAP = 15  # frames between two blows (half a second at 30)

_STATE = re.compile(r'state\s*=\s*\{\s*name\s*=\s*"?([A-Za-z0-9_]+)"?')
_SOUND = re.compile(r'\bsoundeffect\s*=\s*"?([A-Za-z0-9_]+)"?')


def load_config(path: Path = CONFIG) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def sounds_for(unit_type: str, config: Optional[dict] = None) -> Dict[str, str]:
    """The soundeffect of each role for a unit type: the type's own entries over the defaults."""

    config = config or load_config()
    chosen = dict(config["defaults"])
    chosen.update(config["types"].get(unit_type, {}))
    for role in ("defend", "support_attack"):
        chosen.setdefault(role, chosen["attack"])
    return chosen


def static_kind_sounds(kind: str, entity_text: str, config: Optional[dict] = None) -> List[dict]:
    """The sound events ({role, soundeffect, frame}) the static route adds to a static kind's entity: the config's
    `static_kinds` row, for each role whose state the entity copied from vanilla plays no sound yet (at the clip's start).
    Empty for a kind with no row (a building, a landmark)."""

    row = (config or load_config()).get("static_kinds", {}).get(kind, {})
    sounds = state_sounds(entity_text)
    return [{"role": role, "soundeffect": effect, "frame": 0} for role, effect in row.items() if role in sounds and not sounds[role]]


def strike_frames(mesh: pdx_deform.SkinnedMesh, anim: pdx_deform.Animation) -> List[int]:
    """The frames the attack's strokes land, one per blow: on the fastest end, each speed peak of at least `STROKE_SHARE` of its fastest
    and `STROKE_GAP` frames from a stronger one, then the first frame after it that has slowed to `LANDED_SHARE`. Raises ValueError for a
    clip with no readable blow (no end moves `MIN_STROKE` of the body's height in a frame), so the caller does not guess a frame silently."""

    from . import strike_path

    tracks, reference, _front, height = strike_path.end_tracks(mesh, anim)
    speeds = {name: np.linalg.norm(np.diff(track - reference, axis=0), axis=1) for name, track in tracks.items() if len(track) >= 3}
    if not speeds:
        raise ValueError("no hand, weapon or limb end to time the blow")
    # The blow is a hand's or a weapon's: a wing or tail that moves as fast does not time it, unless no hand or weapon moves much.
    striking = {name: speed for name, speed in speeds.items() if ":tip" in name or any(word in name.lower() for word in strike_path.HAND_WORDS)}
    fastest = max(float(speed.max()) for speed in speeds.values())
    if striking and max(float(speed.max()) for speed in striking.values()) >= 0.5 * fastest:
        speeds = striking
    speed = max(speeds.values(), key=lambda item: float(item.max()))
    top = float(speed.max())
    if top < MIN_STROKE * max(height, 1e-6):
        raise ValueError(f"no readable blow: the fastest end moves {top / max(height, 1e-6):.3f} of the body's height a frame (a blow moves at least {MIN_STROKE})")
    peaks = [i for i in range(len(speed)) if speed[i] >= STROKE_SHARE * top
             and (i == 0 or speed[i] >= speed[i - 1]) and (i == len(speed) - 1 or speed[i] >= speed[i + 1])]
    kept: List[int] = []
    for peak in sorted(peaks, key=lambda i: -speed[i]):
        if all(abs(peak - other) >= STROKE_GAP for other in kept):
            kept.append(peak)
    frames = []
    for peak in sorted(kept):
        after = np.nonzero(speed[peak:] <= LANDED_SHARE * speed[peak])[0]
        frames.append(int(min(peak + 1 + (int(after[0]) if len(after) else 0), anim.frames - 1)))
    landed: List[int] = []
    for frame in sorted(set(frames)):  # two strokes that land within the gap are one blow's sound
        if not landed or frame - landed[-1] >= STROKE_GAP:
            landed.append(frame)
    return landed


def strike_frame(mesh: pdx_deform.SkinnedMesh, anim: pdx_deform.Animation) -> int:
    """The frame the attack's strongest stroke lands (the first of `strike_frames` for a one-blow clip)."""

    return strike_frames(mesh, anim)[0]


def ground_frame(mesh: pdx_deform.SkinnedMesh, anim: pdx_deform.Animation) -> int:
    """The frame a falling body reaches the ground: the first frame its centre has made `GROUND_SHARE` of its whole drop. A death that
    does not fall (a burn, a collapse in place) gets the frame of its largest drop so far, which is its end."""

    matrices = pdx_deform.skinning_matrices(mesh, anim)
    sample = np.arange(0, len(mesh.positions), max(1, len(mesh.positions) // 2000))
    heights = np.array([float(pdx_deform.skin(mesh, matrices[frame])[sample][:, 1].mean()) for frame in range(anim.frames)])
    drop = heights[0] - heights.min()
    if drop <= 1e-6:
        return 0
    reached = np.nonzero(heights[0] - heights >= GROUND_SHARE * drop)[0]
    return int(reached[0]) if len(reached) else int(heights.argmin())


FALLBACK_SHARE = {"attack": 0.4, "defend": 0.4, "support_attack": 0.4, "death": 0.6}  # of the clip, when its files cannot be read


def default_plan(unit_type: str, mesh_path: Path, anim_paths: Dict[str, Path], config: Optional[dict] = None,
                 clip_samples: Optional[Dict[str, int]] = None) -> tuple[List[dict], List[str]]:
    """The sound plan of a unit with none of its own, and notes: {role, soundeffect, frame} for each role in `anim_paths` that has a
    soundeffect (move, attack, defend, support_attack, death). A clip the mesh and animation readers cannot read gets its sound at a fixed
    share of the clip (`FALLBACK_SHARE`) and a note saying so, so the unit is never left silent."""

    chosen = sounds_for(unit_type, config)
    notes: List[str] = []
    try:
        mesh = pdx_deform.load_mesh(mesh_path)
    except Exception as error:  # noqa: BLE001 - any unreadable mesh falls back to fixed shares, with a note
        mesh = None
        notes.append(f"default sounds: {Path(mesh_path).name} could not be read ({error}), so the attack and death sounds sit at fixed shares of their clips")
    plan: List[dict] = []
    for role in sorted(anim_paths):
        effect = chosen.get(role)
        if not effect:
            continue
        frames = [0]
        if role in FALLBACK_SHARE:
            try:
                if mesh is None:
                    raise ValueError("no mesh")
                anim = pdx_deform.load_anim(anim_paths[role])
                frames = strike_frames(mesh, anim) if role in ATTACK_ROLES else [ground_frame(mesh, anim)]
            except Exception as error:  # noqa: BLE001 - an unreadable clip or one with no readable blow gets a fixed share, with a note
                samples = (clip_samples or {}).get(Path(anim_paths[role]).name, 0)
                frames = [int(FALLBACK_SHARE[role] * max(samples - 1, 0))]
                if mesh is not None:
                    notes.append(f"default sounds: {Path(anim_paths[role]).name}: {error}, so its sound sits at frame {frames[0]}. "
                                 "Check the clip, or give the job a sound_plan for this role")
        plan += [{"role": role, "soundeffect": effect, "frame": int(frame)} for frame in frames]
    return plan, notes


def entity_block(text: str, name: str) -> Optional[str]:
    """The `entity = { ... }` block of `text` whose name is `name`, or None."""

    for match in re.finditer(r"\bentity\s*=\s*\{", text):
        depth, start = 0, match.end() - 1
        for end in range(start, len(text)):
            if text[end] == "{":
                depth += 1
            elif text[end] == "}":
                depth -= 1
                if depth == 0:
                    break
        block = text[match.start() : end + 1]
        if re.search(rf'^\s*entity\s*=\s*\{{\s*name\s*=\s*"?{re.escape(name)}"?', block) or re.search(
                rf'(?m)^\s*name\s*=\s*"?{re.escape(name)}"?\s*$', block.split("state", 1)[0]):
            return block
    return None


def state_sounds(entity_text: str) -> Dict[str, List[str]]:
    """{state name: the soundeffects its blocks play}, over every state block of the entity text (a name may have several blocks)."""

    out: Dict[str, List[str]] = {}
    for match in _STATE.finditer(entity_text):
        start = entity_text.index("{", match.start())
        depth = 0
        end = start
        for end in range(start, len(entity_text)):
            if entity_text[end] == "{":
                depth += 1
            elif entity_text[end] == "}":
                depth -= 1
                if depth == 0:
                    break
        out.setdefault(match.group(1), []).extend(_SOUND.findall(entity_text[start:end]))
    return out


def sound_findings(entity_text: str, subject: str = "", roles: Iterable[str] = REQUIRED_ROLES) -> List[dict]:
    """UNIT-SOUND-MISSING for each of `roles` the entity has a state for but whose states play no sound."""

    found = []
    sounds = state_sounds(entity_text)
    for role in roles:
        if role in sounds and not sounds[role]:
            found.append({"rule": "UNIT-SOUND-MISSING", "severity": "error", "subject": subject or role, "role": role,
                          "message": f"the {role} state plays no sound. The game's units play one (move and attack, ships also on death). "
                                     "Wire the unit's sound events: a job's sound_plan, or the kit's default plan (lib/unit_sounds.py)"})
    return found


def soundeffect_names(text: str) -> List[str]:
    """The soundeffects a sound .asset text defines (`soundeffect = { name = x ... }`, the name quoted or bare)."""

    text = re.sub(r"#[^\n]*", "", text)
    return re.findall(r'\bsoundeffect\s*=\s*\{\s*name\s*=\s*"?([A-Za-z0-9_]+)"?', text)


def roles_without_sound(entity_text: str, roles: Sequence[str] = REQUIRED_ROLES) -> List[str]:
    return [item["role"] for item in sound_findings(entity_text, roles=roles)]
