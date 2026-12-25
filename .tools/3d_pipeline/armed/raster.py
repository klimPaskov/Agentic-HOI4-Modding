"""Draw textured game meshes on the CPU. The nearest front surface wins at each pixel."""

from __future__ import annotations

import numpy as np
from PIL import Image


def covered(q, f, z, k, cull, *, origin=None):
    """Emit triangle and pixel indices, barycentric weights and depth for the covered pixels."""
    x0_, y0_ = (z / 2, z * .93) if origin is None else origin
    x = x0_ + q[:, :, 0] * k
    y = y0_ - q[:, :, 1] * k
    area = (x[:, 1] - x[:, 0]) * (y[:, 2] - y[:, 0]) - (x[:, 2] - x[:, 0]) * (y[:, 1] - y[:, 0])
    on = np.abs(area) > 1e-9
    if cull:
        on &= f[:, 2] > 0

    def bounds(a):
        lower = np.minimum(np.minimum(a[:, 0], a[:, 1]), a[:, 2])
        upper = np.maximum(np.maximum(a[:, 0], a[:, 1]), a[:, 2])
        left = np.clip(np.ceil(lower - .5), 0, z).astype(int)
        right = np.clip(np.floor(upper - .5) + 1, 0, z).astype(int)
        return left, np.maximum(right - left, 0)

    x0, width = bounds(x)
    y0, height = bounds(y)
    n = width * height * on
    ids = np.repeat(np.arange(len(q)), n)
    if not len(ids):
        return ids, ids, np.zeros((0, 3)), np.zeros(0)
    local = np.arange(len(ids)) - np.repeat(np.cumsum(n) - n, n)
    row, col = np.divmod(local, width[ids])
    px, py = x0[ids] + col, y0[ids] + row
    dx, dy = px + .5 - x[ids, 0], py + .5 - y[ids, 0]
    weight1 = (dx * (y[:, 2] - y[:, 0])[ids] - (x[:, 2] - x[:, 0])[ids] * dy) / area[ids]
    weight2 = ((x[:, 1] - x[:, 0])[ids] * dy - dx * (y[:, 1] - y[:, 0])[ids]) / area[ids]
    weight0 = 1 - weight1 - weight2
    inside = (weight0 >= -1e-6) & (weight1 >= -1e-6) & (weight2 >= -1e-6)
    tri = ids[inside]
    bary = np.stack([weight0[inside], weight1[inside], weight2[inside]], 1)
    return tri, py[inside] * z + px[inside], bary, (q[tri, :, 2] * bary).sum(1)


def visible(pixels, depths, buf):
    """Linear depth test. Preserve the last triangle at a tie within the same surface."""
    keep = depths > buf[pixels]
    np.maximum.at(buf, pixels, depths)
    return keep & (depths == buf[pixels])


def surface(V, T, uv, tex, way, z, k, cull, buf, rgb, light):
    q = V[T]
    face = np.cross(q[:, 1] - q[:, 0], q[:, 2] - q[:, 0]) * way
    ids, pixels, weights, depths = covered(q, face, z, k, cull)
    if not len(ids):
        return
    win = visible(pixels, depths, buf)
    triangles, weights, pixels = T[ids[win]], weights[win], pixels[win]
    coords = (uv[triangles] * weights[:, :, None]).sum(1) % 1
    normals = np.zeros_like(V)
    for i in range(3):
        np.add.at(normals, T[:, i], face)
    normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-12)
    nn = (normals[triangles] * weights[:, :, None]).sum(1)
    nn /= np.maximum(np.linalg.norm(nn, axis=1, keepdims=True), 1e-9)
    if not cull:
        nn *= np.where(nn[:, 2:] < 0, -1, 1)
    col = tex[(coords[:, 1] * (tex.shape[0] - 1)).astype(int), (coords[:, 0] * (tex.shape[1] - 1)).astype(int)]
    rgb[pixels] = np.clip(col * (.5 + .6 * np.clip(nn @ light, 0, 1))[:, None], 0, 255)


def raster(parts, yaw, size, H, share=1.75, ss=2, cull=True, back=(96, 104, 84), ground=None, water=False):
    """Parts contain vertices facing +Z, triangles, UVs, the texture and a winding sign."""
    z = size * ss
    k = z / (H * share)
    buf = np.full(z * z, -1e9)
    rgb = np.empty((z * z, 3), dtype=np.uint8)
    rgb[:] = back
    if ground is not None:
        row = round(z * .93 - ground * k)
        if 0 < row < z:
            rgb[row * z:] = (39, 67, 82) if water else (65, 77, 69)
            rgb[row * z:(row + ss) * z] = (135, 192, 202) if water else (142, 155, 132)
    c, s = np.cos(yaw), np.sin(yaw)
    rotation = np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])
    light = np.array([.4, .6, .69])
    for points, *data in parts:
        surface(points @ rotation.T if yaw else points, *data, z, k, cull, buf, rgb, light)
    if water and ground is not None:
        # Side views show the waterline even across the ship. Keep a faint
        # submerged outline so the descent can still be checked below it.
        wet = np.flatnonzero((buf > -1e9) & (np.arange(z * z) >= row * z))
        depth = (wet // z - row) / z
        tint = (.50 + .45 * np.minimum(1., depth / .48))[:, None]
        rgb[wet] = rgb[wet] * (1. - tint) + np.array([39, 67, 82]) * tint
        rgb[wet[wet // z < row + ss]] = (135, 192, 202)
    picture = Image.fromarray(rgb.reshape(z, z, 3))
    return picture.resize((size, size), Image.LANCZOS) if ss != 1 else picture


def shrink(img, most=512):
    """The texture as the game shows it from a distance: a smaller mip level, brightened to what the game's light makes of it."""
    if max(img.size) > most: img = img.resize((most * img.size[0] // max(img.size), most * img.size[1] // max(img.size)), Image.LANCZOS)
    return 255 * (np.asarray(img.convert("RGB")).astype(float) / 255) ** 0.72


def winding(V, T):
    """+1 when the faces look outward in this space: a closed body has a positive volume."""
    q = V[T]; return 1 if np.einsum("ij,ij->i", q[:, 0], np.cross(q[:, 1], q[:, 2])).sum() > 0 else -1
