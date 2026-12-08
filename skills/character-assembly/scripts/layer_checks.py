"""Optional measurements on evaluated geometry during GLB clip replay (metres)."""
import math
from statistics import median

import numpy as np
from mathutils import Vector


def validate(p):
    for rule in p.get("layers", []):
        common = {"clip", "frames", "kind", "mesh"}
        kinds = {"prop_extent": {"min_m", "max_m"},
                 "sleeve_clearance": {"body", "axis", "levels", "rays", "min_m", "max_m"}}
        kind = rule["kind"]
        if kind not in kinds or set(rule) != common | kinds[kind]:
            raise ValueError(f"Unknown or missing layer rule fields: {rule}")
        if rule["clip"] not in p["clips"] or not isinstance(rule["mesh"], str) or not rule["mesh"]:
            raise ValueError(f"Unknown clip or invalid mesh: {rule}")
        frames = rule["frames"]
        if len(frames) != 2 or not all(type(f) is int for f in frames) or frames[0] > frames[1]:
            raise ValueError(f"Invalid frame range: {frames}")
        lo, hi = rule["min_m"], rule["max_m"]
        if not all(type(v) in (int, float) and math.isfinite(v) for v in (lo, hi)) or lo > hi:
            raise ValueError("Expected finite ascending bounds in metres")
        if kind == "sleeve_clearance":
            if (rule["body"] == rule["mesh"] or len(rule["axis"]) != 2 or len(set(rule["axis"])) != 2
                    or type(rule["rays"]) is not int or not 4 <= rule["rays"] <= 128
                    or not rule["levels"] or not all(0 < v < 1 for v in rule["levels"])):
                raise ValueError(f"Invalid sleeve axis or sections: {rule}")


def prepare(rules, frames, scene, mesh_for_name):
    measurements = []
    for rule in rules:
        start, end = rule["frames"]
        if start < frames[0] or end > frames[-1] or not any(start <= f <= end for f in frames):
            raise ValueError(f"Layer range outside sampled clip: {rule}")
        obj = mesh_for_name(rule["mesh"])
        rig = None
        if rule["kind"] == "sleeve_clearance":
            rigs = [o for o in scene.objects if o.type == "ARMATURE" and all(o.pose.bones.get(b) for b in rule["axis"])]
            if len(rigs) != 1:
                raise ValueError(f"Expected one rig with axis {rule['axis']}")
            rig = rigs[0]
        result = {"rule": rule, "by_frame": {}, "failed_frames": [], "unverified_frames": []}
        measurements.append((rule, obj, rig, result))
    return measurements


def prop_extent(obj, graph):
    ob = obj.evaluated_get(graph)
    mesh = ob.to_mesh()
    try:
        if not mesh or not mesh.vertices:
            raise ValueError(f"Empty evaluated prop {obj.name}")
        xyz = np.empty(len(mesh.vertices) * 3, dtype=np.float32)
        mesh.vertices.foreach_get("co", xyz)
        world = xyz.reshape(-1, 3) @ np.array(ob.matrix_world)[:3, :3].T
        return float(np.linalg.norm(np.ptp(world, axis=0)))
    finally:
        ob.to_mesh_clear()


def sections(rule, rig, trees, graph):
    rig = rig.evaluated_get(graph)
    a, b = [rig.matrix_world @ rig.pose.bones[name].head for name in rule["axis"]]
    if (b-a).length < 1e-7:
        raise ValueError("Coincident axis landmarks")
    axis = (b - a).normalized()
    u = axis.orthogonal().normalized()
    v = axis.cross(u).normalized()
    rows, unknown, failed = [], False, False
    for level in rule["levels"]:
        origin = a.lerp(b, level)
        gaps, unresolved, outside = [], [], []
        for i in range(rule["rays"]):
            theta = 2 * math.pi * i / rule["rays"]
            direction = math.cos(theta) * u + math.sin(theta) * v
            _, sn, _, skin = trees[rule["body"]].ray_cast(origin, direction)
            _, mn, _, metal = trees[rule["mesh"]].ray_cast(origin, direction)
            # An outward ray must exit the body and meet the inward-facing cuff wall.
            if skin is None or metal is None or sn.dot(direction) <= 0 or mn.dot(direction) >= 0:
                unresolved.append(i)
                continue
            gap = metal - skin
            gaps.append(gap)
            if not rule["min_m"] <= gap <= rule["max_m"]:
                outside.append(i)
        row = {"level": level, "unresolved_rays": unresolved, "failed_rays": outside}
        if gaps:
            row.update(min_m=min(gaps), median_m=median(gaps), max_m=max(gaps))
        rows.append(row)
        unknown |= bool(unresolved)
        failed |= bool(outside)
    return rows, unknown, failed


def sample(measurements, frame, graph, trees):
    for rule, obj, rig, result in measurements:
        if not rule["frames"][0] <= frame <= rule["frames"][1]:
            continue
        if rule["kind"] == "prop_extent":
            extent = prop_extent(obj, graph)
            data, unknown, failed = {"extent_m": extent}, False, not rule["min_m"] <= extent <= rule["max_m"]
        else:
            data, unknown, failed = sections(rule, rig, trees, graph)
        result["by_frame"][str(frame)] = data
        if unknown:
            result["unverified_frames"].append(frame)
        if failed:
            result["failed_frames"].append(frame)
