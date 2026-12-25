"""Public one-command examples, local staging and safe installation into a mod."""

from __future__ import annotations

import contextlib
import io
import re
import shlex
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

PIPE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPE))

import unit
from lib import unit_output, unit_roster


class Launcher(unittest.TestCase):
    def test_tutorial_commands_reach_their_builders(self):
        guide = (PIPE.parents[1] / "docs/3d-military-units.md").read_text(encoding="utf-8")
        examples = re.findall(r"^py -3.13 -B \.tools/3d_pipeline/unit.py (.+)$", guide, re.M)
        kinds = set()
        for line in examples:
            args = unit.arguments(shlex.split(line))
            route = unit.command(args)
            kinds.add(args.kind)
            if args.model.startswith(".tools/"):
                self.assertTrue((PIPE.parents[1] / args.model).is_file())
            if args.kind in unit.PEOPLE:
                self.assertEqual(route[3:6], [args.model, args.name, args.weapon])
                self.assertEqual(Path(route[2]).name, "soldier.py" if args.kind == "rifleman" else "cavalry.py")
            else:
                self.assertEqual(route[3:6], [args.kind, args.model, args.name])
                self.assertEqual(Path(route[2]).name, "rigid.py")
            self.assertIn(f"--work={args.work}", route)
        self.assertEqual(kinds, set(unit.KINDS))

    def test_paths_with_spaces_and_negative_axes_reach_the_backend_intact(self):
        args = unit.arguments(["plane", "air force/bomber.glb", "bomber", "--work", "model checks", "--front=-x", "--videos"])
        route = unit.command(args)
        self.assertEqual(route[4], "air force/bomber.glb")
        self.assertIn("--work=model checks", route)
        self.assertIn("--front=-x", route)
        self.assertIn("--videos", route)

    def test_an_incomplete_install_reports_the_missing_option(self):
        with contextlib.redirect_stderr(io.StringIO()) as error, self.assertRaises(SystemExit):
            unit.arguments(["tank", "a.glb", "armor", "--work", "work", "--mod", "my mod"])
        self.assertIn("--country", error.getvalue())

    def test_a_build_below_the_mod_stops_before_writing(self):
        with contextlib.redirect_stderr(io.StringIO()) as error, self.assertRaises(SystemExit):
            unit.arguments(["tank", "a.glb", "armor", "--work", "mod/work", "--country", "FRA", "--mod", "mod"])
        self.assertIn("outside the mod", error.getvalue())


