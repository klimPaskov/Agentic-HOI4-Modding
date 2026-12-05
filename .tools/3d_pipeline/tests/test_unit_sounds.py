"""lib/unit_sounds.py: every animated unit plays sounds on move, attack and death, from base-game soundeffects by default."""

from __future__ import annotations

import sys
import tempfile
import unittest
from collections import namedtuple
from pathlib import Path

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import check_unit_files
from lib import paths, unit_sounds
from test_deformation_checks import write_anim, write_mesh

# The soundeffects the default table may name: each is defined by the base game in sound/*.asset (HOI4 1.19.4.1), with a bare name.
BASE_GAME_SOUNDEFFECTS = {
    "infantry_move_animation", "metal_impact", "impact_low", "rock_impact", "horse_walking", "missile_whoosh",
    "motorized_unit_move_animation", "light_armour_fire", "explosion_small", "infantry_rifle_attack",
}

SILENT = """entity = {
\tname = "ab_ghoul_entity"
\tpdxmesh = "ab_ghoul_mesh"
\tstate = { name = "idle" animation = "idle" }
\tstate = { name = "move" animation = "move"
\t\tevent = { time = 0 sound = { soundeffect = infantry_move_animation } }
\t}
\tstate = { name = "attack" animation = "attack" }
\tstate = { name = "death" animation = "death" }
}
"""


def body(positions_y=(0.0, 1.0)):
    """A small skinned box on the Root bone, two units tall."""

    positions = [(x, y, z) for y in positions_y for x in (-0.3, 0.3) for z in (-0.3, 0.3)]
    triangles = [(0, 1, 2), (1, 3, 2), (4, 6, 5), (5, 6, 7), (0, 4, 1), (1, 4, 5)]
    return positions, triangles, [0] * len(positions)


class Table(unittest.TestCase):
    def test_every_default_names_a_base_game_soundeffect_and_every_unit_type_has_a_row(self) -> None:
        config = unit_sounds.load_config()
        used = {name for row in [config["defaults"], *config["types"].values()] for name in row.values()}
        self.assertLessEqual(used, BASE_GAME_SOUNDEFFECTS)
        self.assertEqual(set(config["types"]), set(paths.load_unit_types()))
        for unit_type in config["types"]:
            chosen = unit_sounds.sounds_for(unit_type, config)
            self.assertTrue(all(chosen.get(role) for role in ("move", "attack", "death", "defend", "support_attack")), unit_type)
        self.assertEqual(unit_sounds.sounds_for("mount", config)["move"], "horse_walking")
        self.assertEqual(unit_sounds.sounds_for("archer", config)["defend"], "missile_whoosh")

    def test_a_static_kind_gets_sounds_only_for_the_states_its_vanilla_entity_leaves_silent(self) -> None:
        config = unit_sounds.load_config()
        used = {name for row in config["static_kinds"].values() for name in row.values()}
        self.assertLessEqual(used, BASE_GAME_SOUNDEFFECTS)
        gun = """entity = { name = "x_entity"
\tstate = { name = "move" animation = "move" }
\tstate = { name = "attack" animation = "attack"
\t\tevent = { time = 0 sound = { soundeffect = artillery_unit_fire_01 } }
\t}
\tstate = { name = "death" animation = "idle" }
}
"""
        added = unit_sounds.static_kind_sounds("artillery", gun, config)
        self.assertEqual({row["role"]: row["soundeffect"] for row in added}, {"move": "motorized_unit_move_animation", "death": "explosion_small"})
        self.assertTrue(all(row["frame"] == 0 for row in added))
        self.assertEqual(unit_sounds.static_kind_sounds("building", gun, config), [])

    def test_the_names_a_sound_asset_defines_are_read_bare_or_quoted(self) -> None:
        text = 'soundeffect = { name = metal_impact sounds = { sound = a } }\n# soundeffect = { name = commented }\nsoundeffect = {\n\tname = "mod_snarl"\n}\n'
        self.assertEqual(unit_sounds.soundeffect_names(text), ["metal_impact", "mod_snarl"])


class Check(unittest.TestCase):
    def test_a_silent_attack_and_death_fail(self) -> None:
        findings = unit_sounds.sound_findings(SILENT, "ab_ghoul_entity")
        self.assertEqual([(item["rule"], item["role"]) for item in findings], [("UNIT-SOUND-MISSING", "attack"), ("UNIT-SOUND-MISSING", "death")])
        self.assertEqual(unit_sounds.roles_without_sound(SILENT), ["attack", "death"])

    def test_a_unit_that_sounds_on_each_role_passes(self) -> None:
        wired = SILENT.replace('name = "attack" animation = "attack" }', 'name = "attack" animation = "attack"\n\t\tevent = { time = 0.5 sound = { soundeffect = "metal_impact" } }\n\t}')
        wired = wired.replace('name = "death" animation = "death" }', 'name = "death" animation = "death"\n\t\tevent = { time = 1 sound = { soundeffect = impact_low } }\n\t}')
        self.assertEqual(unit_sounds.sound_findings(wired), [])
        # a state the entity does not have is not asked for (a static model has no move)
        self.assertEqual(unit_sounds.sound_findings('entity = { name = "x" state = { name = "idle" animation = "idle" } }'), [])

    def test_check_unit_files_fails_a_silent_entity_in_the_mod(self) -> None:
        with tempfile.TemporaryDirectory() as name:
            mod = Path(name)
            path = mod / "gfx" / "entities" / "ab_units.asset"
            path.parent.mkdir(parents=True)
            path.write_text("entity = { name = \"other\" state = { name = \"attack\" } }\n" + SILENT, encoding="utf-8")
            entity = namedtuple("Entity", "name path")("ab_ghoul_entity", "gfx/entities/ab_units.asset")
            findings = check_unit_files.entity_sound_findings(entity, mod)
            self.assertEqual([(item.rule, item.severity) for item in findings], [("UNIT-SOUND-MISSING", "error")] * 2)
            self.assertIn("entity ab_ghoul_entity: the attack state plays no sound", findings[0].message)
            self.assertEqual(unit_sounds.entity_block(path.read_text(encoding="utf-8"), "other").count("ab_ghoul"), 0)


