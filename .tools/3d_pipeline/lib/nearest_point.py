"""The smallest distance between two point sets with a k-d tree (SciPy), kept out of `static_kinds.py` because that module
runs in Blender's own Python, which has NumPy and no SciPy. Only the checker, run by the kit's own Python, imports this."""

from __future__ import annotations

import numpy as np
from scipy.spatial import cKDTree


def smallest_distance(a: np.ndarray, b: np.ndarray) -> float:
    """The smallest distance from any point of `a` to its nearest point of `b`, exactly."""

    return float(cKDTree(np.asarray(b, float)).query(np.asarray(a, float), k=1)[0].min())
