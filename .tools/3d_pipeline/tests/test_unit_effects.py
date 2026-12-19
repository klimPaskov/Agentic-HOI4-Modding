"""The effects layer (lib/unit_effects.py, tripo/effects_stage.py, config/effects.json): fit, locators, frames, checks, particle copies and
entity events. A synthetic winged biped that faces +z (its toes point there), and the committed survey of vanilla. No Blender, no game."""

from __future__ import annotations

import hashlib
import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))
sys.path.insert(0, str(PIPELINE / "tests"))

import test_deformation_checks as TD
from lib import pdx_deform, unit_effects as E, unit_wiring as W
from lib.pdx_binary import read
from lib.pdx_write import write
from test_tripo_chain_lift import WingedBiped, local
from test_tripo_pose_upper import turn

FIRE = {"profiles": ["hand_mouth_fire"], "setting": ["fire_creature"]}
EYES = {"profiles": ["eye_glow"], "setting": ["magic"]}


class Config(unittest.TestCase):
    def test_the_shipped_profiles_agree_with_themselves_and_with_vanilla(self) -> None:
        self.assertEqual(E.check_config(), [])

    def test_every_preset_effect_is_a_profile(self) -> None:
        presets = json.loads((PIPELINE / "config" / "tripo_presets.json").read_text(encoding="utf-8"))["presets"]
        profiles = E.load()["profiles"]
        for name, preset in presets.items():
            for profile in preset.get("effects", []):
                self.assertIn(profile, profiles, f"preset {name}")

    def test_the_survey_measured_seconds(self) -> None:
        """An event's time is the clip's seconds: each destroyed landmark that fires after its start does so within 0.3 s of the frame its
        clip hides a part (frames would put the explosion at frame 2 of a 6 s collapse)."""

        rows = [row for row in E.load_vanilla()["time_unit"] if row["first_event_time"] > 0.5]
        self.assertGreaterEqual(len(rows), 5)
        for row in rows:
            self.assertLessEqual(abs(row["hide_seconds"] - row["first_event_time"]), 0.3, row["entity"])

    def test_a_vanilla_particle_is_fired_as_it_is(self) -> None:
        data = E.load()
        data["particles"]["tank_cannon_flash"]["colour"] = [1, 2, 3]
        self.assertTrue(any("fired as it is" in p for p in E.check_config(data)))


