"""lib/vanilla_entity.py: the pdxmesh and entity text of a unit on vanilla's rifle rig. No game files."""

from __future__ import annotations

import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))

from lib import vanilla_entity as E

SPEC = {"name": "ab_rifleman", "mesh_file": "gfx/models/units/ab_rifleman/ab_rifleman.mesh"}


class Blocks(unittest.TestCase):
    def test_the_entity_attaches_vanillas_rifle_like_vanilla(self):
        text = E.render(SPEC)["asset"]
        self.assertIn('name = "ab_rifleman_entity"', text)
        self.assertIn('pdxmesh = "ab_rifleman_mesh"', text)
        for attach, node, weapon in (("rifle1", "Right_Hand_node", "right"), ("rifle2", "Left_Hand_node", "left"),
                                     ("rifle3", "mid_back_node", "long_idle"), ("rifle4", "Root_node_2", "right")):
            self.assertIn(f'attach = {{ name = "{attach}" {node} = "GER_infantry_weapon_rifle_{weapon}_entity" }}', text)
        self.assertNotIn("cigarette", text)
        self.assertIn("scale = 0.8", text)

    def test_every_state_plays_a_clip_the_mesh_block_defines(self):
        blocks = E.render(SPEC)
        defined = set(re.findall(r'animation = \{ id = "(\w+)"', blocks["gfx"]))
        played = set(re.findall(r'animation = "(\w+)"', blocks["asset"]))
        self.assertTrue(played)
        self.assertEqual(played - defined, set())
        for state in ("idle", "move", "attack", "defend", "support_attack", "retreat", "death", "training"):
            self.assertIn(f'name = "{state}"', blocks["asset"])

    def test_the_mesh_block_maps_vanillas_clip_types(self):
        gfx = E.render(SPEC)["gfx"]
        self.assertIn('file = "gfx/models/units/ab_rifleman/ab_rifleman.mesh"', gfx)
        self.assertIn('animation = { id = "idle" type = "GER_infantry_rifle_idle_animation" }', gfx)
        self.assertIn('animation = { id = "attack" type = "GER_infantry_rifle_attack_animation" }', gfx)
        self.assertIn('animation = { id = "support_attack" type = "GER_infantry_rifle_support_attack_animation" }', gfx)
        self.assertIn('animation = { id = "charge_rifle" type = "GER_infantry_rifle_charge_animation" }', gfx)
        self.assertIn('animation = { id = "death" type = "GER_infantry_rifle_death_animation" }', gfx)
        self.assertIn('animation = { id = "training" type = "GER_infantry_idle_training_animation" }', gfx)
        self.assertIn('animation = { id = "guard_rifle" type = "GER_infantry_guard_rifle_animation" }', gfx)
        self.assertIn('texture_diffuse = "ab_rifleman_diffuse.dds"', gfx)

    def test_a_clip_override_and_props(self):
        spec = dict(SPEC, clips={"attack": "GER_infantry_rifle_support_attack_animation"}, props=True, textures="ab_body", scale=1)
        blocks = E.render(spec)
        self.assertIn('animation = { id = "attack" type = "GER_infantry_rifle_support_attack_animation" }', blocks["gfx"])
        self.assertIn('texture_normal = "ab_body_normal.dds"', blocks["gfx"])
        self.assertIn('Right_Hand_node_4 = "lighter_entity"', blocks["asset"])
        self.assertIn('animation = "long_idle03"', blocks["asset"])
        self.assertIn("scale = 1\n", blocks["asset"])

    def test_vanilla_names_are_listed_for_a_game_folder_check(self):
        names = E.vanilla_names(SPEC)
        self.assertIn("GER_infantry_rifle_idle_animation", names["animations"])
        self.assertEqual(names["entities"], ["GER_infantry_weapon_rifle_left_entity", "GER_infantry_weapon_rifle_long_idle_entity", "GER_infantry_weapon_rifle_right_entity"])
        self.assertEqual(E.vanilla_names(dict(SPEC, nation="USA"))["entities"][0], "USA_infantry_weapon_rifle_left_entity")

    def test_missing_names_are_found_in_a_stand_in_game_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "gfx" / "models" / "units").mkdir(parents=True)
            (root / "gfx" / "entities").mkdir(parents=True)
            names = E.vanilla_names(SPEC)
            animations = names["animations"][:-1]
            (root / "gfx" / "models" / "units" / "animation.asset").write_text("".join(f'animation = {{\n\tname = "{n}"\n}}\n' for n in animations), encoding="utf-8")
            (root / "gfx" / "entities" / "units.asset").write_text("".join(f'entity = {{\n\tname = "{n}"\n}}\n' for n in names["entities"]), encoding="utf-8")
            self.assertEqual(E.missing_in_game(SPEC, root), [names["animations"][-1]])

    def test_files_are_written_from_a_json_spec(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec = Path(tmp) / "spec.json"
            spec.write_text(json.dumps(SPEC), encoding="utf-8")
            gfx, asset = E.write_files(spec, Path(tmp))
            self.assertTrue(gfx.read_text(encoding="utf-8").startswith("objectTypes = {\n\tpdxmesh = {"))
            self.assertTrue(gfx.read_text(encoding="utf-8").endswith("\t}\n}\n"))
            self.assertTrue(asset.read_text(encoding="utf-8").startswith("entity = {"))
            self.assertNotIn(b"\r", gfx.read_bytes() + asset.read_bytes())


class Validation(unittest.TestCase):
    def reject(self, **change):
        with self.assertRaises(E.SpecError):
            E.render(dict(SPEC, **change))

    def test_bad_specs_are_refused(self):
        self.reject(name="Bad Name")
        self.reject(mesh_file="../outside.mesh")
        self.reject(mesh_file="gfx/other/x.mesh")
        self.reject(nation="germany")
        self.reject(scale=0)
        self.reject(clips={"fly": "X_animation"})
        self.reject(clips={"idle": "bad name"})
        self.reject(states=["not a state"])
        self.reject(extra=1)


if __name__ == "__main__":
    unittest.main()