class CountryModels(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.game = Path(temp.name) / "game"
        self.entities = self.game / "gfx/entities"
        self.entities.mkdir(parents=True)
        (self.entities / "infantry.gfx").write_text('objectTypes = { pdxmesh = { name = "recruit_mesh" } }', encoding="utf-8")
        (self.entities / "units_infantry.asset").write_text(
            'entity = { name = "infantry_entity" }\n'
            'entity = { name = "FRA_infantry_entity" }\n'
            'entity = { clone = "infantry_entity" name = "FRA_infantry_2_entity" }\n'
            'entity = { name = "FRA_infantry_rider_entity" }\n'
            '# entity = { name = "FRA_infantry_3_entity" }\n'
            'entity = { name = "FRA_infantry_weapon_rifle_left_entity" }\n', encoding="utf-8")

    def test_clone_inherits_gun_and_nearest_crew_across_registries(self):
        (self.entities / "a_country.asset").write_text(
            'entity = { name = "ABC_artillery_entity" clone = "shared" }\n'
            'entity = { name = "ABC_artillery_entity_snow" clone = "ABC_artillery_entity" '
            'attach = { name = "infantry" infantry = "winter_crew" } }\n'
            'entity = { name = "ABC_artillery_alt_0_entity" clone = "loop" }\n'
            'entity = { name = "loop" clone = "ABC_artillery_alt_0_entity" }\n'
            'entity = { name = "ABC_cavalry_entity" clone = "shared" }\n', encoding="utf-8")
        (self.entities / "z_base.asset").write_text(
            'entity = { name = "shared" clone = "base" }\n'
            'entity = { name = "base" attach = { name = "artillery" artillery = "gun" } '
            'attach = { name = "infantry" infantry = "gunner" } }\n', encoding="utf-8")
        guns = unit_roster.plan("field_gun", "ABC", "artillery", self.game)
        self.assertEqual(guns.crews, {"ABC_artillery_entity": "gunner", "ABC_artillery_entity_snow": "winter_crew"})
        self.assertFalse(unit_roster.plan("horse", "ABC", "cavalry", self.game).crews)

    def test_reserved_names_stop_even_when_staging_outside_a_mod(self):
        for name in ("infantry", "recruit", "fra_infantry"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "Try fra_infantry_01"):
                unit_roster.plan(name, "FRA", "infantry", self.game)
        without_game = unit_roster.plan("sentry", "FRA", "infantry", None)
        self.assertIn("Only the base", without_game.report())
        self.assertEqual(without_game.aliases, ("FRA_infantry_entity",))

    def test_variant_clones_follow_installed_levels_and_weather_but_not_attachments(self):
        dlc = self.game / "dlc/extra/gfx/entities"
        dlc.mkdir(parents=True)
        (dlc / "extra.asset").write_text(
            'entity = { name = "FRA_infantry_2_alt_0_entity_snow" }\n'
            'entity = { name = "GER_infantry_entity_desert" }\n', encoding="utf-8")
        r = unit_roster.plan("sentry", "FRA", "infantry", self.game)
        self.assertEqual(set(r.aliases), {"FRA_infantry_entity", "FRA_infantry_2_entity", "FRA_infantry_2_alt_0_entity_snow"})
        self.assertGreater(r.filename, "units_infantry.asset")
        with self.assertRaisesRegex(ValueError, "sort after"):
            r.check_order("sentry.asset")
        mod = self.game.parent / "mod"
        (mod / "gfx/entities").mkdir(parents=True)
        (mod / "descriptor.mod").touch()
        main = 'entity = { name = "sentry_entity" }\nentity = { name = "FRA_infantry_entity" }'
        path = mod / "gfx/entities" / r.filename
        path.write_text(r.variants(main), encoding="utf-8")
        r.verify(mod)
        with self.assertRaisesRegex(ValueError, "already defines"):
            unit_roster.plan("other", "FRA", "infantry", self.game, mod=mod)
        path.write_text(main, encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "missing FRA_infantry_2"):
            r.verify(mod)


class Install(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.mod = Path(temp.name) / "new mod"
        self.src = Path(temp.name) / "for_mod"
        self.mod.mkdir()
        (self.mod / "descriptor.mod").write_text('name = "test"', encoding="utf-8")
        (self.src / "gfx/entities").mkdir(parents=True)
        (self.src / "gfx/entities/guard.asset").write_text(
            'entity = { state = { name = "idle" } name = "ABC_infantry_entity" }', encoding="utf-8")
        (self.src / "gfx/guard.mesh").write_bytes(b"mesh")
        (self.src / "CREDITS.md").write_text("credit", encoding="utf-8")
        (self.src / "private.log").write_text("working notes", encoding="utf-8")

    def test_install_ignores_references_and_retains_credits(self):
        (self.mod / "gfx").mkdir()
        other = self.mod / "gfx/old.asset"
        other.write_text('entity = { name = "other" clone = "ABC_infantry_entity" }\n'
                         '# entity = { name = "guard_entity" }', encoding="utf-8")
        unit_output.install(self.src, self.mod, "guard")
        self.assertEqual((self.mod / "gfx/guard.mesh").read_bytes(), b"mesh")
        self.assertTrue((self.mod / "docs/CREDITS-guard.md").is_file())
        self.assertFalse((self.mod / "private.log").exists())
        with self.assertRaisesRegex(ValueError, "already defines"):
            unit_output.check_destination(self.mod, "reservist", ["abc_infantry_entity"])

    def test_copy_failure_removes_only_the_new_files(self):
        with patch.object(unit_output.shutil, "copyfileobj", side_effect=[None, OSError("disk full")]):
            with self.assertRaisesRegex(ValueError, "disk full"):
                unit_output.install(self.src, self.mod, "guard")
        self.assertEqual([p.name for p in self.mod.rglob("*") if p.is_file()], ["descriptor.mod"])
        self.assertFalse((self.mod / ".unit-install").exists())


if __name__ == "__main__":
    unittest.main()
