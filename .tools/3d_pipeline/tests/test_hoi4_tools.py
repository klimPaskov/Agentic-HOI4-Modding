"""Boundary between direct game-file jobs, headless Blender and the installed add-on."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib import hoi4_tools, pdx_binary, pdx_write


class FileOperations(unittest.TestCase):
    def test_explicit_missing_checkout_does_not_silently_change_exporters(self):
        with tempfile.TemporaryDirectory() as work, patch.dict(os.environ, {hoi4_tools.SETTING: work}):
            with self.assertRaisesRegex(ValueError, "worker.py"):
                hoi4_tools.worker()

    def test_roundtrip_is_identical_for_new_files_and_standalone_installs(self):
        node = pdx_binary.PdxNode("File", 0, {"pdxasset": [1, 0]})
        node.children.append(pdx_binary.PdxNode("sample", 1, {"ix": [0], "p": [-.5, 0., 1.], "n": ["wing"]}))
        with patch.object(hoi4_tools, "worker", return_value=None):
            data = pdx_write.dump(node)
        self.assertEqual(pdx_write.dump(node), data)
        self.assertEqual(pdx_write.dump(pdx_binary.parse(data)), data)
        with self.assertRaises(pdx_binary.PdxFormatError):
            pdx_binary.parse(data[:-3])

    def test_invalid_export_does_not_replace_an_existing_file(self):
        codec = Mock()
        codec.dump.side_effect = ValueError("untyped samples")
        with tempfile.TemporaryDirectory() as work, patch.object(hoi4_tools, "worker", return_value=codec):
            path = Path(work) / "sentry.anim"
            path.write_bytes(b"original")
            with self.assertRaisesRegex(ValueError, "untyped"):
                pdx_write.write(path, pdx_binary.PdxNode("File", 0))
            self.assertEqual(path.read_bytes(), b"original")

    def test_motion_retains_a_scale_change_and_the_starting_pose(self):
        from lib import pdx_deform as deform

        rows = [[([k, 0, 0], [0, 0, 0, 1], 1. + k / 4)] for k in range(3)]
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "move.anim"
            pdx_write.write_animation(path, 30, ["root"], rows)
            clip = deform.load_anim(path)
            self.assertEqual((clip.fps, clip.frames), (30., 3))
            self.assertEqual(clip.channels["root"]["s"].tolist(), [1., 1.25, 1.5])
            self.assertEqual(clip.channels["root"]["t"][:, 0].tolist(), [0., 1., 2.])

    def test_explicit_marker_needs_no_inverse_but_skin_must_have_one(self):
        import numpy as np
        from lib import pdx_deform as deform

        bind = np.stack([np.eye(4), np.zeros((4, 4))])
        mesh = deform.SkinnedMesh(np.ones((1, 3)), np.empty((0, 3)), np.array([[0, -1, -1, -1]]),
                                  np.array([[1., 0, 0, 0]]), ["body", "socket"], [-1, 0], bind)
        keys = {"q": np.array([[0., 0, 0, 1]]), "s": np.array([1.]), "t": np.array([[1., 0, 0]])}
        clip = deform.Animation(30., 1, {"socket": keys})
        transforms = deform.skinning_matrices(mesh, clip)
        np.testing.assert_allclose(deform.skin(mesh, transforms[0]), mesh.positions)
        mesh.joints[0, 0] = 1
        with self.assertRaisesRegex(ValueError, "socket has a singular"):
            deform.skinning_matrices(mesh, clip)

    def test_preview_keeps_source_samples_and_names_the_correct_rig(self):
        settings = SimpleNamespace(fps=24, fps_base=1.)
        app = SimpleNamespace(context=SimpleNamespace(scene=SimpleNamespace(render=settings)))
        codec = Mock()
        codec.read.return_value.child.return_value.properties = {"fps": [29.97]}
        backend, rig = Mock(), object()
        with patch.object(hoi4_tools, "package", return_value="hoi4_blender_tools"), \
                patch.object(hoi4_tools, "worker", return_value=codec), patch.dict(sys.modules, bpy=app):
            hoi4_tools.import_clip(backend, "idle.anim", rig)
            hoi4_tools.export_clip(backend, "move.anim", rig, 1, 45, 30)
        self.assertAlmostEqual(settings.fps / settings.fps_base, 29.97)
        backend.import_animfile.assert_called_once_with("idle.anim", frame_start=1, target=rig)
        backend.export_animfile.assert_called_once_with("move.anim", frame_start=1, frame_end=45, uniform_scale=True,
                                                        target=rig, fps=30)


if __name__ == "__main__":
    unittest.main()
