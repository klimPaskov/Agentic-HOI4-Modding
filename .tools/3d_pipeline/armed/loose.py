"""Small separate pieces of a body, such as rivets, buckles and pouches, that leave it in a clip.

A piece counts when its gap to the rest of the body grows by more than 1 cm on a figure of 180 cm, measured from the first frame of idle."""

from pathlib import Path

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree

from lib import pdx_deform as D

ROLES = ("idle", "move", "attack", "defend", "retreat", "death")
HELD = ("Weapon", "Shield", "Arrow", "String", "StringTop", "StringEnd")
LIMIT_CM = 1.0


def loose(folder: Path) -> str:
    """One line that names the pieces, or an empty text."""

    path = min(Path(folder).glob("*.mesh"), key=lambda f: len(f.name))
    mesh = D.load_mesh(path)
    names = np.array([b.split(":")[-1] for b in mesh.bones])
    lead = names[mesh.joints[np.arange(len(mesh.joints)), mesh.weights.argmax(1)]]
    tris = mesh.triangles[~np.isin(lead, HELD)[mesh.triangles].any(1)]
    spot = np.unique(np.round(mesh.positions / mesh.height * 2e4), axis=0, return_inverse=True)[1].ravel()
    edges = spot[np.vstack([tris[:, :2], tris[:, 1:]])]
    size = spot.max() + 1
    graph = coo_matrix((np.ones(len(edges)), edges.T), shape=(size, size))
    piece = connected_components(graph, directed=False)[1][spot[tris[:, 0]]]
    ids, counts = np.unique(piece, return_counts=True)
    small = [(np.unique(tris[piece == i]), tris[piece != i]) for i, n in zip(ids, counts) if 4 <= n < counts.max()]
    share = np.array([[2, 2, 2], [4, 1, 1], [1, 4, 1], [1, 1, 4]]) / 6
    rest: dict = {}
    worst: dict = {}
    for role in ROLES:
        clip = path.with_name(f"{path.stem}_{role}.anim")
        if not clip.is_file():
            continue
        frames = D.skinning_matrices(mesh, D.load_anim(clip))
        for frame in np.linspace(0, len(frames) - 1, 5).astype(int):
            points = D.skin(mesh, frames[frame])
            for number, (own, others) in enumerate(small):
                reach = np.ptp(points[own], axis=0).max() + mesh.height * 0.12
                body = np.vstack([points[np.unique(others)], np.einsum("gc,tcd->tgd", share, points[others]).reshape(-1, 3)])
                body = body[(np.abs(body - points[own].mean(0)) < reach).all(1)]
                gap = cKDTree(body).query(points[own])[0].min() / mesh.height * 180 if len(body) else 99.0
                grown = gap - rest.setdefault(number, gap)
                worst[number] = max(worst.get(number, (0.0, "")), (grown, role))
    away = sorted((w for w in worst.values() if w[0] > LIMIT_CM), reverse=True)
    return f"{len(away)} loose pieces leave the body: " + ", ".join(f"{g:.1f} cm in {m}" for g, m in away) if away else ""
