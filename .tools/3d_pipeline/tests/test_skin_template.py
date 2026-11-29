"""The humanoid template (lib/skin_template.py), the motion library (lib/skin_stress library functions, tripo/motion_library.py) and the
weight fit's area term (weight_fit.AreaTerm), on the synthetic humanoid of test_skin_stress and on the shipped library. No Blender."""

from __future__ import annotations

import hashlib
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))
sys.path.insert(0, str(PIPELINE / "tests"))

sys.path.insert(0, str(PIPELINE / "tripo"))

import motion_library as ML
from lib import pdx_deform, skin_stress as S, skin_template as T, weight_fit
from test_skin_stress import body


class SkeletonRecord(unittest.TestCase):
    def test_a_saved_skeleton_carries_clips_exactly_as_its_mesh_does(self) -> None:
        source, target = body(), body(arm_drop_degrees=40.0)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / f"unit{S.SKELETON_SUFFIX}"
            path.write_text(json.dumps(S.skeleton_record(source)), encoding="utf-8")
            loaded = S.load_skeleton(path)
        self.assertEqual(loaded.bones, source.bones)
        self.assertAlmostEqual(loaded.height, source.height, places=5)
        for name, anim in S.rom_clips(source).items():
            a = pdx_deform.skinning_matrices(target, S.retarget(source, anim, target))
            b = pdx_deform.skinning_matrices(target, S.retarget(loaded, anim, target))
            np.testing.assert_allclose(a, b, atol=1e-5, err_msg=name)

    def test_the_record_holds_no_vertex(self) -> None:
        self.assertEqual(sorted(S.skeleton_record(body())), ["bones", "height", "inverse_bind", "parents"])

    def test_library_sets_leave_out_by_name(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            for name in ("b", "a", "c"):
                (Path(folder) / f"{name}{S.SKELETON_SUFFIX}").write_text("{}", encoding="utf-8")
            self.assertEqual([p.name for p in S.library_sets(Path(folder), ["b"])], [f"a{S.SKELETON_SUFFIX}", f"c{S.SKELETON_SUFFIX}"])


class Download(unittest.TestCase):
    def archive(self, members):
        import io
        import zipfile

        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            for name, data in members.items():
                archive.writestr(name, data)
        data = buffer.getvalue()
        return data, {"version": 1, "sha256": hashlib.sha256(data).hexdigest()}

    def test_the_manifest_names_a_version_url_and_checksum(self) -> None:
        record = ML.manifest()
        self.assertTrue(record["url"].startswith("https://"))
        self.assertRegex(record["sha256"], r"^[0-9a-f]{64}$")
        self.assertGreater(record["bytes"], 0)

    def test_a_checked_download_unpacks_and_records_its_version(self) -> None:
        data, record = self.archive({"a.skeleton.json": "{}", "a_idle.anim": b"x", "SOURCES.md": "s"})
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "lib"
            self.assertEqual(ML.unpack(data, root, record), 1)
            self.assertEqual(ML.installed(root)["sha256"], record["sha256"])

    def test_a_wrong_checksum_or_a_stray_file_is_refused(self) -> None:
        data, record = self.archive({"a_idle.anim": b"x"})
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                ML.unpack(data, Path(folder) / "lib", {**record, "sha256": "0" * 64})
            stray, stray_record = self.archive({"../evil.py": "x"})
            with self.assertRaisesRegex(ValueError, "unexpected"):
                ML.unpack(stray, Path(folder) / "lib", stray_record)
            self.assertFalse((Path(folder) / "lib").exists())


@unittest.skipUnless(ML.installed(), "the motion library is not fetched (motion_library.py fetch)")
class ShippedLibrary(unittest.TestCase):
    def test_every_set_is_a_standard_humanoid_with_clips_and_no_mesh(self) -> None:
        sets, total = S.library_sets(), 0
        self.assertGreaterEqual(len(sets), 5)
        allowed = {".anim", ".json", ".md"}
        self.assertEqual(sorted({p.suffix for p in S.LIBRARY.iterdir()} - allowed), [], "D-191: clip sets and skeletons only")
        for path in sets:
            skeleton, clips = S.clip_set(path)
            self.assertEqual([b for b in S.HUMANOID_BONES if b not in skeleton.bones], [], path.name)
            self.assertGreaterEqual(len(clips), 1, path.name)
            total += len(clips)
        self.assertEqual(total, ML.installed()["clips"])

    def test_sources_list_every_file_with_its_hash(self) -> None:
        listed = dict((name, digest) for digest, name in re.findall(r"^([0-9a-f]{64})  (\S+)$", (S.LIBRARY / "SOURCES.md").read_text(encoding="utf-8"),
                                                                 re.M))
        files = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in S.LIBRARY.iterdir()
                 if p.suffix in (".anim", ".json") and p.name != ML.STAMP}
        self.assertEqual(listed, files)


