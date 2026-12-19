"""The rule-posed weapon blow (lib/tripo_weapon_strike.py), the strike sheet (lib/strike_sheet.py) and the 3D benchmark's compare and report
(tripo/benchmark_3d.py), on the synthetic biped of test_tripo_pose_upper with a weapon in its right hand. No Blender."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))
sys.path.insert(0, str(PIPELINE / "tests"))
sys.path.insert(0, str(PIPELINE / "tripo"))

import benchmark_3d as B
import test_deformation_checks as TD
from lib import pdx_deform, strike_path, strike_sheet, tripo_weapon_strike as W
from test_tripo_pose_upper import BONES, NAMES, Biped

WEAPON = NAMES.index("Weapon")


def axe_points(head_at_far_end: bool = True):
    """A haft from the hand (x 0.45) out to x 0.85 along +x, a wide blade at one end. Returns the points and the index of the blade's far
    corner."""

    haft = [(0.45 + 0.04 * step, 0.88 + dy, dz) for step in range(11) for dy, dz in ((0.01, 0.0), (-0.01, 0.0), (0.0, 0.01), (0.0, -0.01))]
    blade_x = 0.82 if head_at_far_end else 0.47
    blade = [(blade_x + dx, 0.88 + dy, 0.0) for dx in (-0.03, 0.0, 0.03) for dy in (-0.08, -0.04, 0.04, 0.08)]
    return haft + blade


class Schedule(unittest.TestCase):
    def test_a_clip_starts_and_ends_on_the_stance_and_strikes_once_per_cycle(self) -> None:
        plan = W.schedule(78, 30.0)
        self.assertEqual(plan[0], ("stance", "stance", 0.0))
        self.assertEqual(plan[-1], ("stance", "stance", 0.0))
        strikes = [name for name, _first, _last in W.phase_spans(78, 30.0) if name == "strike"]
        self.assertEqual(len(strikes), 1)
        self.assertEqual(len([n for n, _f, _l in W.phase_spans(120, 30.0) if n == "strike"]), 2)

    def test_the_phases_run_in_order_without_overlap(self) -> None:
        spans = W.phase_spans(60, 30.0)
        self.assertEqual([name for name, _f, _l in spans], [phase[0] for phase in W.PHASES])
        for (_a, _f1, last), (_b, first, _l2) in zip(spans, spans[1:]):
            self.assertLessEqual(last, first)

    def test_the_strike_is_the_shortest_phase_and_eases_in(self) -> None:
        spans = {name: last - first + 1 for name, first, last in W.phase_spans(60, 30.0)}
        for slower in ("wind_up", "follow", "recover"):
            self.assertLess(spans["strike"], spans[slower], slower)
        self.assertLessEqual(spans["strike"], spans["impact"])
        self.assertLess(W._ease(0.5, "in"), W._ease(0.5, "smooth"))

    def test_a_short_clip_scales_the_blow_down_to_fit(self) -> None:
        spans = W.phase_spans(30, 30.0)
        self.assertLess(spans[-1][2], 30)

    def test_every_style_has_both_key_poses(self) -> None:
        for style, keys in W.STYLES.items():
            for key in ("wind", "impact"):
                self.assertEqual(set(keys[key]), {"upper", "fore", "head", "lean", "turn", "off"}, f"{style} {key}")


class ArmedBiped(Biped):
    """The biped with an axe on its Weapon bone instead of a tetrahedron."""

    head_at_far_end = True

    def setUp(self) -> None:
        super().setUp()
        positions, triangles, owner = [], [], []
        for index, (_name, _parent, (x, y, z)) in enumerate(BONES):
            points, tris = TD.tetrahedron((x, y, z), 0.05) if index != WEAPON else (axe_points(self.head_at_far_end), [])
            if index == WEAPON:
                tris = [(i, i + 1, i + 2) for i in range(0, len(points) - 2, 3)]
            triangles += [tuple(len(positions) + i for i in tri) for tri in tris]
            positions += points
            owner += [index] * len(points)
        TD.write_mesh(self.mesh_path, positions, triangles, owner)
        self.mesh = pdx_deform.load_mesh(self.mesh_path)


class WeaponHead(ArmedBiped):
    def test_the_weapon_and_its_hand_are_found(self) -> None:
        self.assertEqual(W.weapon_bone(self.mesh), ("Weapon", "RightHand"))

    def test_the_head_is_the_wide_end_away_from_the_hand(self) -> None:
        head = W.weapon_head(self.mesh, "Weapon")
        self.assertGreater(self.mesh.positions[head][0], 0.75)


class WeaponHeadNearTheHand(ArmedBiped):
    head_at_far_end = False

    def test_a_weapon_held_near_its_head_leads_with_the_head_not_the_far_butt(self) -> None:
        head = W.weapon_head(self.mesh, "Weapon")
        self.assertLess(self.mesh.positions[head][0], 0.55)


class Blow(ArmedBiped):
    def still(self, frame: int):
        return {}

    def test_a_chop_strikes_toward_the_front_fast_and_stops(self) -> None:
        attack = self.clip("attack", 72, self.still)
        idle = self.clip("idle", 72, self.still)
        out = self.folder / "unit_attack_chop.anim"
        front = strike_path.unit_front(self.mesh)
        record = W.strike_attack(self.mesh_path, attack, front, "chop", idle, out_path=out)
        self.assertTrue(record["changed"], record)
        self.assertLessEqual(record["fastest_turn"]["degrees"], record["fastest_turn"]["limit"])
        numbers = W.measure(self.mesh_path, out)["tip"]["RightHand:head"]
        self.assertGreater(numbers["toward"], 0.3, numbers)
        self.assertGreater(numbers["stop"], 0.5, numbers)
        anim = pdx_deform.load_anim(out)
        rest = pdx_deform.load_anim(attack)
        for name in ("RightArm", "RightForeArm"):
            self.assertTrue(np.allclose(anim.channels[name]["q"][0], rest.channels[name]["q"][0], atol=1e-4), name)

    def test_no_bone_snaps_between_two_frames(self) -> None:
        """The keys are solved on scratch frames of the clip. A scratch frame left posed got its torso lean twice and snapped about 30
        degrees in one frame on a total conversion mod's goblin."""

        from lib import tripo_pose

        attack = self.clip("attack", 72, self.still)
        out = self.folder / "unit_attack_chop.anim"
        W.strike_attack(self.mesh_path, attack, strike_path.unit_front(self.mesh), "chop", self.clip("idle", 72, self.still), out_path=out)
        rotations, _positions = tripo_pose._world_rotations(self.mesh, pdx_deform.load_anim(out))
        for name in ("Spine", "Spine02", "neck", "Head"):  # the torso never moves fast in a blow, unlike the striking arm
            bone = NAMES.index(name)
            parent = BONES[bone][1]
            local = np.einsum("fji,fjk->fik", rotations[:, parent], rotations[:, bone])
            step = np.einsum("fji,fjk->fik", local[:-1], local[1:])
            degrees = np.degrees(np.arccos(np.clip((np.trace(step, axis1=1, axis2=2) - 1) / 2, -1, 1)))
            self.assertLess(float(degrees.max()), 20.0, f"{name} turns {degrees.max():.1f} degrees at frame {int(degrees.argmax())}")

    def test_the_torso_turns_into_the_blow_smoothly(self) -> None:
        """The torso keyed with the four-frame stroke threw the upper body round 46 degrees in four frames (17.8 a frame), which read as a
        cut to a profile view at game size (a total conversion mod's goblin, 2026-12-04). Smoothed, it turned 3.9 a frame."""

        from lib import tripo_pose

        attack = self.clip("attack", 72, self.still)
        out = self.folder / "unit_attack_chop.anim"
        W.strike_attack(self.mesh_path, attack, strike_path.unit_front(self.mesh), "chop", self.clip("idle", 72, self.still), out_path=out)
        rotations, _positions = tripo_pose._world_rotations(self.mesh, pdx_deform.load_anim(out))
        chest = rotations[:, NAMES.index("Spine02")]
        step = np.einsum("fji,fjk->fik", chest[:-1], chest[1:])
        degrees = np.degrees(np.arccos(np.clip((np.trace(step, axis1=1, axis2=2) - 1) / 2, -1, 1)))
        self.assertLess(float(degrees.max()), 8.0, f"the chest turns {degrees.max():.1f} degrees at frame {int(degrees.argmax())}")

    def test_an_unknown_style_is_refused(self) -> None:
        attack = self.clip("attack", 40, self.still)
        with self.assertRaises((KeyError, ValueError)):
            W.strike_attack(self.mesh_path, attack, np.array([0.0, 0.0, 1.0]), "pirouette", out_path=self.folder / "x.anim")

    def test_the_sheet_draws_a_png_with_its_key_frames(self) -> None:
        attack = self.clip("attack", 72, self.still)
        out = self.folder / "unit_attack_chop.anim"
        W.strike_attack(self.mesh_path, attack, strike_path.unit_front(self.mesh), "chop", self.clip("idle", 72, self.still), out_path=out)
        drawn = strike_sheet.render_sheet(self.mesh_path, out, self.folder / "sheet.png", title="test")
        self.assertTrue((self.folder / "sheet.png").is_file())
        self.assertEqual(drawn["end"], "RightHand:head")
        frames = drawn["keys"]
        self.assertLess(frames["wind_up"], frames["stroke"])
        self.assertLess(frames["stroke"], frames["impact"])


