"""A small picture of game meshes: every pixel takes its own point of the texture, nearest surface wins, back faces stay out as in the game."""
import numpy as np
from PIL import Image


def covered(q, f, z, k, cull):
    """Every pixel that a triangle covers: the triangle, the pixel, the three shares of its corners there, and the depth."""
    x, y = z / 2 + q[:, :, 0] * k, z * .93 - q[:, :, 1] * k; area = (x[:, 1] - x[:, 0]) * (y[:, 2] - y[:, 0]) - (x[:, 2] - x[:, 0]) * (y[:, 1] - y[:, 0]); on = np.abs(area) > 1e-9
    if cull: on &= f[:, 2] > 0
    x0, x1 = np.clip(np.ceil(x.min(1) - .5), 0, z).astype(int), np.clip(np.floor(x.max(1) - .5) + 1, 0, z).astype(int); y0, y1 = np.clip(np.ceil(y.min(1) - .5), 0, z).astype(int), np.clip(np.floor(y.max(1) - .5) + 1, 0, z).astype(int); w, h = np.maximum(x1 - x0, 0), np.maximum(y1 - y0, 0); n = w * h * on; ids = np.repeat(np.arange(len(q)), n)
    if not len(ids): return ids, ids, np.zeros((0, 3)), np.zeros(0)
    at = np.arange(len(ids)) - np.repeat(np.cumsum(n) - n, n); px, py = x0[ids] + at % w[ids], y0[ids] + at // w[ids]; X, Y = px + .5, py + .5; a, b, A = x[ids], y[ids], area[ids]
    b1 = ((X - a[:, 0]) * (b[:, 2] - b[:, 0]) - (a[:, 2] - a[:, 0]) * (Y - b[:, 0])) / A; b2 = ((a[:, 1] - a[:, 0]) * (Y - b[:, 0]) - (X - a[:, 0]) * (b[:, 1] - b[:, 0])) / A; b0 = 1 - b1 - b2; e = -1e-6; inside = (b0 >= e) & (b1 >= e) & (b2 >= e)
    ids, px, py, B = ids[inside], px[inside], py[inside], np.stack([b0, b1, b2], 1)[inside]; return ids, py * z + px, B, (q[ids, :, 2] * B).sum(1)


def raster(parts, yaw, size, H, share=1.75, ss=2, cull=True, back=(96, 104, 84)):
    """parts: (points facing +Z, triangles, uv per point, texture array, way of the winding +1 or -1)."""
    z = size * ss; c, s = np.cos(yaw), np.sin(yaw); R = np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]]); k = z / (H * share); buf = np.full(z * z, -1e9); rgb = np.tile(np.array(back, float), (z * z, 1)); light = np.array([.4, .6, .69])
    for V, T, uv, tex, way in parts:
        W = V @ R.T; q = W[T]; f = np.cross(q[:, 1] - q[:, 0], q[:, 2] - q[:, 0]) * way; N = np.zeros_like(W); [np.add.at(N, T[:, i], f) for i in range(3)]; N /= np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-12)
        ids, p, B, d = covered(q, f, z, k, cull)
        if not len(ids): continue
        o = np.argsort(d, kind="stable"); last = np.full(z * z, -1); last[p[o]] = o; win = last[last >= 0]; win = win[d[win] > buf[p[win]]]
        ids, B, p = ids[win], B[win], p[win]; buf[p] = d[win]; u = (uv[T[ids]] * B[:, :, None]).sum(1) % 1; nn = (N[T[ids]] * B[:, :, None]).sum(1); nn /= np.maximum(np.linalg.norm(nn, axis=1, keepdims=True), 1e-9)
        if not cull: nn *= np.where(nn[:, 2:] < 0, -1, 1)
        col = tex[(u[:, 1] * (tex.shape[0] - 1)).astype(int), (u[:, 0] * (tex.shape[1] - 1)).astype(int)]; rgb[p] = np.clip(col * (.5 + .6 * np.clip(nn @ light, 0, 1))[:, None], 0, 255)
    return Image.fromarray(rgb.reshape(z, z, 3).astype(np.uint8)).resize((size, size), Image.LANCZOS)


def shrink(img, most=512):
    """The texture as the game shows it from a distance: a smaller mip level, brightened to what the game's light makes of it."""
    if max(img.size) > most: img = img.resize((most * img.size[0] // max(img.size), most * img.size[1] // max(img.size)), Image.LANCZOS)
    return 255 * (np.asarray(img.convert("RGB")).astype(float) / 255) ** 0.72


def winding(V, T):
    """+1 when the faces look outward in this space: a closed body has a positive volume."""
    q = V[T]; return 1 if np.einsum("ij,ij->i", q[:, 0], np.cross(q[:, 1], q[:, 2])).sum() > 0 else -1
