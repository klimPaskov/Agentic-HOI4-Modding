"""wire_unit.py --use-for and --new-sub-unit: a wired unit is made usable from the game's own definitions."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import wire_unit
from lib import unit_complete as complete
from lib import unit_roster
from test_wire_unit import CLEAN_CHECKS, STEM, make_job, make_mod, write

GAME_UNITS = """sub_units = {

	light_armor = {
		abbreviation = "LTK"
		sprite = light_armor
		map_icon_category = armored
		group = armor
		# a comment with a brace }
		need = {
			light_tank_chassis = 60
		}
	}
}
"""
GAME_ICONS = """spriteTypes = {
	spriteType = { name = "GFX_unit_light_armor_icon_medium"	textureFile = "gfx/interface/counters/divisions_large/unit_light_tank_icon.dds" noOfFrames = 2 }
	spriteType = { name = "GFX_unit_light_armor_icon_medium_white"	textureFile = "gfx/interface/counters/divisions_small/onmap_unit_light_tank_icon.dds" noOfFrames = 2}
}
"""


GAME_ARTILLERY = """sub_units = {
	artillery_brigade = {
		sprite = "artillery"
		group = support
	}
}
"""
# Shaped like the game's plane_airframes.txt: the sprite sits on the archetype, a model inherits it through parent.
GAME_PLANES = """equipments = {
	medium_plane_airframe = {
		year = 1933
		is_archetype = yes
		sprite = medium_plane
		type = { medium_plane }
	}
	medium_plane_airframe_0 = {
		archetype = medium_plane_airframe
	}
	medium_plane_airframe_1 = {
		parent = medium_plane_airframe_0
		archetype = medium_plane_airframe
	}
	looped_airframe = {
		parent = looped_airframe
	}
}
"""


# Shaped like the game's units_artillery.asset: the sub-unit's entity is a frame that attaches the gun and the crew.
GAME_ARTILLERY_ENTITIES = """entity = {
	name = "artillery_gun_entity"
	pdxmesh = "unit_artillery_mesh"
}