class WeaponRead(ArmedBiped):
    """The benchmark's weapon scores (`benchmark_3d.weapon_read`) on the synthetic axe."""

    def read(self, kind: str = "one_hand_blade", posed: bool = True) -> dict:
        attack = self.clip("attack", 72, lambda frame: {})
        if posed:
            made = self.clip("made_attack", 72, lambda frame: {})
            W.strike_attack(self.mesh_path, made, strike_path.unit_front(self.mesh), "chop", self.clip("idle", 72, lambda frame: {}),
                            out_path=attack)
        anims = {"unit_attack": pdx_deform.load_anim(attack)}
        return B.weapon_read(self.mesh, anims, "unit", "Weapon", kind)

    def test_an_axe_held_by_its_haft_is_the_right_way_round(self) -> None:
        read = self.read()
        self.assertTrue(read["right_way"]["pass"], read["right_way"])
        self.assertLess(read["right_way"]["palm_to_butt"], read["right_way"]["palm_to_end"])

    def test_every_score_is_reported_with_a_pass(self) -> None:
        read = self.read()
        for score in ("grip", "right_way", "toward", "inside"):
            self.assertIn("pass", read[score], score)

    def test_a_posed_chop_reads_toward_the_target_and_a_still_attack_does_not(self) -> None:
        posed = self.read()["toward"]
        self.assertGreater(posed["toward"], 0.5, posed)  # the whole bar (ATTACK_READ) is tuned on the baseline, so only direction and stop here
        self.assertGreater(posed["stop"], 0.5, posed)
        still = self.read(posed=False)["toward"]
        self.assertFalse(still["pass"], still)

    def test_a_missing_weapon_bone_is_reported(self) -> None:
        read = B.weapon_read(self.mesh, {}, "unit", "Sword", "one_hand_blade")
        self.assertIn("missing", read)


