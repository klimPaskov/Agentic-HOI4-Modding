"""Wire the mount and the armed rider under the vanilla cavalry alias."""

from __future__ import annotations

import shutil

from armed.soldier import ROLES, run
from cavalry.fall import IMPACT
from cavalry.gaits import STEPS
from cavalry.horse import SCALE
from lib import pdx_deform, unit_registration as registration, unit_sounds

CREDITS = """# Cavalry motion

The horse and mounted actions are procedural. The rider lands in a pose
adapted from Mesh2Motion's CC0 death-a clip (https://github.com/Mesh2Motion/mesh2motion-app).
"""


def entity(name, stem, rider, land):
    """Match the rider's states and blend durations, including a non-looping death."""
    text = registration.entity_block(name, stem, list(ROLES), SCALE, attach={"Saddle_Node": rider})
    sounds = unit_sounds.sounds_for("mount")
    for role, seconds in (("move", 0), ("attack", 0), ("support_attack", 0), ("defend", 1.65), ("retreat", 0), ("death", land)):
        sound = sounds["death"] if role == "death" else sounds["move"]
        match = f'name = "{role}" animation = "{role}"'
        i = text.index("}", text.index(match))
        event = f'\n\t\tevent = {{ time = {seconds:.2f} sound = {{ soundeffect = "{sound}" }} }}\n\t'
        text = text[:i].rstrip() + event + text[i:]
    return text


def register(unit, a, log):
    out = unit / "for_mod"
    horse, rider = a.name + "_horse", a.name + "_rider"
    gun = ("--gun", unit / "armed/weapon.json") if a.weapon_class == "rifle" else ()
    sounds = unit_sounds.sounds_for("rider")
    game = ("--game", a.roster.game) if a.roster.game else ()
    # The rider's own clip is relative to a falling saddle. Impact is timed in world space.
    clip = pdx_deform.load_anim(unit / "mount" / f"{horse}_death.anim")
    run(log, "wire.py", unit / "sep", rider, out, "--under", a.under, "--scale", a.scale, *gun, *game,
        "--sounds", ",".join(sounds[role] for role in ("move", "attack", "death")), "--land-seconds", IMPACT / clip.fps)
    folder = f"gfx/models/units/{a.under}/{horse}"
    dst = out / folder
    shutil.copytree(unit / "mount", dst)
    streams = registration.mesh_streams(dst / f"{horse}.mesh")
    block = registration.pdxmesh_block(horse, folder, list(streams), list(ROLES), streams=streams)
    (dst / f"{horse}.asset").write_text(registration.animation_blocks(horse, list(ROLES)) + "\n", encoding="utf-8", newline="\n")
    entities = out / "gfx/entities"
    (entities / f"{a.name}.gfx").write_text("objectTypes = {\n" + block + "\n}\n", encoding="utf-8", newline="\n")
    model = pdx_deform.load_mesh(dst / f"{horse}.mesh")
    land = unit_sounds.ground_frame(model, clip) / clip.fps
    names = [a.name + "_entity", *a.roster.aliases[:1]]
    text = "\n\n".join(entity(name, horse, rider + "_entity", land) for name in names)
    (entities / a.roster.filename).write_text(a.roster.variants(text), encoding="utf-8", newline="\n")
    # Stagger the two hoof contacts.
    path = entities / f"{rider}.asset"
    text = path.read_text(encoding="utf-8")
    text = text.replace('animation = "move" animation_blend_time = 0.5', 'animation = "move" animation_blend_time = 0.3')
    text = text.replace('animation = "support_attack" animation_blend_time = 0.3 animation_speed = 1.0',
                        'animation = "support_attack" animation_blend_time = 0.2 animation_speed = 1.0 looping = no')
    for role in ("move", "retreat"):
        i = text.index("event = {", text.index(f'name = "{role}"')) + len("event = {")
        j = text.index("sound =", i)
        moment = STEPS[role] / (2 * clip.fps)
        text = text[:i] + f" time = {moment:.2f} " + text[j:]
    path.write_text(text, encoding="utf-8", newline="\n")
    (out / "CREDITS.md").write_text(CREDITS, encoding="utf-8", newline="\n")
