"""hand_pictures.py <folder with body and gun apart> <out.png> [size]: both hands with the gun, from four sides round it, in every clip.

Only the hand, its cuff and the gun are drawn, so nothing stands in front. A fist is closed when fingers and thumb go round the wood in the four views
together: one view alone always shows a side where the fingers only begin."""

import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

sys.path[:0] = [str(Path(__file__).resolve().parents[1])]
import raster as RA
from lib import pdx_binary as B, pdx_deform as D

ROLES = ("idle", "move", "attack", "defend", "retreat", "death")
SIDES = ("Right", "Left")
FLIP = np.array([1, 1, -1])  # the game's space is mirrored


def load(path, picture):
    mesh = D.load_mesh(path); uv = np.vstack([np.array(x.properties["u0"]).reshape(-1, 2) for s in B.read(path).child("object").children for x in s.children if x.name == "mesh"]); V = mesh.positions * FLIP
    return mesh, (uv, RA.shrink(Image.open(picture), 2048), RA.winding(V - V.mean(0), mesh.triangles))


def views(hand, gun, middle, along, arm, size, wide):
    """Four pictures round the gun, the first one from where the forearm comes."""
    along = along / np.linalg.norm(along); first = arm - (arm @ along) * along; first /= np.linalg.norm(first); second = np.cross(along, first)
    for a in np.radians((45, 135, 225, 315)):
        z = first * np.cos(a) + second * np.sin(a); R = np.stack([np.cross(along, z), along, z])
        yield RA.raster([((V - middle) @ R.T + [0, wide * 0.5, 0], *rest) for V, *rest in (hand, gun)], 0.0, size, wide, 1.0)


def main():
    folder, size = Path(sys.argv[1]), int(sys.argv[3]) if len(sys.argv) > 3 else 260; path = min(folder.glob("*.mesh"), key=lambda f: len(f.name)); m, (uv, tex, way) = load(path, folder / f"{path.stem}_diffuse.dds"); g, gun = load(folder / f"{path.stem}_weapon.mesh", folder / "weapon.png")
    bones = [b.split(":")[-1] for b in m.bones]; bind = np.linalg.inv(m.inverse_bind); lead = np.array(bones)[m.joints[np.arange(len(m.positions)), m.weights.argmax(1)]]; iw = bones.index("Weapon")
    sheet = Image.new("RGB", (size * 8, (size + 16) * len(ROLES))); pen = ImageDraw.Draw(sheet)
    for row, role in enumerate(ROLES):
        M = D.skinning_matrices(m, D.load_anim(folder / f"{path.stem}_{role}.anim"))[0]; X = D.skin(m, M) * FLIP; hang = M[iw] @ bind[iw]; W = (g.positions @ hang[:3, :3].T + hang[:3, 3]) * FLIP; along = np.linalg.svd(W - W.mean(0), full_matrices=False)[2][0]
        at = lambda bone, M=M: (M[bones.index(bone)] @ bind[bones.index(bone)])[:3, 3] * FLIP
        for h, side in enumerate(SIDES):
            own = lead == side + "Hand"; T = m.triangles[own[m.triangles].all(1)]; hand = (X, T, uv, tex, way)
            for v, picture in enumerate(views(hand, (W, g.triangles, *gun), np.median(X[own], 0), along, at(side + "ForeArm") - at(side + "Hand"), size, 0.12 * m.height)):
                x, y = (h * 4 + v) * size, row * (size + 16); sheet.paste(picture, (x, y + 16)); pen.text((x + 4, y + 2), f"{role}, {side.lower()} hand, side {v + 1} of 4", fill=(255, 255, 120))
    sheet.save(sys.argv[2]); print(sys.argv[2], sheet.size)


if __name__ == "__main__": main()
