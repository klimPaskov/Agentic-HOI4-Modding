"""adapter/vanilla_rig_bind.py: the pure helpers (payload checks, weight rows, axis check, loading the maths by path) and the wiring of the
`bind_to_vanilla_rig` operation into the worker and the adapter's tool list. The Blender side needs a Blender run and is not exercised."""

from __future__ import annotations

import importlib.util
import re
import sys
import unittest
from pathlib import Path

import numpy as np

ADAPTER = Path(__file__).resolve().parents[1] / "adapter"
spec = importlib.util.spec_from_file_location("vanilla_rig_bind", ADAPTER / "vanilla_rig_bind.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

GOOD = {"vanilla_mesh_rel": "reference/GER_infantry.mesh", "new_glb_rel": "source/body.glb", "output_mesh_rel": "runtime/body.mesh", "report_rel": "reports/bind.json"}


class Payload(unittest.TestCase):
    def test_a_minimal_payload_is_accepted(self):
        self.assertEqual(module.validate_payload(dict(GOOD)), GOOD)

    def reject(self, **change):
        payload = dict(GOOD, **change)
        with self.assertRaises(ValueError):
            module.validate_payload(payload)

    def test_bad_payloads_are_refused(self):
        self.reject(extra=1)
        self.reject(vanilla_mesh_rel="reference/GER_infantry.txt")
        self.reject(output_mesh_rel=GOOD["vanilla_mesh_rel"])
        self.reject(new_glb_rel="source/body.obj")
        self.reject(report_rel="reports/bind.txt")
        self.reject(output_mesh_rel="runtime/bad name.mesh")
        self.reject(source_arm_degrees=120)
        self.reject(proportion_limit=1.0)
        self.reject(vanilla_exclude="collision")
        self.reject(force="yes")
        with self.assertRaises(ValueError):
            module.validate_payload({k: v for k, v in GOOD.items() if k != "report_rel"})


class Helpers(unittest.TestCase):
    def test_the_maths_module_is_the_flat_sibling(self):
        sys.path.insert(0, str(ADAPTER))
        rig = module.load_rig()
        self.assertTrue(callable(rig.transfer_weights))
        self.assertEqual(rig.BLENDER_AXES.up, 2)

    def test_weight_rows_name_bones_and_skip_empty_slots(self):
        joints = np.array([[1, 0, -1, -1], [2, -1, -1, -1]])
        weights = np.array([[0.75, 0.25, 0, 0], [1.0, 0, 0, 0]])
        rows = module.weight_groups(joints, weights, ["Hip", "head", "LeftArm"])
        self.assertEqual(rows, [{"head": 0.75, "Hip": 0.25}, {"LeftArm": 1.0}])

    def bones(self, **change):
        positions = {"Hip": (0, 0, 4.0), "LeftArm": (0.7, 0, 5.8), "RightArm": (-0.7, 0, 5.8), "LeftForeArm": (1.6, 0, 5.1),
                     "RightForeArm": (-1.6, 0, 5.1), "LeftHand": (2.3, 0, 4.6), "RightHand": (-2.3, 0, 4.6)}
        positions.update(change)
        return {k: np.array(v, dtype=float) for k, v in positions.items()}

    def test_the_axis_check_passes_vanillas_layout(self):
        module.check_axes(module.load_rig(), self.bones())

    def test_the_axis_check_stops_on_a_mirrored_or_tipped_import(self):
        rig = module.load_rig()
        with self.assertRaisesRegex(RuntimeError, "left arm is not on \\+X"):
            module.check_axes(rig, self.bones(LeftArm=(-0.7, 0, 5.8), RightArm=(0.7, 0, 5.8)))
        with self.assertRaisesRegex(RuntimeError, "Z is not up"):
            module.check_axes(rig, self.bones(LeftHand=(2.3, 0, 6.5)))
        bones = self.bones()
        del bones["Hip"]
        with self.assertRaisesRegex(RuntimeError, "lacks bones"):
            module.check_axes(rig, bones)


class Wiring(unittest.TestCase):
    def test_the_worker_dispatches_the_operation(self):
        worker = (ADAPTER / "blender_worker.py").read_text(encoding="utf-8")
        self.assertRegex(worker, r'"bind_existing_pdx_material", "bind_to_vanilla_rig"\}:\s+import mesh_vertex_material_repair\s+return getattr\(mesh_vertex_material_repair, operation\)\(req, globals\(\)\)')
        repair = (ADAPTER / "mesh_vertex_material_repair.py").read_text(encoding="utf-8")
        self.assertIn("from vanilla_rig_bind import bind_to_vanilla_rig", repair)

    def test_the_adapter_lists_a_tool_for_it(self):
        mcp = (ADAPTER / "hoi4_blender_mcp.py").read_text(encoding="utf-8")
        tool = re.search(r"def hoi4_blender_bind_to_vanilla_rig\((.*?)\) -> Dict", mcp, re.S).group(1)
        self.assertIn("output_mesh_rel", tool)
        self.assertIn('_run(job_id, "bind_to_vanilla_rig"', mcp)
        # every payload key the handler accepts is passed by the tool
        call = re.search(r'_run\(job_id, "bind_to_vanilla_rig", \{(.*?)\}\)', mcp, re.S).group(1)
        keys = set(re.findall(r'"(\w+)":', call))
        self.assertEqual(keys, {"vanilla_mesh_rel", "new_glb_rel", "output_mesh_rel", "report_rel", "source_arm_degrees", "proportion_limit", "force"})
        self.assertLessEqual(keys, module.PAYLOAD_KEYS)


if __name__ == "__main__":
    unittest.main()
