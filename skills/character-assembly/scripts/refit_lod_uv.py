"""Propose UV corners for changed triangles of one opaque, single-atlas surface in Blender.

Positions have shape (faces, 3, 3), UVs (faces, 3, 2). Reference and LOD positions
must be in the same evaluated pose and coordinate system. Images are uint8 RGB(A),
with row 0 corresponding to V=0 in the supplied UVs. Both maps use the same UVs.
Returns (corner_uv, improved_face_mask). The caller owns mesh editing and tangents.
"""

import numpy as np
from mathutils.bvhtree import BVHTree


def _triangles(values, width):
    array = np.asarray(values, dtype=np.float64)
    if array.ndim != 3 or array.shape[1:] != (3, width) or not np.isfinite(array).all():
        raise ValueError(f"Expected finite triangle corners of shape (faces, 3, {width})")
    return array


def _barycentric(points, faces):
    first = faces[..., 1, :] - faces[..., 0, :]
    second = faces[..., 2, :] - faces[..., 0, :]
    delta = points - faces[..., 0, :]
    dot = lambda x, y: np.sum(x * y, axis=-1)
    aa, ab, bb = dot(first, first), dot(first, second), dot(second, second)
    da, db = dot(delta, first), dot(delta, second)
    determinant = aa * bb - ab * ab
    denominator = np.where(determinant > 0, determinant, 1)
    b = (bb * da - ab * db) / denominator
    c = (aa * db - ab * da) / denominator
    return np.stack((1 - b - c, b, c), axis=-1)


def _pixels(image, uv):
    # Clamp samples to the atlas edges. Use this helper on a non-repeating atlas.
    h, w = image.shape[:2]
    xy = np.clip(uv * [w, h] - 0.5, [0, 0], [w - 1, h - 1])
    lower = np.floor(xy).astype(np.intp)
    x, y = lower[..., 0], lower[..., 1]
    x1, y1 = np.minimum(x + 1, w - 1), np.minimum(y + 1, h - 1)
    fx, fy = (xy - lower)[..., 0, None], (xy - lower)[..., 1, None]
    return ((1 - fy) * ((1 - fx) * image[y, x, :3] + fx * image[y, x1, :3])
            + fy * ((1 - fx) * image[y1, x, :3] + fx * image[y1, x1, :3]))


def refit_lod_uv(source_xyz, source_uv, lod_xyz, lod_uv, color, normal=None):
    """Keep the original UVs unless a candidate improves the sampled atlas match."""
    source_xyz, source_uv = _triangles(source_xyz, 3), _triangles(source_uv, 2)
    lod_xyz, lod_uv = _triangles(lod_xyz, 3), _triangles(lod_uv, 2)
    if len(source_xyz) != len(source_uv) or len(lod_xyz) != len(lod_uv):
        raise ValueError("Each triangle needs three matching UV corners")
    for atlas in (color,) if normal is None else (color, normal):
        if (not isinstance(atlas, np.ndarray) or atlas.dtype != np.uint8 or atlas.ndim != 3
                or atlas.shape[2] not in (3, 4) or min(atlas.shape[:2]) == 0):
            raise ValueError("Expected an 8-bit RGB or RGBA image array")
    for uv in (source_uv, lod_uv):
        if np.any((uv < 0) | (uv > 1)):
            raise ValueError("This recipe supports a single atlas in [0, 1]")

    first, second = source_xyz[:, 1] - source_xyz[:, 0], source_xyz[:, 2] - source_xyz[:, 0]
    area2 = np.linalg.norm(np.cross(first, second), axis=1)
    valid = area2 > 1e-10 * np.linalg.norm(first, axis=1) * np.linalg.norm(second, axis=1)
    source_xyz, source_uv = source_xyz[valid], source_uv[valid]
    if not len(source_xyz):
        raise ValueError("No non-degenerate reference triangles")
    vertices = source_xyz.reshape(-1, 3)
    triangles = np.arange(len(vertices)).reshape(-1, 3)
    tree = BVHTree.FromPolygons(vertices.tolist(), triangles.tolist(), all_triangles=True)
    grid = np.array([[i + .18, j + .18, 4 - i - j + .18]
                     for i in range(5) for j in range(5 - i)]) / 4.54
    result = lod_uv.copy()
    improved = np.zeros(len(lod_uv), dtype=bool)

    for start in range(0, len(lod_uv), 256):
        sl = slice(start, start + 256)
        xyz = lod_xyz[sl]
        probes = np.einsum("pk,fkd->fpd", grid, xyz)
        positions = np.empty_like(probes)
        ids = np.empty(probes.shape[:2], dtype=np.intp)
        for idx in np.ndindex(ids.shape):
            near, _, face, _ = tree.find_nearest(probes[idx])
            positions[idx], ids[idx] = near, face
        bary = np.clip(_barycentric(positions, source_xyz[ids]), 0, 1)
        bary /= bary.sum(axis=-1, keepdims=True)
        ref = np.einsum("fpk,fpkd->fpd", bary, source_uv[ids])
        ref_color = _pixels(color, ref)
        ref_normal = _pixels(normal, ref) if normal is not None else None

        def error(uv):
            probes_uv = np.einsum("pk,fkd->fpd", grid, uv)
            diff = np.abs(ref_color - _pixels(color, probes_uv)).mean(axis=-1)
            if normal is not None:
                diff += .18 * np.abs(ref_normal - _pixels(normal, probes_uv)).mean(axis=-1)
            return diff.mean(axis=1) + .24 * diff.max(axis=1)

        initial = error(lod_uv[sl])
        best = initial.copy()
        for probe in (0, 2, 4, 6, 8, 10, 12, 14):
            donor = ids[:, probe]
            raw = _barycentric(xyz, source_xyz[donor, None])
            limited = np.clip(raw, -2, 3)
            limited -= (limited.sum(axis=-1, keepdims=True) - 1) / 3
            inside = np.maximum(raw, 0)
            inside /= inside.sum(axis=-1, keepdims=True)
            small = np.broadcast_to(.96 / 3 + .04 * np.eye(3), raw.shape)
            for weights in (limited, inside, .83 * inside + .17 / 3, small):
                trial = weights @ source_uv[donor]
                edges = trial[:, 1:] - trial[:, :1]
                area = abs(edges[:, 0, 0] * edges[:, 1, 1] - edges[:, 1, 0] * edges[:, 0, 1])
                valid = (area > 1e-11) & (trial.min(axis=(1, 2)) >= 0) & (trial.max(axis=(1, 2)) <= 1)
                score = error(trial)
                take = valid & (initial > 5) & (score + 1.3 < initial) & (score < best)
                result[sl][take] = trial[take]
                improved[sl][take] = True
                best[take] = score[take]
    return result, improved
