"""Outward normals and UV tangents for the horse, rider and handheld props."""

from __future__ import annotations

import numpy as np


def outward(p, normals, faces):
    """Repair missing normals and those opposed to every incident face before computing tangents."""
    face = np.cross(p[faces[:, 1]] - p[faces[:, 0]], p[faces[:, 2]] - p[faces[:, 0]])
    area = np.linalg.norm(face, axis=1)
    valid = area > 1e-12
    missing = np.linalg.norm(normals, axis=1) < 1e-8
    if missing.any():
        normals = normals.copy()
        normals[missing] = [0., 1., 0.]
        for indices in faces.T:
            fix = valid & missing[indices]
            normals[indices[fix]] = face[fix] / area[fix, None]
    best = np.full(len(p), -np.inf)
    for indices in faces[valid].T:
        np.maximum.at(best, indices, np.sum(normals[indices] * face[valid], axis=1))
    flip = np.isfinite(best) & (best < 0)
    if flip.any():
        normals = normals.copy()
        normals[flip] *= -1
        print(f"Corrected {flip.sum()} inverted vertex normals of {len(p)} before export")
    return normals


def tangents(p, normals, uv, faces):
    a, b = [p[faces[:, i]] - p[faces[:, 0]] for i in (1, 2)]
    u, v = [uv[faces[:, i]] - uv[faces[:, 0]] for i in (1, 2)]
    det = u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0]
    inv = np.divide(1., det, out=np.zeros_like(det), where=np.abs(det) > 1e-14)[:, None]
    t, bvec = np.zeros_like(p), np.zeros_like(p)
    for ix in faces.T:
        np.add.at(t, ix, (a * v[:, 1:] - b * u[:, 1:]) * inv)
        np.add.at(bvec, ix, (b * u[:, :1] - a * v[:, :1]) * inv)
    t -= np.sum(t * normals, axis=1, keepdims=True) * normals
    short = np.linalg.norm(t, axis=1) < 1e-12
    t[short] = np.cross(normals[short], np.eye(3)[np.argmin(np.abs(normals[short]), axis=1)])
    t /= np.linalg.norm(t, axis=1, keepdims=True)
    return np.c_[t, np.where(np.sum(np.cross(normals, t) * bvec, axis=1) < 0, -1., 1.)]
