"""Motion corrections for a soldier carrying a rifle. +Z is forward, +Y is up.

Use the actual ankle height and limb lengths, so a change of proportions
does not put a boot underground or make the supporting leg unreachable.
"""

import numpy as np
from scipy.spatial.transform import Rotation


def settle_side(b, frames):
    """As the shoulders roll, let the shooting arm fall open and the bent knee turn out."""
    arm, fore, hand, hip, shin = [b.i["Right" + suffix] for suffix in ("Arm", "ForeArm", "Hand", "UpLeg", "Leg")]
    at = frames[-1]
    across = at[hip][:3, 3] - at[b.i["LeftUpLeg"]][:3, 3]
    footward = at[b.i["Hips"]][:3, 3] - at[b.i["Neck"]][:3, 3]
    side = np.sign(np.cross(footward, across)[1])
    upper = at[fore][:3, 3] - at[arm][:3, 3]
    lower = at[hand][:3, 3] - at[fore][:3, 3]
    # Turn towards extension in the ground plane without passing the straight arm.
    cross = np.cross(lower, upper)[1]
    elbow = np.degrees(np.arctan2(cross, lower[[0, 2]] @ upper[[0, 2]]))
    elbow = np.sign(elbow) * np.clip(abs(elbow) - 30, 0, 72)

    def yaw(pose, bone, degrees):
        pivot = pose[bone][:3, 3].copy()
        b.turn(pose, bone, pivot, Rotation.from_euler("y", degrees, degrees=True).as_matrix())

    for u, pose in zip(np.linspace(0, 1, len(frames)), frames):
        leg = ramp((u - .30) / .37)
        yaw(pose, hip, side * 25 * leg)
        yaw(pose, shin, -side * 19 * leg)
        yaw(pose, fore, elbow * ramp((u - .35) / .39))


def ramp(t):
    x = np.clip(t, 0., 1.)
    return x * x * (3 - 2 * x)


def foot_path(phase):
    """Travel at ground speed in stance, then recover with continuous position and velocity."""
    contact = 0.445
    stride = 0.41
    lead = 0.161
    if phase < contact:
        u = phase / contact
        pitch = -6 * (1 - ramp(u / 0.22)) + 31 * ramp((u - 0.63) / 0.37)
        return lead - u * stride, 0., pitch
    u = (phase - contact) / (1 - contact)
    travel = lead - stride + stride * (ramp(u) - (1 - contact) / contact * (u - ramp(u)))
    lift = 0.073 * np.sin(np.pi * u) ** 1.4
    pitch = 31 + 13 * ramp(u / 0.29) - 50 * ramp((u - 0.27) / 0.62)
    return travel, lift, pitch


def set_boot(b, pose, side, sign, phase, sole):
    """Roll the shoe from heel to toe, finding the ground on the mesh before solving the knee."""
    foot, toe = b.i[side + "Foot"], b.i[side + "ToeBase"]
    step, lift, pitch = foot_path(phase)
    tilt = Rotation.from_euler("x", pitch, degrees=True).as_matrix()
    ankle = -float(np.min(sole @ tilt[1])) + lift * b.H
    target = np.array([sign * 0.064 * b.H, ankle, step * b.H])
    b.reach(pose, side + "UpLeg", side + "Leg", side + "Foot", target, np.array([sign * .12, 0., 1.]))
    pose[foot] = pose[foot].copy()
    pose[foot][:3, :3] = tilt @ b.rest[foot][:3, :3]
    pose[toe] = pose[foot] @ b.ib[foot] @ b.rest[toe]


def low_run(b, frames):
    """Keep the original upper-body action. A short low stride replaces the high knee lift."""
    sides = ("Left", "Right")
    soles = {}
    for side in sides:
        mask = np.isin(b.lead, [b.i[side + suffix] for suffix in ("Foot", "ToeBase")])
        soles[side] = b.P[mask] - b.pos(side + "Foot")
    for t, pose in zip(np.linspace(0, 1, len(frames)), frames):
        rise = np.cos(4 * np.pi * (t + 0.025))
        hips = pose[b.i["Hips"]][:3, 3]
        offset = np.array([0., (0.879 + .021 * rise) * b.pos("Hips")[1] - hips[1], -hips[2]])
        for i in range(len(pose)):
            pose[i] = pose[i].copy()
            pose[i][:3, 3] += offset
        for side, sign, phase in (("Left", 1, t), ("Right", -1, t + .5)):
            set_boot(b, pose, side, sign, phase % 1., soles[side])


def release(b, frames, first_free, interpolate):
    """Unwind the elbow and wrist from the grip over a few frames as the shoulders fall."""
    held = frames[first_free - 1]
    duration = 7
    for i, pose in enumerate(frames[first_free:first_free + duration], 1):
        alpha = ramp(i / duration)
        for side in ("Left", "Right"):
            # Keep each bone length fixed and blend in the parent's current space.
            old = {j: pose[j] for j in (b.i[side + name] for name in ("Shoulder", "Arm", "ForeArm", "Hand"))}
            for suffix in ("Arm", "ForeArm", "Hand"):
                j = b.i[side + suffix]
                parent = b.par[j]
                fixed = np.linalg.inv(held[parent]) @ held[j]
                free = np.linalg.inv(old[parent]) @ old[j]
                free[:3, :3] = interpolate(fixed[:3, :3], free[:3, :3], alpha)
                pose[j] = pose[parent] @ free


def lift_hips(body, pose, amount):
    """Raise the pelvis without shifting either planted ankle or turning a sole."""
    high = [m.copy() for m in pose]
    for matrix in high:
        matrix[1, 3] += body.H * amount
    for side in ("Left", "Right"):
        hip, knee, foot = (side + name for name in ("UpLeg", "Leg", "Foot"))
        upper, lower, end = (pose[body.i[q]][:3, 3] for q in (hip, knee, foot))
        body.reach(high, hip, knee, foot, end, lower - (upper + end) / 2)
        if np.linalg.norm(high[body.i[foot]][:3, 3] - end) > .002 * body.H:
            return None
    return high


def crouch_height(body, frames):
    """Use a shallower crouch when armour collapses around a deeply flexed joint."""
    from check_unit_files import load_calibration
    from lib import pdx_deform

    limits = load_calibration()
    if not limits:
        return 0.
    edges = pdx_deform.mesh_edges(body.mesh)
    edges = edges[body.flesh[edges].all(1)]
    a, b = edges.T
    rest = np.linalg.norm(body.P[a] - body.P[b], axis=1)
    margin = pdx_deform.SIGNIFICANT_SHARE * body.H

    def score(pose):
        moved = body.skin(pose)
        distance = np.linalg.norm(moved[a] - moved[b], axis=1)
        short = (distance < rest * pdx_deform.SQUASH_RATIO) & (rest - distance > margin)
        long = (distance > rest * pdx_deform.STRETCH_RATIO) & (distance - rest > margin)
        return max(short.mean() / limits["squashed_share"], long.mean() / limits["stretched_share"])

    sample = [frames[i] for i in np.linspace(0, len(frames) - 1, 5).round().astype(int)]
    original = max(map(score, sample))
    if original <= .96:
        return 0.
    best, rise = original, 0.
    for up in (.025, .05, .075, .10, .12):
        poses = [lift_hips(body, pose, up) for pose in sample]
        if any(pose is None for pose in poses):
            break
        value = max(map(score, poses))
        if value < best:
            best, rise = value, up
        if best <= .94:
            break
    if rise:
        corrected = [lift_hips(body, pose, rise) for pose in frames]
        if all(pose is not None for pose in corrected):
            frames[:] = corrected
            return 100 * rise
    return 0.
