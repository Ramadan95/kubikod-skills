"""Scan named mesh pairs on the active Blender timeline in a background process."""
import argparse
import json
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils.bvhtree import BVHTree


def world_bvh(obj, graph):
    evaluated = obj.evaluated_get(graph)
    mesh = evaluated.to_mesh()
    bm = bmesh.new()
    try:
        if mesh is None or len(mesh.polygons) == 0:
            raise ValueError(f"Empty evaluated mesh: {obj.name}")
        bm.from_mesh(mesh)
        bm.transform(evaluated.matrix_world)
        bm.faces.ensure_lookup_table()
        return BVHTree.FromBMesh(bm)
    finally:
        bm.free()
        evaluated.to_mesh_clear()


def run():
    if not bpy.app.background:
        raise RuntimeError("Use a separate Blender background process")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pair", nargs=2, action="append", required=True)
    parser.add_argument("--start", type=int, required=True)
    parser.add_argument("--end", type=int, required=True)
    parser.add_argument("--step", type=int, default=1)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--expect-clear", action="store_true", help="Treat any overlapping face pair as a failed check")
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    if args.step <= 0 or args.end < args.start or any(a == b for a, b in args.pair):
        raise ValueError("Specify distinct objects and a nonempty ascending frame range")
    scene = bpy.context.scene
    names = sorted({name for pair in args.pair for name in pair})
    objects = {name: scene.objects.get(name) for name in names}
    for name, obj in objects.items():
        if obj is None or obj.type != "MESH":
            raise ValueError(f"Missing mesh in current scene: {name}")
    frames = list(range(args.start, args.end + 1, args.step))
    if frames[-1] != args.end:
        frames.append(args.end)
    checks = [{"pair": list(pair), "overlapping_face_pairs_by_frame": {}} for pair in args.pair]
    for frame in frames:
        scene.frame_set(frame)
        graph = bpy.context.evaluated_depsgraph_get()
        trees = {name: world_bvh(obj, graph) for name, obj in objects.items()}
        for check in checks:
            left, right = check["pair"]
            count = len(trees[left].overlap(trees[right]))
            check["overlapping_face_pairs_by_frame"][frame] = count
    for check in checks:
        counts = check["overlapping_face_pairs_by_frame"]
        check["frames_with_surface_contact"] = [f for f, count in counts.items() if count]
        check["maximum_count"] = max(counts.values())
    issue = any(check["maximum_count"] for check in checks)
    report = {"scene": scene.name, "blend": bpy.data.filepath, "fps": scene.render.fps / scene.render.fps_base,
              "frames": frames, "sampling": "integer timeline frames; evaluated world-space surfaces",
              "pairs": checks, "expect_clear": args.expect_clear}
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.expect_clear and issue:
        raise ValueError(f"Surface contacts found; see {args.out}")


if __name__ == "__main__":
    run()
