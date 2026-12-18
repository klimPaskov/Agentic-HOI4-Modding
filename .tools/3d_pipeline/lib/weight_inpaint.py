"""Weight inpainting (Abdrashitov et al. 2023), a start for the humanoid template's weight fit. Numpy and scipy.sparse only, no Blender.

A region's skin weights are rebuilt from the surface around it. Each vertex of the region first asks the source (the vertices outside the
region, or a given `source` skin) for its closest point. Where that point is near (`distance_share` of the height) and the normals agree
(`min_normal_dot`), its weights are accepted. Every other vertex of the region is filled by a harmonic (Laplace) solve over the mesh's
edges, with the accepted and the outside vertices held fixed: one conjugate-gradient solve per bone on a sparse uniform Laplacian. Nothing
dense of (V, V) is built, so a 53,000-vertex mesh costs a few megabytes. The result keeps at most four influences per vertex, rows summing
to 1. `tripo/skin_template.py` fits from this start as well as from the export's own skin and keeps the lower scoring one.
"""

from __future__ import annotations

from typing import Optional, Sequence, Tuple

import numpy as np
from scipy import sparse
from scipy.sparse.linalg import cg
from scipy.spatial import cKDTree

from lib import pdx_deform, stretch_smooth

DISTANCE_SHARE = 0.01  # a closest point farther than this share of the height is not agreed
MIN_NORMAL_DOT = 0.8  # and its normal must lie within about 37 degrees of the vertex's own
MAX_INFLUENCES = 4


def vertex_normals(positions: np.ndarray, triangles: np.ndarray) -> np.ndarray:
    """Area weighted vertex normals, unit length (zero for a vertex no triangle uses)."""

    corners = positions[triangles]
    face = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    out = np.zeros_like(positions, dtype=float)
    for k in range(3):
        np.add.at(out, triangles[:, k], face)
    length = np.linalg.norm(out, axis=1, keepdims=True)
    return np.divide(out, length, out=np.zeros_like(out), where=length > 1e-20)


def laplacian(edges: np.ndarray, count: int) -> sparse.csr_matrix:
    """The uniform graph Laplacian (degree minus adjacency) of undirected `edges` over `count` vertices, sparse."""

    a, b = edges[:, 0], edges[:, 1]
    ones = np.ones(len(edges))
    adjacency = sparse.coo_matrix((np.concatenate([ones, ones]), (np.concatenate([a, b]), np.concatenate([b, a]))), shape=(count, count)).tocsr()
    adjacency.data[:] = 1.0  # a repeated edge counts once
    degree = np.asarray(adjacency.sum(axis=1)).ravel()
    return (sparse.diags(degree) - adjacency).tocsr()


def agreed(mesh: pdx_deform.SkinnedMesh, region: np.ndarray, source: Optional[pdx_deform.SkinnedMesh] = None,
           distance_share: float = DISTANCE_SHARE, min_normal_dot: float = MIN_NORMAL_DOT) -> Tuple[np.ndarray, np.ndarray]:
    """(accepted, nearest): which `region` vertices take the closest source point's weights, and that point's source row for every vertex
    of the region (-1 elsewhere). The source is `source`'s vertices, or the mesh's own vertices outside the region."""

    nearest = np.full(len(mesh.positions), -1, np.int64)
    accepted = np.zeros(len(mesh.positions), bool)
    if source is None:
        source, pool = mesh, np.nonzero(~region)[0]
    else:
        pool = np.arange(len(source.positions))
    rows = np.nonzero(region)[0]
    if not len(pool) or not len(rows):
        return accepted, nearest
    tree = cKDTree(source.positions[pool])
    distance, index = tree.query(mesh.positions[rows])
    nearest[rows] = pool[index]
    own, theirs = vertex_normals(mesh.positions, mesh.triangles)[rows], vertex_normals(source.positions, source.triangles)[nearest[rows]]
    near = distance <= distance_share * max(mesh.height, 1e-9)
    accepted[rows] = near & ((own * theirs).sum(axis=1) >= min_normal_dot)
    return accepted, nearest


