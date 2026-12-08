"""Tests on evaluated cloth triangles in world metres, shared by assembly and motion checks."""
import numpy as np
from mathutils.bvhtree import BVHTree


def snapshot(obj, graph, metres_per_unit):
    evaluated = obj.evaluated_get(graph)
    mesh = evaluated.to_mesh()
    try:
        mesh.calc_loop_triangles()
        if not len(mesh.loop_triangles):
            raise ValueError(f"No evaluated triangles: {obj.name}")
        xyz = np.empty(len(mesh.vertices) * 3, np.float32)
        mesh.vertices.foreach_get("co", xyz)
        transform = np.asarray(evaluated.matrix_world)
        xyz = (xyz.reshape(-1, 3) @ transform[:3, :3].T + transform[:3, 3]) * metres_per_unit
        faces = np.empty(len(mesh.loop_triangles)*3, np.int32)
        mesh.loop_triangles.foreach_get("vertices", faces)
        if not np.isfinite(xyz).all() or not np.isfinite(metres_per_unit) or metres_per_unit <= 0:
            raise ValueError("Invalid world coordinates or unit scale")
        return xyz, faces.reshape(-1, 3)
    finally:
        evaluated.to_mesh_clear()


def cross_vectors(triangles):
    return np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])


def plane_interval(points, signed, direction):
    """Projection bounds of triangle/plane cuts onto the planes' common line."""
    along = np.einsum("ijk,ik->ij", points, direction)
    lo = np.full(len(along), np.inf)
    hi = np.full(len(along), -np.inf)
    for i, j in ((0, 1), (1, 2), (2, 0)):
        d0, d1 = signed[:, i], signed[:, j]
        cut = (d0*d1 <= 0) & (d0 != d1)
        t = np.divide(d0, d0-d1, out=np.zeros_like(d0), where=cut)
        hit = along[:, i] + t*(along[:, j]-along[:, i])
        lo = np.where(cut, np.minimum(lo, hit), lo)
        hi = np.where(cut, np.maximum(hi, hit), hi)
    return lo, hi


def proper_crossings(points, faces, epsilon=1e-6):
    tree = BVHTree.FromPolygons(points.tolist(), faces.tolist(), all_triangles=True)
    pairs = np.asarray(tree.overlap(tree), dtype=np.int32).reshape(-1, 2)
    # A transverse crossing needs vertices strictly on both sides of both
    # planes and a positive-length common segment. This excludes seams and
    # mere contact without excluding a real crossing away from a common vertex.
    pairs = np.unique(np.sort(pairs[pairs[:, 0] != pairs[:, 1]], axis=1), axis=0)
    hits = []
    for start in range(0, len(pairs), 16384):
        batch = pairs[start:start+16384]
        a, b = points[faces[batch[:, 0]]], points[faces[batch[:, 1]]]
        na, nb = cross_vectors(a), cross_vectors(b)
        na /= np.maximum(np.linalg.norm(na, axis=1, keepdims=True), 1e-30)
        nb /= np.maximum(np.linalg.norm(nb, axis=1, keepdims=True), 1e-30)
        da = np.einsum("ijk,ik->ij", a-b[:, :1], nb)
        db = np.einsum("ijk,ik->ij", b-a[:, :1], na)
        cut = (da.min(1) < -epsilon) & (da.max(1) > epsilon) & (db.min(1) < -epsilon) & (db.max(1) > epsilon)
        if not cut.any():
            continue
        line = np.cross(na[cut], nb[cut])
        line /= np.maximum(np.linalg.norm(line, axis=1, keepdims=True), 1e-30)
        alo, ahi = plane_interval(a[cut], da[cut], line)
        blo, bhi = plane_interval(b[cut], db[cut], line)
        hits.append(batch[cut][np.minimum(ahi, bhi)-np.maximum(alo, blo) > epsilon])
    return np.concatenate(hits) if hits else np.empty((0, 2), dtype=np.int32)


def measure(state, reference=None):
    points, faces = state
    pairs = proper_crossings(points, faces)
    areas = np.linalg.norm(cross_vectors(points[faces]), axis=1)*0.5
    if not (areas > 1e-12).any():
        raise ValueError("No measurable cloth surface in this state")
    row = {"triangles": len(faces), "crossing_pairs": len(pairs), "affected_triangles": int(np.unique(pairs).size),
           "sample_triangle_pairs": pairs[:24].tolist(), "degenerate_triangles": int((areas <= 1e-12).sum())}
    if reference is None:
        return row
    base, base_faces = reference
    if not np.array_equal(base_faces, faces) or len(points) != len(base):
        row["area_change"] = {"status": "unverified", "reason": "Triangulation changed"}
        return row
    old = np.linalg.norm(cross_vectors(base[faces]), axis=1)*0.5
    valid = old > 1e-12
    if not valid.any():
        row["area_change"] = {"status": "unverified", "reason": "No measurable reference triangles"}
        return row
    ids = np.flatnonzero(valid)
    ratio = areas[valid] / old[valid]
    flagged = ids[(ratio < .5) | (ratio > 2)]
    row["area_change"] = {"triangles_compared": len(ids), "below_half": int((ratio < .5).sum()),
                          "above_double": int((ratio > 2).sum()), "sample_outliers": flagged[:24].tolist()}
    return row
