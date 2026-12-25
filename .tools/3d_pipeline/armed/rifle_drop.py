"""Compare short, rotating rifle drops against the moving soldier."""

from itertools import product

import numpy as np
from scipy.spatial import cKDTree
from scipy.spatial.transform import Rotation


UP = np.array([0., 1., 0.])



def landing_rotation(start, direction, top, angles):
    """Land on the nearer broad face of the stock, along the ground."""
    side = np.cross(direction, top)
    side /= np.linalg.norm(side)
    local = np.stack([direction, np.cross(side, direction), side])
    along = np.column_stack([np.sin(angles), np.zeros_like(angles), np.cos(angles)])
    end = np.stack([along, np.cross(UP, along), np.broadcast_to(UP, along.shape)], axis=2)
    if (start @ side) @ UP < 0:
        end[:, :, 1:] *= -1
    return Rotation.from_matrix(end @ local @ start.T).as_rotvec()


def candidates(start, line, top, centre, speed, shape, seconds, gravity):
    """Rotate about the centre of mass as gravity takes over, slowing on contact."""
    points = np.array(list(product([-.28, -.33, -.38, .36, .41], [.38, .46, .54, .62], [-20., -8., 4., 16., 28.])))
    vectors = landing_rotation(start, line, top, np.deg2rad(points[:, 2]))
    end = Rotation.from_rotvec(vectors).as_matrix() @ start
    ground = -np.min(end[:, 1] @ shape.T, axis=1) + .002
    duration = (speed + np.sqrt(speed ** 2 + 2 * gravity * np.maximum(.01, centre[1] - ground))) / gravity
    fraction = np.minimum(1., seconds[None, :] / duration[:, None])
    turns = fraction * (1.25 - .25 * fraction)
    delta = (turns[:, :, None] * vectors[:, None, :]).reshape(-1, 3)
    rotations = Rotation.from_rotvec(delta).as_matrix().reshape(len(points), len(seconds), 3, 3) @ start
    offset = np.column_stack([points[:, 0], np.zeros(len(points)), points[:, 1]]) - centre
    offset[:, 1] = 0.
    positions = centre + offset[:, None] * fraction[:, :, None]
    time = duration[:, None] * fraction
    positions[:, :, 1] += speed * time - .5 * gravity * time ** 2
    floor = -np.min(rotations[:, :, 1] @ shape.T, axis=-1)
    positions[:, :, 1] = np.maximum(positions[:, :, 1], floor + .002)
    cost = np.linalg.norm(offset, axis=1) + .068 * np.linalg.norm(vectors, axis=1)
    return rotations, positions, cost


def select_path(b, frames, shape, rotations, positions, cost):
    """Compare clearance for every in-flight pose and every body pose after impact."""
    probe = shape[::max(1, len(shape)//100)]
    for k, frame in enumerate(frames):
        body = b.skin(frame)[b.flesh] / b.H
        index = min(k, positions.shape[1] - 1)
        cloud = probe @ rotations[:, index].transpose(0, 2, 1) + positions[:, index, None]
        tree = cKDTree(body)
        dist = tree.query(cloud, distance_upper_bound=.034)[0]
        penalty = np.maximum(0., .028 - dist)
        cost += 20 * penalty.max(1) + 60 * penalty.mean(1)
    return clear_release(b, frames, rotations, positions, cost)


def clear_release(b, frames, rotations, positions, cost):
    """Distinguish a near miss from a stock crossing the hand as the fingers open."""
    from tripo.clip_check import points_inside_skin

    steel = b.lead == b.i["Weapon"]
    faces = b.mesh.triangles
    stock = b.P[steel]
    samples = np.vstack([stock, b.P[faces[steel[faces].all(1)]].mean(1)])
    samples = (samples[::max(1, len(samples) // 500)] - stock.mean(0)) / b.H
    surface = faces[b.flesh[faces].all(1)]
    # At the instant of release the fist is still closing around the stock.
    # Measure the next four frames in the same space as the exported skin.
    poses = {i: b.skin(frames[i]) / b.H for i in range(1, min(5, positions.shape[1]))}
    best = None
    for candidate in np.argsort(cost)[:10]:
        score = cost[candidate]
        if best and score >= best[0]:
            break
        for i, body in poses.items():
            probe = samples @ rotations[candidate, i].T + positions[candidate, i]
            score += 60 * points_inside_skin(probe, body, surface).mean()
            if best and score >= best[0]:
                break
        if not best or score < best[0]:
            best = (score, candidate)
    return best[1]


def drop(b, gun, frames, first_free, fps):
    """Choose one continuous flight, then keep the resting weapon fixed in world space."""
    bone = b.i["Weapon"]
    vertices = b.P[b.lead == bone]
    centre = vertices.mean(0)
    shape = (vertices - centre) / b.H
    held = frames[first_free - 1][bone] @ b.ib[bone]
    prev = frames[first_free - 2][bone] @ b.ib[bone]
    origin = np.append(centre, 1.)
    pos = (held @ origin)[:3] / b.H
    speed = np.clip(((held - prev) @ origin)[1] * fps / b.H, -.85, 0.)
    rest = frames[first_free:]
    seconds = np.arange(1, min(len(rest), round(.6 * fps)) + 1) / fps
    gravity = 9.81 * gun.units_per_metre / b.H
    rot, path, cost = candidates(held[:3, :3], gun.line, gun.top, pos, speed, shape, seconds, gravity)
    best = select_path(b, rest, shape, rot, path, cost)
    for k, frame in enumerate(rest):
        idx = min(k, len(seconds) - 1)
        transform = np.eye(4)
        transform[:3, :3] = rot[best, idx]
        transform[:3, 3] = b.H * path[best, idx] - transform[:3, :3] @ centre
        frame[bone] = transform @ b.rest[bone]