def inpaint(mesh: pdx_deform.SkinnedMesh, region_mask: np.ndarray, source: Optional[pdx_deform.SkinnedMesh] = None,
            columns: Optional[Sequence[int]] = None, distance_share: float = DISTANCE_SHARE, min_normal_dot: float = MIN_NORMAL_DOT,
            tolerance: float = 1e-7, max_iterations: int = 2000) -> np.ndarray:
    """(V, B) dense weights: `mesh`'s own skin everywhere outside `region_mask`, the agreed closest-point weights inside it where
    distance and normal agree (`agreed`), and a harmonic fill for the rest of the region. `columns` names the bones the fill may use
    (default all): the others are zeroed in the filled rows. Rows keep at most four influences and sum to 1.

    Vertices at one position (UV and normal seams) are solved as one and share their weights."""

    dense = stretch_smooth.dense_weights(mesh)
    count, bones = dense.shape
    canon = pdx_deform.weld(mesh.positions, max(mesh.height, 1e-6) * 1e-5)
    group = np.zeros(count, bool)
    group[np.unique(canon[np.nonzero(region_mask)[0]])] = True  # a welded group is in the region when any of its vertices is
    region = group[canon]
    accepted, nearest = agreed(mesh, region, source, distance_share, min_normal_dot)
    leader = canon == np.arange(count)  # the solve runs on one vertex per welded group, the others copy it at the end
    accepted &= leader
    source_dense = dense if source is None else stretch_smooth.dense_weights(source)
    fixed = ~(region & leader)
    out = dense.copy()
    take = np.nonzero(accepted)[0]
    out[take] = source_dense[nearest[take]]
    fixed |= accepted
    free = np.nonzero(~fixed)[0]
    if len(free):
        edges = pdx_deform.mesh_edges(mesh)
        lap = laplacian(edges, count)
        known = np.nonzero(fixed)[0]
        # keep only the vertices an edge touches: a stray vertex has no row to solve
        a_ff = lap[free][:, free].tocsr() + sparse.identity(len(free), format="csr") * 1e-9
        a_fk = lap[free][:, known].tocsr()
        use = np.arange(bones) if columns is None else np.asarray(list(columns), np.int64)
        rhs = -(a_fk @ out[known][:, use])
        solved = np.zeros((len(free), bones))
        for k, bone in enumerate(use):
            if not np.any(rhs[:, k]):
                continue
            x, _ = cg(a_ff, rhs[:, k], rtol=tolerance, maxiter=max_iterations) if _cg_has_rtol() else cg(a_ff, rhs[:, k], tol=tolerance, maxiter=max_iterations)
            solved[:, bone] = x
        out[free] = solved
    # a welded group's other vertices copy the group's solved row
    out = out[canon]
    return _four_and_one(out, dense, region)


def _cg_has_rtol() -> bool:
    import inspect

    return "rtol" in inspect.signature(cg).parameters


def _four_and_one(out: np.ndarray, before: np.ndarray, touched: np.ndarray) -> np.ndarray:
    """Rows of the region: negative values cut, the four largest kept, normalised to 1. A row left with no weight keeps its old one.
    Rows outside the region are returned as they were."""

    rows = np.nonzero(touched)[0]
    result = before.copy()
    if not len(rows):
        return result
    part = np.clip(out[rows], 0.0, None)
    order = np.argsort(-part, axis=1)[:, :MAX_INFLUENCES]
    kept = np.zeros_like(part)
    np.put_along_axis(kept, order, np.take_along_axis(part, order, axis=1), axis=1)
    total = kept.sum(axis=1, keepdims=True)
    good = total[:, 0] > 1e-9
    kept[good] /= total[good]
    result[rows[good]] = kept[good]
    return result