class WeaponReadHeldByTheHead(ArmedBiped):
    head_at_far_end = False

    def test_an_axe_held_by_its_head_is_the_wrong_way_round(self) -> None:
        anims = {"unit_attack": pdx_deform.load_anim(self.clip("attack", 40, lambda frame: {}))}
        read = B.weapon_read(self.mesh, anims, "unit", "Weapon", "one_hand_blade")
        self.assertFalse(read["right_way"]["pass"], read["right_way"])

    def test_a_gun_leads_with_the_end_farthest_from_the_palm_not_the_wider_stock(self) -> None:
        anims = {"unit_attack": pdx_deform.load_anim(self.clip("attack", 40, lambda frame: {}))}
        read = B.weapon_read(self.mesh, anims, "unit", "Weapon", "gun")
        self.assertTrue(read["right_way"]["pass"], read["right_way"])


class Benchmark(unittest.TestCase):
    rows = [{"name": "a", "kind": "armed_humanoid", "verdict": "fail", "expect": "fail", "agrees": True, "why": ["attack does not read"]},
            {"name": "b", "kind": "building", "verdict": "pass", "expect": "fail", "agrees": False, "why": []}]

    def test_compare_lists_fixed_and_new_reasons_and_verdict_changes(self) -> None:
        now = [dict(self.rows[0], verdict="pass", why=[]), dict(self.rows[1], why=["UNIT-X x1"], verdict="fail")]
        lines = B.compare(now, self.rows)
        self.assertIn("a: fail -> pass", lines)
        self.assertIn("a: fixed attack does not read", lines)
        self.assertIn("b: new UNIT-X x1", lines)
        self.assertEqual(B.compare(self.rows, self.rows), [])

    def test_report_counts_agreement_and_says_when_nothing_changed(self) -> None:
        text = B.report(self.rows, [])
        self.assertIn("Agreement with the recorded verdicts: 1 of 2.", text)
        self.assertIn("- no change", text)

    def test_a_missing_unit_folder_is_reported_not_raised(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            row = B.run_case({"name": "gone", "kind": "building", "folder": str(Path(temp) / "nowhere"), "stem": "x"})
        self.assertEqual(row["verdict"], "missing")

    def test_the_example_manifest_names_only_known_kinds(self) -> None:
        import json

        manifest = json.loads((PIPELINE / "config" / "benchmark_3d.example.json").read_text(encoding="utf-8"))
        self.assertTrue(manifest["cases"])
        for case in manifest["cases"]:
            self.assertIn(case["kind"], B.KINDS)
            if "weapon" in case:
                self.assertIn(case["weapon"], B.WEAPON_KINDS)


if __name__ == "__main__":
    unittest.main()