entity = {
	name = "artillery_entity"
	pdxmesh = "frame_artillery_mesh"
	scale = 1
	attach = { name = artillery			artillery = "artillery_gun_entity" }
	attach = { name = infantry			infantry = "infantry_entity" }
}
"""


def make_game(root: Path) -> Path:
    game = root / "game"
    write(game / "gfx" / "entities" / "units_artillery.asset", GAME_ARTILLERY_ENTITIES)
    write(game / "common" / "units" / "light_armor.txt", GAME_UNITS)
    write(game / "common" / "units" / "artillery.txt", GAME_ARTILLERY)
    write(game / "common" / "units" / "equipment" / "plane_airframes.txt", GAME_PLANES)
    write(game / "interface" / "subuniticons.gfx", GAME_ICONS)
    return game


def run(job: Path, mod: Path, game: Path, *extra: str):
    out = io.StringIO()
    with mock.patch.object(wire_unit, "run_check_unit_files", return_value=CLEAN_CHECKS), mock.patch.object(
        wire_unit, "run_audit", return_value={"exit": 0, "findings": []}
    ), mock.patch.object(wire_unit, "game_dir", return_value=game), redirect_stdout(out):
        code = wire_unit.main([str(job), "--mod-root", str(mod), "--json", *extra])
    return code, json.loads(out.getvalue())


class Fixture(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.job = make_job(self.root)
        self.mod = make_mod(self.root, subunit=False, localisation=False)
        self.game = make_game(self.root)


class UseFor(Fixture):
    def test_the_model_goes_on_the_games_sub_unit_under_the_country_name(self) -> None:
        code, result = run(self.job, self.mod, self.game, "--use-for", "SEA", "--vanilla-sub-unit", "light_armor")
        self.assertEqual((code, result["verdict"]), (0, "PASS"), result["errors"])
        entities = (self.mod / "gfx/entities/ab_units.asset").read_text(encoding="utf-8")
        self.assertIn(f'name = "{STEM}_entity"', entities)
        self.assertIn('name = "SEA_light_armor_entity"', entities)
        self.assertIn(f"# wire_unit begin {STEM} entity_alias", entities)
        self.assertFalse((self.mod / "common" / "units").exists())  # nothing new: the game's sub-unit carries it
        self.assertEqual(result["subunit"]["entity"], "SEA_light_armor_entity")

    def test_a_rerun_changes_nothing(self) -> None:
        run(self.job, self.mod, self.game, "--use-for", "SEA", "--vanilla-sub-unit", "light_armor")
        before = (self.mod / "gfx/entities/ab_units.asset").read_bytes()
        run(self.job, self.mod, self.game, "--use-for", "SEA", "--vanilla-sub-unit", "light_armor")
        self.assertEqual(before, (self.mod / "gfx/entities/ab_units.asset").read_bytes())

    def test_existing_vehicle_variants_follow_the_new_frame_after_the_stock_file(self) -> None:
        write(self.game / "gfx/entities/units_vehicles.asset",
              'entity = { name = "SEA_artillery_entity" }\nentity = { name = "SEA_artillery_0_entity_snow" }\n')
        args = ("--use-for", "SEA", "--vanilla-sub-unit", "artillery_brigade")
        code, result = run(self.job, self.mod, self.game, *args)
        self.assertEqual(code, 0, result["errors"])
        path = self.mod / f"gfx/entities/zz_{STEM}.asset"
        raw = path.read_text(encoding="utf-8")
        self.assertIn('clone = "SEA_artillery_entity" name = "SEA_artillery_0_entity_snow"', raw)
        self.assertIn(f'artillery = "{STEM}_entity"', raw)
        self.assertIn('infantry = "infantry_entity"', raw)
        self.assertEqual(run(self.job, self.mod, self.game, *args)[0], 0)
        self.assertEqual(raw, path.read_text(encoding="utf-8"))

    def test_country_and_snow_crews_stay_with_the_new_gun(self) -> None:
        frames = []
        for weather in ("", "_snow"):
            frames.append(GAME_ARTILLERY_ENTITIES.split("\n\n")[1]
                          .replace('"artillery_entity"', f'"SEA_artillery_entity{weather}"')
                          .replace('"infantry_entity"', f'"SEA_infantry_entity{weather}"'))
        write(self.game / "gfx/entities/units_country.asset", "\n".join(frames))
        code, result = run(self.job, self.mod, self.game, "--use-for", "SEA", "--vanilla-sub-unit", "artillery_brigade")
        self.assertEqual(code, 0, result["errors"])
        roster = unit_roster.plan(STEM, "SEA", "artillery", self.game)
        roster.verify(self.mod)
        path = self.mod / "gfx/entities" / roster.filename
        raw = path.read_text(encoding="utf-8")
        self.assertEqual(raw.count(f'artillery = "{STEM}_entity"'), 2)
        self.assertIn('infantry = "SEA_infantry_entity"', raw)
        self.assertIn('infantry = "SEA_infantry_entity_snow"', raw)
        path.write_text(raw.replace("SEA_infantry_entity_snow", "infantry_entity"), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "SEA_infantry_entity_snow"):
            roster.verify(self.mod)

    def test_an_unknown_game_sub_unit_is_bad_input(self) -> None:
        out = io.StringIO()
        with mock.patch.object(wire_unit, "game_dir", return_value=self.game), redirect_stdout(out), mock.patch("sys.stderr", new=io.StringIO()):
            code = wire_unit.main([str(self.job), "--mod-root", str(self.mod), "--use-for", "SEA", "--vanilla-sub-unit", "heavy_armor"])
        self.assertEqual(code, 2)

    def test_a_gun_replaces_the_gun_in_a_copy_of_the_games_frame_and_the_crew_stays(self) -> None:
        # the sprite is quoted in the game's file (sprite = "artillery"), and artillery_entity is a frame with a crew
        code, result = run(self.job, self.mod, self.game, "--use-for", "SEA", "--vanilla-sub-unit", "artillery_brigade")
        self.assertEqual((code, result["verdict"]), (0, "PASS"), result["errors"])
        self.assertEqual(result["subunit"]["entity"], "SEA_artillery_entity")
        entities = (self.mod / "gfx/entities/ab_units.asset").read_text(encoding="utf-8")
        frame = entities[entities.index('name = "SEA_artillery_entity"') :]
        self.assertIn('pdxmesh = "frame_artillery_mesh"', frame)
        self.assertIn(f'artillery = "{STEM}_entity"', frame)
        self.assertIn('infantry = "infantry_entity"', frame)
        self.assertNotIn("artillery_gun_entity", entities)


class UseForEquipment(Fixture):
    """Planes: the game picks the model by the equipment's sprite, which a model inherits from its archetype."""

    def test_a_plane_goes_on_the_games_equipment_by_its_inherited_sprite(self) -> None:
        code, result = run(self.job, self.mod, self.game, "--use-for", "SEA", "--vanilla-equipment", "medium_plane_airframe_1")
        self.assertEqual((code, result["verdict"]), (0, "PASS"), result["errors"])
        self.assertEqual(result["subunit"]["entity"], "SEA_medium_plane_entity")
        self.assertEqual(result["subunit"]["of"], "equipment")
        self.assertIn('name = "SEA_medium_plane_entity"', (self.mod / "gfx/entities/ab_units.asset").read_text(encoding="utf-8"))

    def test_sub_unit_and_equipment_at_once_are_refused(self) -> None:
        with mock.patch.object(wire_unit, "game_dir", return_value=self.game), redirect_stdout(io.StringIO()), mock.patch("sys.stderr", new=io.StringIO()):
            code = wire_unit.main([str(self.job), "--mod-root", str(self.mod), "--use-for", "SEA", "--vanilla-sub-unit", "light_armor",
                                   "--vanilla-equipment", "medium_plane_airframe"])
        self.assertEqual(code, 2)

    def test_unknown_and_looping_equipment_are_refused(self) -> None:
        for equipment in ("jet_airframe", "looped_airframe"):
            with self.assertRaises(complete.CompleteError):
                complete.game_equipment_sprite(self.game, equipment)


