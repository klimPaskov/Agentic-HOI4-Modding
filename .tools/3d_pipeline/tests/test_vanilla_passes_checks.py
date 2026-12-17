"""A check must pass on vanilla's own model of the kind before it judges ours.

Runs `check_unit_files.py --model-kind vehicle` on vanilla's own tanks, read from the game folder at run time (nothing of
the game is stored in the repository). Every error vanilla's tank gets must be in `STRICTER_THAN_VANILLA`, with the reason
the kit asks more than vanilla does. A new rule that fails vanilla, with no reason recorded, fails this test.

The game folder is `HOI4_GAME_DIR` or the default Steam path. Without the game the tests are skipped, and a skip is
reported as not run, never as a pass.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PIPELINE = Path(__file__).resolve().parents[1]
GAME = Path(os.environ.get("HOI4_GAME_DIR") or r"C:/Program Files (x86)/Steam/steamapps/common/Hearts of Iron IV")
TANKS = GAME / "gfx" / "models" / "units" / "tanks"

# Rules vanilla's own tank fails on purpose, each with the reason the kit holds a model to more than vanilla.
STRICTER_THAN_VANILLA = {
    "STATIC-TRACK-GROUND": "vanilla's move bounces the whole tank, tracks included, 4 to 6 % of its height into the ground; "
                           "reviewers saw that bounce as a hop on a made tank, so the route keeps the running gear on the ground "
                           "and only the hull bobs on its suspension",
    "STATIC-SHADING": "vanilla's hand-made normals lean at hard corners; on a generated mesh the same lean smeared plain faces "
                      "with streaks in review, so the route holds generated meshes to 1 %",
    "STATIC-RIGID": "vanilla's light tank shares 13 vertices between bones; a generated mesh has no hand-placed seams, and a "
                    "shared vertex there bends a part, so every part of a made tank is rigid",
    "STATIC-LANDING": "vanilla's heavy tank death leaves the turret 108 degrees off its base in the air; a reviewer read that as a "
                      "fault on a made tank, so a blown-off turret lands flat",
    "STATIC-PART-CLIP": "vanilla's heavy tank death drives the turret through the hull; the route keeps a blown-off turret clear",
    "STATIC-SIZE": "the size rule compares a made tank with the median of nine vanilla tanks at the job's size reference; "
                   "vanilla's own heavy tank is smaller than that median",
    "STATIC-LOCATORS": "vanilla's heavy tank names its exhaust locators left and right, the entity the route writes uses one",
    "UNIT-ROLE-MISSING": "vanilla's light tank has no death clip of its own (its entity borrows another tank's)",
}
# The motion rules that must pass on vanilla's own clips, whatever else fails.
MUST_PASS = ("UNIT-ANIM-SAME", "UNIT-ANIM-STATIC", "STATIC-WHEEL-GROUND", "STATIC-RECOIL", "STATIC-WHEELS")


def check_vanilla(tank: str, death_from: str | None = None) -> list:
    folder = Path(tempfile.mkdtemp(prefix="vanilla_check_"))
    try:
        shutil.copyfile(TANKS / f"{tank}.mesh", folder / "vt.mesh")
        for role, clip in (("idle", "idle"), ("move", "moving"), ("attack", "attack")):
            shutil.copyfile(TANKS / f"{tank}_{clip}.anim", folder / f"vt_{role}.anim")
        death = TANKS / f"{death_from or tank}_death.anim"
        if death.exists() and (death_from is None or death_from == tank):
            shutil.copyfile(death, folder / "vt_death.anim")
        size = tank if tank in ("GER_tank_light",) else "generic_tank_heavy"
        result = subprocess.run([sys.executable, "-B", str(PIPELINE / "check_unit_files.py"), str(folder), "--model-kind", "vehicle",
                                 "--size-reference", size, "--json"], capture_output=True, text=True, encoding="utf-8", timeout=900)
        if not result.stdout.strip():
            raise AssertionError(f"check_unit_files gave no output: {result.stderr[-2000:]}")
        return json.loads(result.stdout).get("findings", [])
    finally:
        shutil.rmtree(folder, ignore_errors=True)


@unittest.skipUnless(TANKS.is_dir(), "the game is not installed here (set HOI4_GAME_DIR): not run")
class VanillaTankPassesTheVehicleChecks(unittest.TestCase):
    def assert_vanilla(self, findings):
        errors = {f["rule"] for f in findings if f.get("severity") == "error"}
        unexplained = errors - set(STRICTER_THAN_VANILLA)
        self.assertFalse(unexplained, f"rules that fail vanilla's own tank with no recorded reason: {sorted(unexplained)}")
        self.assertFalse(errors & set(MUST_PASS), f"motion rules vanilla's own clips fail: {sorted(errors & set(MUST_PASS))}")

    def test_light_tank(self):
        self.assert_vanilla(check_vanilla("GER_tank_light"))

    def test_heavy_tank_with_its_death(self):
        self.assert_vanilla(check_vanilla("GER_tank_heavy"))

    def test_vanilla_attack_is_apart_from_its_move(self):
        # UNIT-ANIM-SAME failed a made tank whose attack turned its turret for the shot; vanilla's attack turns no turret
        # and its move and attack lie 25 to 29 % apart, over the rule's 12 %
        sys.path.insert(0, str(PIPELINE))
        from lib import pdx_deform, pdx_motion

        for tank in ("GER_tank_light", "GER_tank_medium"):
            mesh = pdx_deform.load_mesh(TANKS / f"{tank}.mesh")
            move = pdx_deform.load_anim(TANKS / f"{tank}_moving.anim")
            attack = pdx_deform.load_anim(TANKS / f"{tank}_attack.anim")
            larger = max(pdx_motion.motion_amount(mesh, move), pdx_motion.motion_amount(mesh, attack))
            self.assertGreater(pdx_motion.clip_distance(mesh, move, attack) / larger, pdx_motion.SAME_RATIO, tank)


if __name__ == "__main__":
    unittest.main()
