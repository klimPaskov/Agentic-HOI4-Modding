"""The batch runner and the set check (lib/set_check.py), on small synthetic game files. No Blender, no game."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))
sys.path.insert(0, str(PIPELINE / "tests"))
sys.path.insert(0, str(PIPELINE / "tripo"))

import numpy as np
from PIL import Image

import batch_run
from lib import model_dds, set_check
from test_deformation_checks import write_mesh

HEIGHT = 7.3518  # vanilla infantry's mesh height (config/asset_profiles.json)
BROWN, RED = (110, 85, 60), (255, 40, 40)


def box(low, high):
    x0, y0, z0 = low
    x1, y1, z1 = high
    points = [(x, y, z) for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)]
    quads = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    return points, [(a, b, c) for a, b, c, _d in quads] + [(a, c, d) for a, _b, c, d in quads]


def soldier(sideways=False):
    """A boxy standing figure in PDX space (y up): the toes reach toward -z, as vanilla's units face."""

    parts = [((-0.9, 0, -1.0), (-0.1, 0.3, 0.6)), ((0.1, 0, -1.0), (0.9, 0.3, 0.6)),  # feet
             ((-0.8, 0.9, -0.4), (-0.2, 2.2, 0.4)), ((0.2, 0.9, -0.4), (0.8, 2.2, 0.4)),  # shins
             ((-1.0, 2.2, -0.5), (1.0, 5.2, 0.5)), ((-0.5, 5.2, -0.5), (0.5, HEIGHT, 0.5))]  # torso, head
    points, triangles = [], []
    for low, high in parts:
        p, t = box(low, high)
        triangles += [(a + len(points), b + len(points), c + len(points)) for a, b, c in t]
        points += p
    points = np.array(points)
    if sideways:
        points = points[:, [2, 1, 0]]
    return points, triangles


def write_unit(root: Path, name: str, scale=1.0, colour=BROWN, sideways=False) -> Path:
    folder = root / name
    folder.mkdir(parents=True)
    points, triangles = soldier(sideways)
    write_mesh(folder / f"{name}.mesh", points * scale, triangles)
    (folder / f"{name}_diffuse.dds").write_bytes(model_dds.dxt5_bytes(Image.new("RGBA", (8, 8), colour + (255,))))
    return folder


def entries(root: Path, spec):
    return [{"name": n, "unit_type": "infantry_melee", "folder": str(root / n)} for n in spec]


class SetCheckTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def run_set(self, **special):
        for name in "abcd":
            write_unit(self.root, name, **special.get(name, {}))
        return batch_run.batch(entries(self.root, "abcd"), self.root, self.root / "out", check_only=True)

    def test_clean_set_has_no_findings(self):
        summary = self.run_set()
        self.assertEqual(summary["findings"], [])
        self.assertTrue((self.root / "out" / "batch_sheet.png").is_file())
        self.assertEqual(batch_run.main([str(self._write_manifest()), "--check-only", "--out", str(self.root / "o2")]), 0)

    def _write_manifest(self):
        path = self.root / "m.json"
        path.write_text(json.dumps(entries(self.root, "abcd")), encoding="utf-8")
        return path

    def test_scale_fault_flags_exactly_that_unit(self):
        summary = self.run_set(c={"scale": 1.6})
        scale = [f for f in summary["findings"] if f["rule"] == "SET-SCALE"]
        self.assertEqual([f["unit"] for f in scale], ["c"])
        self.assertEqual(scale[0]["severity"], "error")
        self.assertEqual([f["unit"] for f in summary["findings"]], ["c"])
        self.assertEqual(summary["errors"], 1)

    def test_small_unit_is_flagged_too(self):
        summary = self.run_set(a={"scale": 0.5})
        self.assertEqual([(f["rule"], f["unit"]) for f in summary["findings"]], [("SET-SCALE", "a")])

    def test_palette_outlier(self):
        summary = self.run_set(d={"colour": RED})
        self.assertEqual([(f["rule"], f["unit"], f["severity"]) for f in summary["findings"]], [("SET-PALETTE", "d", "warning")])

    def test_facing_sideways(self):
        summary = self.run_set(b={"sideways": True})
        self.assertEqual([(f["rule"], f["unit"]) for f in summary["findings"]], [("SET-FACING", "b")])

    def test_unreadable_unit_is_a_finding_not_a_crash(self):
        write_unit(self.root, "a")
        summary = batch_run.batch(entries(self.root, "ab"), self.root, self.root / "out", check_only=True)
        self.assertEqual([(f["rule"], f["unit"]) for f in summary["findings"]], [("SET-UNIT-FILES", "b")])

    def test_static_kind_uses_vanilla_range(self):
        points, triangles = box((0, 0, 0), (1, 1, 1))
        folder = self.root / "tank"
        folder.mkdir()
        write_mesh(folder / "tank.mesh", np.array(points) * 6.76, triangles)
        facts = set_check.read_unit("tank", "building", folder)
        self.assertEqual(facts.kind, "building")
        self.assertIsNotNone(facts.vanilla)
        self.assertEqual(facts.facing, "none")