class NewSubUnit(Fixture):
    def test_the_games_sub_unit_is_copied_with_the_new_id_and_sprite(self) -> None:
        code, result = run(self.job, self.mod, self.game, "--new-sub-unit", "sea_tank", "--template", "light_armor", "--unit-name", "Bronze Tank")
        self.assertEqual((code, result["verdict"]), (0, "PASS"), result["errors"])
        units = (self.mod / f"common/units/ab_{STEM}_units.txt").read_text(encoding="utf-8")
        self.assertTrue(units.startswith("sub_units = {"))
        self.assertIn("\tsea_tank = {", units)
        self.assertIn(f"sprite = {STEM}", units)
        self.assertIn("light_tank_chassis = 60", units)
        self.assertNotIn("light_armor = {", units)
        loc = (self.mod / f"localisation/english/ab_{STEM}_l_english.yml").read_bytes()
        self.assertTrue(loc.startswith(b"\xef\xbb\xbfl_english:"))
        self.assertIn(b'sea_tank:0 "Bronze Tank"', loc)
        self.assertIn(b"sea_tank_desc:0", loc)
        icons = (self.mod / f"interface/ab_{STEM}_subuniticons.gfx").read_text(encoding="utf-8")
        self.assertIn(f'name = "GFX_unit_{STEM}_icon_medium" textureFile = "gfx/interface/counters/divisions_large/unit_light_tank_icon.dds"', icons)
        self.assertIn(f'name = "GFX_unit_{STEM}_icon_medium_white"', icons)
        self.assertEqual({row["status"] for row in result["counters"]}, {"game art"})
        self.assertEqual(result["texticons"][0]["token"], "GFX_unit_sea_tank_icon_small")

    def test_a_name_is_required(self) -> None:
        with self.assertRaises(complete.CompleteError):
            complete.localisation_file("sea_tank", " ", "")

    def test_both_ways_at_once_are_refused(self) -> None:
        with mock.patch.object(wire_unit, "game_dir", return_value=self.game), redirect_stdout(io.StringIO()), mock.patch("sys.stderr", new=io.StringIO()):
            code = wire_unit.main([str(self.job), "--mod-root", str(self.mod), "--use-for", "SEA", "--vanilla-sub-unit", "light_armor",
                                   "--new-sub-unit", "x", "--template", "light_armor", "--unit-name", "X"])
        self.assertEqual(code, 2)


class WithoutEither(Fixture):
    def test_the_fail_names_both_ways(self) -> None:
        code, result = run(self.job, self.mod, self.game)
        self.assertEqual(code, 1)
        self.assertTrue(any("--use-for" in line and "--new-sub-unit" in line for line in result["errors"]))


class CheckUnitFilesSeesTheCountryName(unittest.TestCase):
    def test_a_country_or_culture_entity_counts_as_shown(self) -> None:
        import check_unit_files

        self.assertTrue(check_unit_files.sprite_shows({"SEA_light_armor_entity"}, {"light_armor_entity"}))
        self.assertTrue(check_unit_files.sprite_shows({"commonwealth_gfx_light_armor_entity"}, {"light_armor_entity"}))
        self.assertTrue(check_unit_files.sprite_shows({"light_armor_entity"}, {"light_armor_entity"}))
        self.assertFalse(check_unit_files.sprite_shows({"sea_tank_entity"}, {"light_armor_entity"}))
        self.assertFalse(check_unit_files.sprite_shows({"_light_armor_entity"}, {"light_armor_entity"}))


if __name__ == "__main__":
    unittest.main()