class Plan(unittest.TestCase):
    def test_the_weapon_bone_and_chains_follow_the_answers(self) -> None:
        plan = T.skeleton_plan({"legs": 2, "weapon": True}, ["cloak"])
        self.assertEqual(tuple(plan.standard), S.HUMANOID_BONES)
        self.assertEqual(plan.weapon_bone, "Weapon")
        self.assertEqual(tuple(plan.chains), ("cloak",))
        self.assertIsNone(T.skeleton_plan({"legs": 2}).weapon_bone)

    def test_an_unknown_chain_is_refused(self) -> None:
        with self.assertRaises(T.TemplateError):
            T.skeleton_plan({}, ["tail"])

    def test_an_empty_library_is_refused(self) -> None:
        with self.assertRaises(T.TemplateError):
            T.fit_skin(body(), sets=[])

    def test_the_stress_matrices_sample_every_range_of_motion_clip(self) -> None:
        mesh = body()
        self.assertEqual(len(T.stress_matrices(mesh, [])), len(S.ROM) * T.FRAMES_PER_CLIP)


class FrameSampling(unittest.TestCase):
    def test_farthest_point_sampling_keeps_the_outliers_and_skips_repeats(self) -> None:
        features = np.array([[0.0, 0.0]] * 50 + [[0.01, 0.0]] * 50 + [[5.0, 0.0], [0.0, 5.0], [-5.0, 0.0]])
        picked = T._farthest(features, 4)
        self.assertEqual(len(picked), 4)
        self.assertTrue({100, 101, 102} <= set(picked.tolist()))
        np.testing.assert_array_equal(T._farthest(features[:3], 10), [0, 1, 2])


class AreaTermGradient(unittest.TestCase):
    def test_the_gradient_matches_finite_differences(self) -> None:
        mesh = body(seam=True)
        strip = mesh.triangles[-30:]
        matrices = T.stress_matrices(mesh, [])[::4]
        edges = pdx_deform.mesh_edges(mesh)
        rows = np.unique(strip)
        region = np.zeros(len(mesh.positions), bool)
        region[rows] = True
        dense = weight_fit.stretch_smooth.dense_weights(mesh)
        order, usable, start = weight_fit._candidates(dense, edges, rows, None)
        problem = weight_fit._Problem(mesh, matrices, edges, rows, order, None, area=weight_fit.AreaTerm(strip, 3.0, 1.05))
        tri, rest, slots, local, posed, weight, tolerance = problem.area

        def energy(w):
            placed = np.einsum("rk,frkc->frc", w, problem.moved.astype(float))
            a, b, c = (np.where((slots[:, k] >= 0)[None, :, None], placed[:, np.clip(slots[:, k], 0, None)], posed[:, np.clip(local[:, k], 0, None)])
                       for k in range(3))
            area = 0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=2)
            excess = np.maximum(np.log(area / rest) - tolerance, 0.0)
            return float((weight * excess ** 2 * (problem.frame_weight / problem.frames)[:, None]).sum())

        w = np.clip(start + 0.3 * (np.arange(start.size).reshape(start.shape) % 3 == 1), 0, None)
        self.assertGreater(energy(w), 0.0)
        grad = np.zeros_like(w)
        problem._area_gradient(w, grad)
        h = 1e-4
        for r, k in [(0, 0), (3, 1), (len(rows) // 2, 0), (len(rows) - 1, 1)]:
            up, down = w.copy(), w.copy()
            up[r, k] += h
            down[r, k] -= h
            self.assertAlmostEqual(grad[r, k], (energy(up) - energy(down)) / (2 * h), delta=1e-3 + 1e-2 * abs(grad[r, k]))


if __name__ == "__main__":
    unittest.main()
