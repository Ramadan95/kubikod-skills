"""Measure directional skin stretch on the same evaluated triangles throughout a Blender clip."""
import argparse
import json
from pathlib import Path
import sys

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fabric_geometry import snapshot


def triangle_ids(raw, count, label):
    if not isinstance(raw, list) or not raw or any(type(i) is not int or not 0 <= i < count for i in raw):
        raise ValueError(f"{label} must contain in-range triangle indices")
    return np.unique(raw)


def material_coordinates(rest):
    edge, other = rest[:, 1] - rest[:, 0], rest[:, 2] - rest[:, 0]
    length = np.linalg.norm(edge, axis=1)
    twice_area = np.linalg.norm(np.cross(edge, other), axis=1)
    usable = (length > 1e-10) & (twice_area > 1e-12) & (
        twice_area > 1e-8 * length * np.linalg.norm(other, axis=1)
    )
    length = length[usable]
    u = np.einsum("ij,ij->i", edge[usable], other[usable]) / length
    h = twice_area[usable] / length
    return usable, length[:, None], u[:, None], h[:, None]


def principal_stretches(posed, length, u, h):
    first = (posed[:, 1] - posed[:, 0]) / length
    second = ((posed[:, 2] - posed[:, 0]) - u * first) / h
    return np.linalg.svd(np.stack([first, second], axis=-1), compute_uv=False)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--object", required=True)
    roi = ap.add_mutually_exclusive_group(required=True)
    roi.add_argument("--group", help="Include triangles whose three vertices belong to this vertex group")
    roi.add_argument("--faces", type=Path, help="JSON array of evaluated triangle IDs on the reference frame")
    ap.add_argument("--track", type=int, nargs="+", help="Also report individual triangles in this region")
    ap.add_argument("--rest", type=int, required=True, help="Frame with the approved neutral pose")
    ap.add_argument("--range", type=int, nargs=2, metavar=("FIRST","LAST"), required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(sys.argv[sys.argv.index("--") + 1:])
    first, last = args.range
    if first > last:
        ap.error("FIRST must be <= LAST")
    scene = bpy.context.scene
    obj = scene.objects[args.object]
    if obj.type != "MESH":
        ap.error("Expected a mesh object")
    scene.frame_set(args.rest)
    graph = bpy.context.evaluated_depsgraph_get()
    unit = scene.unit_settings.scale_length
    rest, faces = snapshot(obj, graph, unit)
    if args.faces:
        ids = triangle_ids(json.loads(args.faces.read_text(encoding="utf-8-sig")), len(faces), "faces")
    else:
        evaluated = obj.evaluated_get(graph)
        group = evaluated.vertex_groups[args.group].index
        mask = np.array([any(g.group == group and g.weight > 0 for g in v.groups) for v in evaluated.data.vertices])
        ids = np.flatnonzero(mask[faces].all(axis=1))
    usable, length, u, h = material_coordinates(rest[faces[ids]])
    excluded = ids[~usable].tolist()
    ids = ids[usable]
    if not len(ids):
        ap.error("No measurable triangles in the specified region")
    tracked = triangle_ids(args.track, len(faces), "track") if args.track else []
    if not np.isin(tracked, ids).all():
        ap.error("A tracked triangle is outside the measurable region")
    indices = np.searchsorted(ids, tracked)
    rows = {}
    for frame in range(first, last + 1):
        scene.frame_set(frame)
        points, current = snapshot(obj, graph, unit)
        if len(points) != len(rest) or not np.array_equal(current, faces):
            raise ValueError(f"Evaluated topology changed at frame {frame}; correspondence lost")
        ratios = principal_stretches(points[faces[ids]], length, u, h)
        high, low = ratios[:, 0], ratios[:, 1]
        rows[frame] = dict(max=float(high.max()), p95=float(np.quantile(high, .95)),
                           min=float(low.min()), p05=float(np.quantile(low, .05)),
                           most_stretched_face=int(ids[high.argmax()]), most_compressed_face=int(ids[low.argmin()]),
                           tracked={int(i): ratios[j].tolist() for i, j in zip(tracked, indices)})
    report = dict(object=obj.name, group=args.group, rest=args.rest, interval=[first,last],
                  triangles=len(ids), excluded_degenerate_faces=excluded, frames=rows)
    args.out.write_text(json.dumps(report, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