class Timing(unittest.TestCase):
    def test_the_death_sound_lands_when_the_body_reaches_the_ground(self) -> None:
        positions, triangles, bones = body()
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            write_mesh(folder / "u.mesh", positions, triangles, bones)
            # the body stands still for 10 frames, falls 1 unit over frames 10 to 20, then lies still
            write_anim(folder / "u_death.anim", 30, lambda f: {"Root": ((0.0, 1.0 - min(max(f - 10, 0), 10) / 10.0, 0.0), (0.0, 0.0, 0.0, 1.0))})
            plan, notes = unit_sounds.default_plan("infantry_melee", folder / "u.mesh", {"death": folder / "u_death.anim"})
        self.assertEqual(notes, [])
        self.assertEqual([(item["role"], item["soundeffect"]) for item in plan], [("death", "impact_low")])
        self.assertIn(plan[0]["frame"], (19, 20))  # 90% of the drop is frame 19, within float error of the edge

    def test_the_attack_sound_lands_where_the_stroke_stops(self) -> None:
        positions, triangles, bones = body()
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            write_mesh(folder / "u.mesh", positions, triangles, bones)
            # the right hand swings down fast over frames 8 to 12 and holds there
            def pose(frame):
                share = min(max(frame - 8, 0), 4) / 4.0
                return {"HandR": ((1.0, -1.5 * share, 0.0), (0.0, 0.0, 0.0, 1.0))}
            write_anim(folder / "u_attack.anim", 30, pose)
            plan, notes = unit_sounds.default_plan("infantry_melee", folder / "u.mesh", {"attack": folder / "u_attack.anim", "move": folder / "u_attack.anim"})
        self.assertEqual(notes, [])
        frames = {item["role"]: item["frame"] for item in plan}
        self.assertEqual(frames["move"], 0)
        self.assertGreaterEqual(frames["attack"], 9)
        self.assertLessEqual(frames["attack"], 13)

    def test_each_blow_of_a_clip_gets_its_own_sound(self) -> None:
        positions, triangles, bones = body()
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            write_mesh(folder / "u.mesh", positions, triangles, bones)
            # two blows: the hand swings down over frames 8 to 12, back up by 25, down again over 40 to 44
            def pose(frame):
                if frame <= 12:
                    share = min(max(frame - 8, 0), 4) / 4.0
                elif frame <= 25:
                    share = 1.0 - (frame - 12) / 13.0
                else:
                    share = min(max(frame - 40, 0), 4) / 4.0
                return {"HandR": ((1.0, -1.5 * share, 0.0), (0.0, 0.0, 0.0, 1.0))}
            write_anim(folder / "u_attack.anim", 60, pose)
            plan, notes = unit_sounds.default_plan("infantry_melee", folder / "u.mesh", {"attack": folder / "u_attack.anim"})
        self.assertEqual(notes, [])
        frames = [item["frame"] for item in plan]
        self.assertEqual(len(frames), 2, frames)
        self.assertTrue(9 <= frames[0] <= 13 and 41 <= frames[1] <= 45, frames)

    def test_a_clip_with_no_readable_blow_falls_back_and_says_so(self) -> None:
        positions, triangles, bones = body()
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            write_mesh(folder / "u.mesh", positions, triangles, bones)
            write_anim(folder / "u_attack.anim", 31, lambda f: {"HandR": ((1.0, 0.001 * f, 0.0), (0.0, 0.0, 0.0, 1.0))})
            plan, notes = unit_sounds.default_plan("infantry_melee", folder / "u.mesh", {"attack": folder / "u_attack.anim"},
                                                   clip_samples={"u_attack.anim": 31})
        self.assertEqual(plan, [{"role": "attack", "soundeffect": "metal_impact", "frame": 12}])
        self.assertTrue(any("no readable blow" in note for note in notes), notes)

    def test_an_unreadable_clip_falls_back_to_a_share_of_the_clip_and_says_so(self) -> None:
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            (folder / "u.mesh").write_bytes(b"not a mesh")
            plan, notes = unit_sounds.default_plan("vehicle", folder / "u.mesh", {"attack": folder / "u_attack.anim", "death": folder / "u_death.anim"},
                                                   clip_samples={"u_attack.anim": 51, "u_death.anim": 11})
        self.assertEqual({item["role"]: (item["soundeffect"], item["frame"]) for item in plan},
                         {"attack": ("light_armour_fire", 20), "death": ("explosion_small", 6)})
        self.assertTrue(any("fixed shares" in note for note in notes))


if __name__ == "__main__":
    unittest.main()