class RunTest(unittest.TestCase):
    def test_failed_unit_does_not_stop_the_batch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in "abc":
                write_unit(root, name)
            units = []
            for name in "abc":
                units.append({"name": name, "unit_type": "infantry_melee", "folder": str(root / name), "jobs_config": "jobs.json",
                              "rigged": "x.glb", "run": str(root / f"run_{name}")})
            calls = []

            def runner(command):
                calls.append(command)
                return 3 if command[3] == "b" else 0

            summary = batch_run.batch(units, root, root / "out", runner=runner, log=lambda _m: None, recovery=batch_run.Recovery.none())
            self.assertEqual([c[3] for c in calls], ["a", "b", "c"])
            states = {u["facts"]["name"]: u["run"] for u in summary["units"]}
            self.assertEqual(states["b"]["state"], "failed")
            self.assertEqual(states["b"]["exit"], 3)
            self.assertEqual(states["c"]["state"], "finished")
            self.assertEqual(summary["run_failures"], 1)

    def test_runner_that_raises_is_a_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            unit = {"name": "a", "unit_type": "infantry_melee", "jobs_config": "j.json", "rigged": "r.glb", "run": "run_a"}

            def runner(_command):
                raise OSError("no python")

            status = batch_run.run_units([unit], root, runner=runner, log=lambda _m: None, recovery=batch_run.Recovery.none())
            self.assertEqual(status["a"]["state"], "failed")
            self.assertEqual(status["a"]["attempts"][0]["stage"], "unknown")

    def test_command_carries_the_unit_run_arguments(self):
        unit = {"name": "g", "unit_type": "archer", "jobs_config": "j.json", "rigged": "r.glb", "run": "run_g", "weapon_bone": "Bow", "only": ["intake"]}
        command = batch_run.unit_run_command(unit, Path("/base"), gate="slot take")
        self.assertIn("unit_run.py", command[2])
        for expected in ("g", "--unit-type", "archer", "--weapon-bone", "Bow", "--only", "intake", "--gate", "slot take"):
            self.assertIn(expected, command)

    def test_manifest_needs_names_and_types(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "m.json"
            path.write_text(json.dumps([{"name": "a"}]), encoding="utf-8")
            with self.assertRaises(ValueError):
                batch_run.load_manifest(path)
            self.assertEqual(batch_run.main([str(path)]), 2)


def arg_after(command, flag):
    return command[list(command).index(flag) + 1]


class Script:
    """A fake `unit_run.py`: per unit, the (exit, failed stage) of each call in order; a call past the list succeeds. Writes STATUS.md like the
    real one, and records the commands."""

    def __init__(self, **per_unit):
        self.per_unit, self.calls, self.seen = per_unit, [], {}

    def __call__(self, command):
        name = command[3]
        self.calls.append(list(command))
        index = self.seen[name] = self.seen.get(name, -1) + 1
        plan = self.per_unit.get(name, [])
        code, stage = plan[index] if index < len(plan) else (0, None)
        run = Path(arg_after(command, "--run"))
        run.mkdir(parents=True, exist_ok=True)
        if code:
            (run / "STATUS.md").write_text(f"State: in progress, next step `{stage}`.\n", encoding="utf-8")
        else:
            (run / "STATUS.md").write_text("State: finished\n", encoding="utf-8")
        return code


def run_entry(root, name, **extra):
    return {"name": name, "unit_type": "infantry_melee", "jobs_config": "jobs.json", "rigged": "x.glb", "run": str(root / f"run_{name}"), **extra}


def picture_entry(root, name, **extra):
    unit = run_entry(root, name, picture="ref.png", **extra)
    del unit["rigged"]
    return unit


class Generated:
    """A fake generator: results in order (a bool for made or not, or a GenResult), with the requests it saw. Spends nothing."""

    def __init__(self, *results, credits=30):
        self.results, self.requests, self.credits = list(results), [], credits

    def __call__(self, request):
        self.requests.append(request)
        result = self.results[len(self.requests) - 1] if len(self.requests) <= len(self.results) else True
        if isinstance(result, batch_run.GenResult):
            return result
        if not result:
            return batch_run.GenResult(None, self.credits, note="no model came back")
        request.out.mkdir(parents=True, exist_ok=True)
        path = request.out / f"{request.unit}__rigged.glb"
        path.write_bytes(b"glb")
        return batch_run.GenResult(path, self.credits)


class LadderTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.log = []

    def go(self, units, runner=None, **kwargs):
        return batch_run.run_units(units, self.root, runner=runner or Script(), log=self.log.append, **kwargs)

    def kinds(self, status, name):
        return [(a["kind"], a["stage"], a["outcome"]) for a in status[name]["attempts"]]

    def test_retry_with_changed_settings_then_success(self):
        script = Script(a=[(3, "intake")])
        status = self.go([run_entry(self.root, "a")], script)
        self.assertEqual(status["a"]["state"], "finished")
        self.assertEqual(self.kinds(status, "a"), [("first", "intake", "failed"), ("retry", "unit_run", "ok")])
        retry = script.calls[1]
        self.assertIn("--reingest", retry)  # the intake's alternative settings
        self.assertEqual(retry[retry.index("--again") + 1], "intake")
        self.assertEqual(status["a"]["attempts"][1]["settings"], {"again": True, "reingest": True})

    def test_unnamed_stage_uses_the_default_settings(self):
        script = Script(a=[(1, "review"), (1, "review")])
        status = self.go([run_entry(self.root, "a")], script)
        self.assertEqual([a["settings"] for a in status["a"]["attempts"]], [{}, {"again": True}, {"again": True}])
        self.assertNotIn("--reingest", script.calls[1])
        self.assertEqual(status["a"]["state"], "finished")

    def test_ladder_order_retry_replace_report_while_others_finish(self):
        script = Script(b=[(1, "skin")] * 9)
        units = [run_entry(self.root, n) for n in "abc"]
        status = self.go(units, script)
        self.assertEqual(self.kinds(status, "b"), [("first", "skin", "failed"), ("retry", "skin", "failed"), ("retry", "skin", "failed"),
                                                   ("replace", "skin", "failed")])
        self.assertEqual(status["b"]["state"], "failed")
        self.assertEqual(status["b"]["failed_stage"], "skin")
        self.assertIn("failed at skin", status["b"]["stage"])
        self.assertEqual([status[n]["state"] for n in "ac"], ["finished", "finished"])
        replace = [c for c in script.calls if c[3] == "b"][-1]
        self.assertEqual(replace[replace.index("--again") + 1], "files")  # a rigged unit re-runs from the stage before the failed one

    def test_replace_succeeds_after_retries_fail(self):
        status = self.go([run_entry(self.root, "a")], Script(a=[(1, "pilot")] * 3))
        self.assertEqual([k[0] for k in self.kinds(status, "a")], ["first", "retry", "retry", "replace"])
        self.assertEqual(status["a"]["state"], "finished")

    def test_no_recovery_is_one_attempt(self):
        status = self.go([run_entry(self.root, "a")], Script(a=[(1, "pilot")]), recovery=batch_run.Recovery.none())
        self.assertEqual(len(status["a"]["attempts"]), 1)
        self.assertEqual(status["a"]["state"], "failed")

    def test_recovery_file_loads_and_lists_alternatives(self):
        recovery = batch_run.Recovery.load()
        self.assertGreaterEqual(recovery.max_retries, 1)
        self.assertEqual(recovery.settings_for("intake", 0), {"again": True, "reingest": True})
        self.assertEqual(recovery.settings_for("generate", 5), recovery.settings_for("generate", 1))  # the last one serves later retries
        self.assertEqual(recovery.settings_for("nothing_named", 0), recovery.retry_settings["default"][0])

    def test_unit_own_again_is_for_the_first_start_only(self):
        script = Script(a=[(1, "intake")])
        self.go([run_entry(self.root, "a", again=["review"])], script)
        self.assertEqual(script.calls[0][script.calls[0].index("--again") + 1], "review")
        self.assertEqual(script.calls[1][script.calls[1].index("--again") + 1], "intake")

    def test_plant_once_shows_retry_then_success(self):
        script = Script()
        status = self.go([run_entry(self.root, "a"), run_entry(self.root, "b")], script, plant=batch_run.Plant(["a:pilot"]))
        self.assertEqual(self.kinds(status, "a"), [("first", "pilot", "failed"), ("retry", "unit_run", "ok")])
        self.assertEqual(status["a"]["attempts"][0]["reason"], "planted failure")
        self.assertEqual(status["a"]["attempts"][1]["settings"], {"again": True, "reingest": True})
        self.assertEqual(len(script.calls), 2)  # the planted attempt ran nothing, a's retry and b ran
        self.assertEqual(status["b"]["state"], "finished")

    def test_plant_always_shows_replace_then_report_and_others_finish(self):
        script = Script()
        units = [run_entry(self.root, "a"), run_entry(self.root, "b"), run_entry(self.root, "c")]
        status = self.go(units, script, plant=batch_run.Plant(["b:skin:always"]))
        self.assertEqual([k[0] for k in self.kinds(status, "b")], ["first", "retry", "retry", "replace"])
        self.assertEqual(status["b"]["state"], "failed")
        self.assertEqual({n: status[n]["state"] for n in "ac"}, {"a": "finished", "c": "finished"})
        self.assertEqual([c[3] for c in script.calls], ["a", "c"])

    def test_plant_spec_is_checked(self):
        with self.assertRaises(ValueError):
            batch_run.Plant(["only_a_unit"])
        self.assertEqual(batch_run.Plant(["a:skin:2"]).left[("a", "skin")], 2)

    def test_summary_records_every_attempt(self):
        write_unit(self.root, "a")
        unit = run_entry(self.root, "a", folder=str(self.root / "a"))
        summary = batch_run.batch([unit], self.root, self.root / "out", runner=Script(a=[(1, "intake")]), log=lambda _m: None)
        data = json.loads((self.root / "out" / "batch_summary.json").read_text(encoding="utf-8"))
        attempts = data["units"][0]["run"]["attempts"]
        self.assertEqual([a["outcome"] for a in attempts], ["failed", "ok"])
        self.assertEqual(data["run_failures"], 0)
        self.assertEqual(summary["credits"], 0)


class PictureStartTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def go(self, units, generator, runner=None, **kwargs):
        return batch_run.run_units(units, self.root, runner=runner or Script(), log=lambda _m: None, generator=generator,
                                   plan_dir=self.root / "plans", **kwargs)

    def test_picture_unit_generates_then_runs_from_the_export(self):
        generator, script = Generated(), Script()
        status = self.go([picture_entry(self.root, "a")], generator, script)
        self.assertEqual(status["a"]["state"], "finished")
        self.assertEqual(len(generator.requests), 1)
        request = generator.requests[0]
        self.assertEqual((request.unit, request.attempt, request.unit_type, request.settings), ("a", 1, "infantry_melee", {}))
        self.assertTrue(request.picture.name == "ref.png")
        self.assertTrue(arg_after(script.calls[0], "--rigged").endswith("a__rigged.glb"))
        self.assertEqual(status["a"]["credits"], 30)

    def test_default_generator_only_plans_and_spends_nothing(self):
        import mcp_plan

        seen = []
        original = mcp_plan.make_plan
        mcp_plan.make_plan = lambda jobs, slug, attempt, candidates: seen.append((slug, attempt)) or {"slug": slug, "total": 130}
        self.addCleanup(setattr, mcp_plan, "make_plan", original)
        script = Script()
        status = batch_run.run_units([picture_entry(self.root, "a")], self.root, runner=script, log=lambda _m: None, plan_dir=self.root / "plans")
        self.assertEqual(status["a"]["state"], "needs generation")
        self.assertEqual(seen, [("a", 1)])
        self.assertEqual(script.calls, [])
        self.assertEqual(status["a"]["credits"], 0)
        plan = json.loads((self.root / "plans" / "a_plan.json").read_text(encoding="utf-8"))
        self.assertEqual(plan["total"], 130)
        # the agent saves the export where the note says, and a second start runs from it without planning again
        folder = self.root / "run_a" / "generated"
        folder.mkdir(parents=True)
        (folder / "a__rigged.glb").write_bytes(b"glb")
        status = batch_run.run_units([picture_entry(self.root, "a")], self.root, runner=script, log=lambda _m: None, plan_dir=self.root / "plans")
        self.assertEqual(status["a"]["state"], "finished")
        self.assertEqual(seen, [("a", 1)])

    def test_failed_generation_retries_with_changed_settings_then_succeeds(self):
        generator = Generated(False, True)
        status = self.go([picture_entry(self.root, "a")], generator)
        self.assertEqual(status["a"]["state"], "finished")
        self.assertEqual([r.settings for r in generator.requests], [{}, {"face_limit": 30000}])
        self.assertEqual([r.attempt for r in generator.requests], [1, 2])
        self.assertEqual(status["a"]["credits"], 60)

    def test_replace_for_a_picture_unit_is_a_fresh_generation_in_a_new_run_folder(self):
        generator, script = Generated(), Script(a=[(1, "skin")] * 3)
        unit = picture_entry(self.root, "a")
        status = self.go([unit], generator, script)
        self.assertEqual([(a["kind"], a["stage"]) for a in status["a"]["attempts"]], [
            ("first", "generate"), ("first", "skin"), ("retry", "skin"), ("retry", "skin"), ("replace", "generate"), ("replace", "unit_run")])
        self.assertEqual(len(generator.requests), 2)  # the first export, and the replacement
        self.assertEqual(generator.requests[1].settings, {})
        self.assertTrue(generator.requests[1].out.parent.name == "run_a_r1")
        self.assertTrue(unit["run"].endswith("run_a_r1"))
        self.assertEqual(status["a"]["state"], "finished")
        self.assertIn("--reingest", script.calls[-1])
        self.assertNotIn("run_a_r1", script.calls[0][script.calls[0].index("--run") + 1])

    def test_credit_cap_stops_further_paid_attempts_and_the_others_go_on(self):
        generator = Generated(False, False, False)
        units = [picture_entry(self.root, "a"), run_entry(self.root, "b")]
        budget = batch_run.Budget(cap=60)
        status = self.go(units, generator, budget=budget, recovery=batch_run.Recovery.load())
        self.assertEqual(len(generator.requests), 2)  # 30 + 30 = 60, a third would pass the cap
        self.assertEqual(budget.spent, 60)
        self.assertEqual(status["a"]["state"], "failed")
        self.assertEqual(status["a"]["attempts"][-1]["outcome"], "skipped")
        self.assertIn("credit cap", status["a"]["attempts"][-1]["reason"])
        self.assertEqual(status["b"]["state"], "finished")

    def test_credit_cap_covers_the_whole_batch(self):
        generator = Generated()
        units = [picture_entry(self.root, "a"), picture_entry(self.root, "b")]
        status = self.go(units, generator, budget=batch_run.Budget(cap=30))
        self.assertEqual(status["a"]["state"], "finished")
        self.assertEqual(status["b"]["state"], "failed")
        self.assertEqual(status["b"]["attempts"][0]["outcome"], "skipped")
        self.assertEqual(len(generator.requests), 1)

    def test_planted_generation_failure_costs_nothing(self):
        generator = Generated()
        status = self.go([picture_entry(self.root, "a")], generator, plant=batch_run.Plant(["a:generate"]))
        self.assertEqual([a["outcome"] for a in status["a"]["attempts"]], ["failed", "ok", "ok"])
        self.assertEqual(status["a"]["credits"], 30)
        self.assertEqual(len(generator.requests), 1)

    def test_manifest_refuses_a_picture_and_an_export_together(self):
        path = self.root / "m.json"
        path.write_text(json.dumps([{"name": "a", "unit_type": "archer", "picture": "p.png", "rigged": "r.glb"}]), encoding="utf-8")
        with self.assertRaises(ValueError):
            batch_run.load_manifest(path)

    def test_old_entries_keep_working(self):
        unit = run_entry(self.root, "a")
        status = self.go([unit], None, Script(), recovery=batch_run.Recovery.none())
        self.assertEqual((status["a"]["state"], status["a"]["exit"]), ("finished", 0))
        self.assertEqual(unit["run"], str(self.root / "run_a"))
        self.assertEqual(len(status["a"]["attempts"]), 1)
        status = batch_run.run_units([{"name": "f", "unit_type": "archer", "folder": "x"}], self.root, log=lambda _m: None)
        self.assertEqual(status["f"]["state"], "not run")

    def test_stage_list_matches_unit_run_steps(self):
        import unit_run

        text = Path(unit_run.__file__).read_text(encoding="utf-8")
        for stage in batch_run.STAGES:
            self.assertIn(f'Step("{stage}"', text)


if __name__ == "__main__":
    unittest.main()