class FireGap(unittest.TestCase):
    def test_a_fire_creature_without_effects_is_stopped_before_its_approval_videos(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            entry = {"asset_brief": "A dragon that breathes fire.", "runtime_stem": "mod_dragon"}
            self.assertIn("effects_stage.py", E.fire_gap(entry, folder, "mod_dragon") or "")
            self.assertIsNone(E.fire_gap({**entry, "no_fire_effects": "an ice dragon"}, folder, "mod_dragon"))
            self.assertIsNone(E.fire_gap({"asset_brief": "A medieval cog."}, folder, "mod_cog"))
            (folder / "mod_dragon_effects.json").write_text("{}", encoding="utf-8")
            self.assertIsNone(E.fire_gap(entry, folder, "mod_dragon"))


class Fit(unittest.TestCase):
    def test_a_world_without_gunpowder_never_gets_a_muzzle_flash(self) -> None:
        problems = E.fit_problems(["tank_cannon"], ["magic"], E.load())
        self.assertTrue(problems and "gunpowder" in problems[0])

    def test_the_preset_bounds_the_profiles(self) -> None:
        problems = E.fit_problems(["fire_breath"], ["fire_creature"], E.load(), allowed=["spell_cast"])
        self.assertTrue(any("not one the preset lists" in p for p in problems))

    def test_a_setting_may_be_a_mapping(self) -> None:
        self.assertEqual(E.setting_tags({"gunpowder": False, "magic": True}), ["magic"])


class Biped(WingedBiped):
    def strike(self, peak: int = 12, frames: int = 30, hold: bool = False) -> Path:
        """The right arm swings from out to the side to straight forward (+z) by `peak` and back, or stays there with `hold`."""

        def pose(frame: int):
            share = 1.0 if hold and frame >= peak else max(0.0, 1.0 - abs(frame - peak) / peak)
            return {"RightArm": (local("RightArm"), turn("y", -90.0 * share))}

        path = self.folder / "unit_attack.anim"
        TD.write_anim(path, frames, pose)
        return path

    def test_a_fire_locator_goes_on_the_hand_tip_and_fires_at_the_strike(self) -> None:
        self.strike(peak=12, hold=True)
        plan = E.make_plan(self.folder, "unit", FIRE)
        hand = next(l for l in plan["locators"] if l["name"] == "fire_hand_r")
        self.assertEqual(hand["bone"], "RightHand")
        self.assertGreater(hand["rest"][0], 0.45, "past the hand's joint, toward the fingers")
        event = next(e for e in plan["events"] if e["node"] == "fire_hand_r")
        self.assertEqual(event["frame"], 12)
        self.assertAlmostEqual(event["time"], 0.4)
        props = E.mesh_locators(read(self.mesh_path))["fire_hand_r"]
        self.assertEqual(props["pa"], ["RightHand"])
        self.assertEqual(E.findings(self.folder, "unit", plan), [])

    def test_a_fire_locator_is_aimed_over_its_burst_and_an_unaimed_one_is_found(self) -> None:
        # A particle's velocity_pitch 90 sends it along the locator's +Y. An identity locator sent the fire up the arm or the neck, a
        # locator aimed at the rest pose sent a slam's fire into the ground, and one aimed on the first frame of a swinging hand sent the
        # rest of the burst there.
        clip = self.strike(peak=12, hold=True)
        plan = E.make_plan(self.folder, "unit", FIRE)
        props = E.mesh_locators(read(self.mesh_path))["fire_hand_r"]
        anim = E.pdx_deform.load_anim(clip)
        matrices = E.pdx_deform.skinning_matrices(self.mesh, anim)
        seconds = max(e["duration_s"] for e in plan["events"] if e["node"] == "fire_hand_r" and e["standin"] == "fire")
        frames = E.burst_frames(len(matrices), 12, seconds, anim.fps or E.FPS)
        self.assertGreater(len(frames), 1)
        axis = E.quaternion_axis_y(self.mesh, props["pa"][0], props["q"])
        wanted = sum(E.bone_turn(self.mesh, matrices, props["pa"][0], f).T @ E.front(self.mesh) for f in frames)
        self.assertGreater(float(axis @ (wanted / np.linalg.norm(wanted))), 0.999)
        self.assertNotIn("EFFECT-AIM", [f["rule"] for f in E.findings(self.folder, "unit", plan)])
        root = read(self.mesh_path)
        for node in root.child("locator").children:
            if node.name == "fire_hand_r":
                node.properties["q"] = [0.0, 0.0, 0.0, 1.0]
        write(self.mesh_path, root)
        self.assertIn("EFFECT-AIM", [f["rule"] for f in E.findings(self.folder, "unit", plan)])

    def test_a_burst_that_starts_mid_swing_is_found_with_the_steady_frame(self) -> None:
        # Particles keep the direction they left in: a hand still swinging as the burst starts drew rings of fire.
        self.strike(peak=12, hold=True)
        plan = E.make_plan(self.folder, "unit", {**FIRE, "frames": {"fire_hand_r": 0}})
        found = [f for f in E.findings(self.folder, "unit", plan) if f["rule"] == "EFFECT-SWEEP"]
        self.assertEqual(len(found), 1, found)
        steady = int(found[0]["message"].split("steady from frame ")[1].split(":")[0])
        self.assertTrue(0 < steady <= 12, steady)
        plan = E.make_plan(self.folder, "unit", {**FIRE, "frames": {"fire_hand_r": 12}})
        self.assertNotIn("EFFECT-SWEEP", [f["rule"] for f in E.findings(self.folder, "unit", plan)])

    def test_a_fire_burst_stops_before_its_clip_does(self) -> None:
        self.strike(peak=12, frames=45, hold=True)  # 1.5 s, the strike at 0.4 s: 0.65 s are left before the puffs' tail
        plan = E.make_plan(self.folder, "unit", FIRE)
        durations = {e["duration_s"] for e in plan["events"] if e["standin"] == "fire"}
        self.assertEqual(len(durations), 1, durations)
        self.assertAlmostEqual(durations.pop(), 1.5 - 0.4 - E.FIRE_TAIL_S, places=2)

    def test_a_burst_ends_with_the_clip(self) -> None:
        self.assertEqual([8, 9], E.burst_frames(10, 8, 5.0, 30.0))
        self.assertEqual([3], E.burst_frames(10, 3, 0.0, 30.0))

    def test_the_front_comes_from_the_toes(self) -> None:
        self.assertGreater(float(E.front(self.mesh)[2]), 0.9)

    def test_a_new_clip_makes_the_plan_stale(self) -> None:
        self.strike(peak=12)
        plan = E.make_plan(self.folder, "unit", FIRE)
        self.strike(peak=20)
        rules = {f["rule"] for f in E.findings(self.folder, "unit", plan)}
        self.assertIn("EFFECT-FRAME", rules)

    def test_a_locator_on_the_wrong_bone_is_found(self) -> None:
        self.strike()
        plan = E.make_plan(self.folder, "unit", FIRE)
        root = read(self.mesh_path)
        hand = next(l for l in plan["locators"] if l["name"] == "fire_hand_r")
        hips = E.bind_world(self.mesh)[self.mesh.bones.index("Hips")][:3, 3]
        for node in root.child("locator").children:
            if node.name == "fire_hand_r":  # the same place at rest, but hung from the hips
                node.properties["pa"] = ["Hips"]
                node.properties["p"] = [float(v) for v in np.asarray(hand["rest"]) - hips]
        write(self.mesh_path, root)
        rules = [f["rule"] for f in E.findings(self.folder, "unit", plan)]
        self.assertIn("EFFECT-LOCATOR", rules)
        self.assertIn("EFFECT-ON-PART", rules, "a locator on the hips stays behind while the hand swings away")

    def test_a_job_outside_its_world_is_refused_before_anything_is_written(self) -> None:
        self.strike()
        before = self.mesh_path.read_bytes()
        with self.assertRaises(E.EffectsError):
            E.make_plan(self.folder, "unit", {"profiles": ["tank_cannon"], "setting": ["magic"]})
        self.assertEqual(self.mesh_path.read_bytes(), before)

    def test_recoil_is_the_first_frame_the_gun_moves_back(self) -> None:
        def pose(frame: int):
            back = 0.0 if frame < 7 else 0.05 * (1.0 - (frame - 7) / 23.0)
            hand = local("RightHand")
            return {"RightHand": ((hand[0] - back, hand[1], hand[2]), (0.0, 0.0, 0.0, 1.0))}

        TD.write_anim(self.folder / "unit_attack.anim", 30, pose)
        anim = pdx_deform.load_anim(self.folder / "unit_attack.anim")
        frame, how = E.measure_frame("recoil", self.mesh, anim, "RightHand", np.array([0.5, 0.88, 0.0]))
        self.assertEqual(frame, 7)
        self.assertEqual(how["bone"], "RightHand")


class Glow(WingedBiped):
    def clips(self) -> None:
        for role in ("idle", "move", "attack", "death"):
            TD.write_anim(self.folder / f"unit_{role}.anim", 10, lambda frame: {})

    def test_the_eyes_sit_side_by_side_inside_the_head_and_glow_in_every_state_but_death(self) -> None:
        self.clips()
        plan = E.make_plan(self.folder, "unit", EYES)
        eyes = {l["name"]: l for l in plan["locators"]}
        left, right = eyes["glow_eye_l"], eyes["glow_eye_r"]
        self.assertEqual((left["bone"], right["bone"]), ("Head", "Head"))
        self.assertLess(left["rest"][0], right["rest"][0], "the rig's left hand is at -x on this biped, and so is its left eye")
        head = self.mesh.positions[E.region(self.mesh, "Head")]
        self.assertLess(left["rest"][2], float(head[:, 2].max()), "pushed back from the head's front, into the hood")
        roles = {e["role"] for e in plan["events"]}
        self.assertEqual(roles, {"idle", "move", "attack", "defend", "support_attack"}, "no retreat clip, so no retreat, and never death")
        self.assertTrue(all(e["loop"] and e["frame"] == 0 for e in plan["events"]))
        self.assertEqual(E.findings(self.folder, "unit", plan), [])

    def test_a_wing_tip_is_found_on_its_side(self) -> None:
        self.clips()
        plan = E.make_plan(self.folder, "unit", {"profiles": ["wing_gust"], "setting": []})
        tips = {l["name"]: l for l in plan["locators"]}
        self.assertLess(tips["gust_wing_l"]["rest"][0], -1.0)
        self.assertGreater(tips["gust_wing_r"]["rest"][0], 1.0)
        self.assertTrue(tips["gust_wing_l"]["bone"].startswith("WingL"))


def fake_dds(path: Path, size: int = 128, fourcc: bytes = b"DXT5") -> bytes:
    """A DDS header with the width, height and format a check reads, and a small body."""

    header = bytearray(128)
    header[:4] = b"DDS "
    header[12:20] = struct.pack("<II", size, size)
    header[80:84] = struct.pack("<I", 0x4)
    header[84:88] = fourcc
    data = bytes(header) + bytes(range(256)) * 4
    path.write_bytes(data)
    return data


def provenance(path: Path, data: bytes, **changes) -> None:
    """hoi4-imagegen's record of a sprite, `<stem>.ledger.json` beside it, as the image lane writes it."""

    record = {"tool": {"server": "hoi4-imagegen-mcp 0.3.6", "ledger_chain": {"ok": True}},
              "references": [{"role": "subject_anchor", "title": "a goose feather", "page": "https://example.org/feather", "license": "Public domain"}],
              "review": {"verdict": "approved"}, "outputs": {path.name: {"sha256": hashlib.sha256(data).hexdigest()}}}
    record.update(changes)
    path.with_name(path.stem + E.LEDGER_SUFFIX).write_text(json.dumps(record), encoding="utf-8")


class BladeGlow(unittest.TestCase):
    """The glow of a held blade (`blade_glow`): a light at the centre of the cut-out weapon's own part, on the `Weapon` bone of the split route."""

    def setUp(self) -> None:
        import test_tripo_pose_upper as P

        saved = list(TD.BONES)
        TD.BONES[:] = P.BONES
        self.addCleanup(lambda: TD.BONES.__setitem__(slice(None), saved))
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        positions, triangles, owner = [], [], []
        for index, (_name, _parent, position) in enumerate(P.BONES):
            corners, tris = TD.tetrahedron(position, 0.05)
            triangles += [tuple(len(positions) + i for i in tri) for tri in tris]
            positions += corners
            owner += [index] * 4
        TD.write_mesh(self.folder / "unit.mesh", positions, triangles, owner)
        for role in ("idle", "move", "attack", "death"):
            TD.write_anim(self.folder / f"unit_{role}.anim", 10, lambda frame: {})
        self.weapon = [name for name, _p, _x in P.BONES].index("Weapon")
        self.weapon_at = P.BONES[self.weapon][2]

    def test_the_profile_is_the_armed_humanoids_and_needs_magic(self) -> None:
        presets = json.loads((PIPELINE / "config" / "tripo_presets.json").read_text(encoding="utf-8"))["presets"]
        self.assertIn("blade_glow", presets["armed_humanoid"]["effects"])
        problems = E.fit_problems(["blade_glow"], ["gunpowder"], E.load())
        self.assertTrue(problems and "magic" in problems[0])
        self.assertEqual(E.fit_problems(["blade_glow"], ["magic"], E.load(), allowed=presets["armed_humanoid"]["effects"]), [])

    def test_the_light_sits_on_the_weapon_bone_and_burns_in_every_state_but_death(self) -> None:
        plan = E.make_plan(self.folder, "unit", {"profiles": ["blade_glow"], "setting": ["magic"]})
        (locator,) = plan["locators"]
        self.assertEqual((locator["name"], locator["bone"]), ("glow_blade", "Weapon"))
        self.assertTrue(np.allclose(locator["rest"], self.weapon_at, atol=0.06), "the centre of the weapon's own part")
        self.assertEqual({e["role"] for e in plan["events"]}, {"idle", "move", "attack", "defend", "support_attack"}, "no retreat clip, so no retreat, and never death")
        self.assertTrue(all(e["loop"] and e["frame"] == 0 for e in plan["events"]))
        self.assertEqual(E.findings(self.folder, "unit", plan), [])


class Feathers(WingedBiped):
    def setUp(self) -> None:
        super().setUp()
        for role in ("idle", "attack", "death"):
            TD.write_anim(self.folder / f"unit_{role}.anim", 10, lambda frame: {})
        self.sprite = self.folder / "feather.dds"
        self.data = fake_dds(self.sprite)

    def job(self) -> dict:
        return {"profiles": ["feather_shed"], "setting": [], "sprites": {"feather": str(self.sprite)}}

    def test_feathers_fall_from_both_wing_tips_in_the_beat_and_the_death(self) -> None:
        provenance(self.sprite, self.data)
        plan = E.make_plan(self.folder, "unit", self.job())
        fired = {(e["node"], e["role"]) for e in plan["events"]}
        self.assertEqual(fired, {(f"feather_wing_{s}", r) for s in "lr" for r in ("attack", "death")})
        sprite = next(p for p in plan["particles"] if p.get("sprite"))["sprite"]
        self.assertEqual(sprite["mod_path"], "gfx/particles/unit_feather.dds")
        self.assertEqual(E.findings(self.folder, "unit", plan), [])

    def test_the_kits_own_feather_passes_and_brings_its_credits(self) -> None:
        plan = E.make_plan(self.folder, "unit", {"profiles": ["feather_shed"], "setting": []})
        sprite = next(p for p in plan["particles"] if p.get("sprite"))["sprite"]
        self.assertTrue(sprite["source"].endswith("feather_1.dds"))
        self.assertEqual(E.sprite_findings(plan), [])
        credits = E.sprite_credits(Path(sprite["source"]))
        for words in ("CC BY-SA 4.0", "CC BY 4.0", "Jegan12345", "Waran R Samay", "commons.wikimedia.org"):
            self.assertIn(words, credits)

    def test_a_particle_without_a_sprite_or_a_default_is_refused(self) -> None:
        data = E.load()
        for key in ("feathers", "feathers_death"):
            del data["particles"][key]["sprite_default"]
        with self.assertRaises(E.EffectsError) as caught:
            E.make_plan(self.folder, "unit", {"profiles": ["feather_shed"], "setting": []}, data=data)
        self.assertIn("EFFECT-SPRITE", str(caught.exception))

    def test_a_sprite_from_another_route_or_without_references_fails(self) -> None:
        cases = (({"tool": {"server": "gptimage", "ledger_chain": {"ok": True}}}, "not by hoi4-imagegen"),
                 ({"references": [{"title": "vanilla leaflet", "license": "game asset, composition only"}]}, "no real reference"),
                 ({"outputs": {}}, "names another file"), ({"review": {"verdict": "rejected"}}, "not approved"),
                 ({"tool": {"server": "hoi4-imagegen-mcp", "ledger_chain": {"ok": False}}}, "ledger chain"))
        for changes, words in cases:
            with self.subTest(changes=changes):
                provenance(self.sprite, self.data, **changes)
                plan = E.make_plan(self.folder, "unit", self.job())
                messages = [f["message"] for f in E.findings(self.folder, "unit", plan) if f["rule"] == "EFFECT-SPRITE"]
                self.assertTrue(any(words in m for m in messages), messages)

    def test_a_sprite_must_be_a_square_dds_with_alpha(self) -> None:
        data = fake_dds(self.sprite, size=100, fourcc=b"DXT1")
        provenance(self.sprite, data)
        plan = E.make_plan(self.folder, "unit", self.job())
        self.assertIn("EFFECT-SPRITE", [f["rule"] for f in E.findings(self.folder, "unit", plan)])


class Reshape(unittest.TestCase):
    TEXT = (
        'particle={\n\tname="raid_file"\n'
        '\tsubsystem={\n\t\tname="target"\n\t\ttexture={\n\t\t\tfile="gfx/particles/target.dds"\n\t\t\tx=1\n\t\t\ty=1\n\t\t\tshader="ParticleAdditive"\n\t\t}\n\t}\n'
        '\tsubsystem={\n\t\tname="leaflets_1"\n\t\ttexture={\n\t\t\tfile="gfx/particles/leaflet_1.dds"\n\t\t\tx=2\n\t\t\ty=2\n\t\t\tshader="ParticleAlphaBlend"\n\t\t}\n'
        '\t\tposition={\n\t\t\tx=0.000\n\t\t\ty=8.000\n\t\t\tz=0.000\n\t\t}\n\t\tstart=1.600\n\t\tduration=3.000\n\t}\n'
        '\tanimation={\n\t\tname="bomb_fade"\n\t}\n}\n'
    )

    def test_only_the_kept_subsystems_stay_on_the_new_sprite_at_the_locator(self) -> None:
        out = E.reshape(self.TEXT, ["leaflets_1"], "gfx/particles/u_feather.dds", True)
        self.assertNotIn('name="target"', out)
        self.assertIn('file="gfx/particles/u_feather.dds"', out)
        self.assertNotIn("leaflet_1.dds", out)
        self.assertIn("start=0.000", out)
        self.assertNotIn("y=8.000", out)
        self.assertIn('name="bomb_fade"', out, "the animation curves stay")
        self.assertIn("x=1\n", out, "one sprite, not a 2 by 2 atlas")

    def test_the_feathers_fall_free_of_the_wing(self) -> None:
        text = self.TEXT.replace('name="leaflets_1"', 'name="leaflets_1"\n\t\tlocal_space=yes')
        self.assertIn("local_space=no", E.reshape(text, ["leaflets_1"], None, True))


class Entity(unittest.TestCase):
    ENTITY = (
        'entity = {\n\tname = "t_entity"\n\tpdxmesh = "t_mesh"\n'
        '\tstate = { name = "idle"\t\tanimation = "idle" }\n'
        '\tstate = { name = "attack"\t\tanimation = "attack"\n'
        '\t\tevent = { time = 0 node="barrel" particle = "rifle_muzzle_particle"  keep_particle = yes sound = { soundeffect = light_armour_fire } }\n'
        '\t\tevent = { time = 0 node="exhaust" particle = "tank_exhaust_particle" }\n'
        '\t}\n'
        '\tstate = { name = "support_attack"\tanimation = "attack" }\n'
        '\tscale = 0.7\n}'
    )

    def test_the_plan_replaces_vanillas_event_at_its_locator_and_adds_a_death(self) -> None:
        events = [{"role": r, "node": "barrel", "time": 0.033, "particle": "light_tank_attack_barrel_particle"} for r in ("attack", "support_attack")]
        events.append({"role": "death", "node": "blast_ring", "time": 0.5, "particle": "vehicle_explode_effect"})
        out = W.apply_effect_events(self.ENTITY, events, [{"role": "attack", "soundeffect": "light_armour_fire", "frame": 1}], add_states=["death"])
        self.assertNotIn("rifle_muzzle_particle", out)
        self.assertIn('node="exhaust"', out, "an event at another locator stays")
        self.assertEqual(out.count('particle = "light_tank_attack_barrel_particle"'), 2)
        self.assertIn('event = { time = 0.033 sound = { soundeffect = "light_armour_fire" } }', out)
        self.assertIn('state = { name = "death"', out)
        self.assertIn('event = { time = 0.5 node = "blast_ring" particle = "vehicle_explode_effect" keep_particle = yes }', out)
        self.assertNotIn("light_tank", out.split('name = "attack"')[0], "idle fires nothing")

    def test_a_sound_frame_is_written_as_seconds(self) -> None:
        self.assertIn("time = 0.5 ", W.sound_event_line("x", 15))


class Particles(unittest.TestCase):
    TEXT = (
        'particle={\n\tname="flame_file"\n'
        '\tsubsystem={\n\t\tname="fire"\n\t\tcolor={\n\t\t\tx=255.000\n\t\t\ty=160.000\n\t\t\tz=10.000\n\t\t\talpha=100.000\n\t\t}\n\t\tduration=-1\n\t}\n'
        '\tsubsystem={\n\t\tname="smoke"\n\t\tcolor={\n\t\t\tx=60.000\n\t\t\ty=60.000\n\t\t\tz=58.000\n\t\t\talpha=80.000\n\t\t}\n\t\tduration=2.000\n\t}\n'
        '}\n'
        'particle={\n\tname="other_file"\n}\n'
    )

    def test_a_copy_changes_colour_and_name_only(self) -> None:
        out = E.adapted_particle(self.TEXT, "flame_file", "u_spell_file", [120, 150, 255], 0.5)
        self.assertIn('name="u_spell_file"', out)
        self.assertNotIn("other_file", out)
        self.assertIn("duration=0.500", out)
        self.assertIn("x=60.000", out, "grey smoke keeps its colour")
        fire = out.split('name="smoke"')[0]
        x, y, z = (float(fire.split(f"{k}=")[1].split()[0]) for k in "xyz")
        self.assertGreater(z, x, "the flame takes the blue")
        self.assertAlmostEqual(max(x, y, z), 255.0, places=1, msg="at the flame's own brightness")

    def test_a_looping_copy_stays_endless(self) -> None:
        out = E.adapted_particle(self.TEXT, "flame_file", "u_eye_file", [176, 64, 255], None)
        self.assertIn("duration=-1", out)

    def test_a_copy_emits_only_as_long_as_its_stand_in(self) -> None:
        text = ('particle={\n name="f"\n subsystem={\n  duration=10.000\n  emission_pulse_duration=10.000\n  color={ x=255 y=0 z=0 }\n }\n'
                ' subsystem={\n  duration=0.100\n }\n animation={\n  duration=1.000\n }\n}\n')
        out = E.adapted_particle(text, "f", "u_f", None, 0.6)
        self.assertIn("duration=0.600", out)
        self.assertIn("emission_pulse_duration=10.000", out)
        self.assertIn("duration=0.100", out, "a shorter emitter stays")
        self.assertIn("duration=1.000", out, "a curve's duration stays")
        self.assertNotIn("\n  duration=10.000", out)

    def test_a_tinted_smoke_takes_the_hue(self) -> None:
        out = E.adapted_particle(self.TEXT, "flame_file", "u_smoke_file", [110, 40, 170], 1.0, tint_grey=True)
        smoke = out.split('name="smoke"')[1]
        x, y, z = (float(smoke.split(f"{k}=")[1].split()[0]) for k in "xyz")
        self.assertGreater(z, y, "purple, not grey")
        self.assertAlmostEqual(max(x, y, z), 60.0, places=0, msg="at the smoke's own brightness")

    def test_the_registration_names_the_copy(self) -> None:
        plan = {"stem": "u", "particles": [{"vanilla": True, "name": "x"}]}
        files, problems = E.particle_files(plan, None)
        self.assertEqual((files, problems), ([], []))


if __name__ == "__main__":
    unittest.main()
