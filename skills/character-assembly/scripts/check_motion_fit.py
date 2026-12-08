"""Replay an embedded GLB in Blender and test named surface pairs and joint angles."""
import argparse
import json
import math
import shutil
import struct
import sys
import tempfile
from pathlib import Path

import bpy

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from inspect_glb import file_digest, read_header
from scan_contact import world_bvh
import layer_checks
import fabric_geometry as fabric


def stage_clip(source, doc, animation, target):
    # The importer activates its first animation. Give each clip a fresh scene and
    # the original binary chunks so unkeyed transforms and morphs start at rest.
    header = json.dumps(dict(doc, animations=[animation]), ensure_ascii=False).encode("utf8")
    header += b" " * (-len(header) % 4)
    with source.open("rb") as original, target.open("wb") as output:
        original.seek(12)
        old_size = struct.unpack("<I", original.read(4))[0]
        original.seek(20 + old_size)
        length = source.stat().st_size - old_size + len(header)
        output.write(struct.pack("<4sIIII", b"glTF", 2, length, len(header), 0x4E4F534A))
        output.write(header)
        shutil.copyfileobj(original, output)


def mesh_for(scene, doc, name):
    nodes = [n for n in doc["nodes"] if n.get("name") == name and "mesh" in n]
    if len(nodes) != 1:
        raise ValueError(f"Expected one mesh node named {name}, found {len(nodes)}")
    obj = scene.objects.get(name)
    if obj and obj.type == "MESH":
        return obj
    data_name = doc["meshes"][nodes[0]["mesh"]].get("name")
    matches = [o for o in scene.objects if o.type == "MESH" and o.data.name == data_name]
    if len(matches) != 1 or sum(n.get("mesh") == nodes[0]["mesh"] for n in doc["nodes"]) != 1:
        raise ValueError(f"Cannot identify the imported mesh instance for {name}")
    return matches[0]


def frame_number(value):
    return round(value) if abs(value - round(value)) < 1e-4 else round(value, 6)


def frame_range(doc, animation, fps):
    for channel in animation["channels"]:
        if channel["target"].get("path") not in ("translation", "rotation", "scale", "weights"):
            raise ValueError("This test supports TRS and morph animation channels only")
    samplers = [animation["samplers"][c["sampler"]] for c in animation["channels"]]
    inputs = [doc["accessors"][s["input"]] for s in samplers]
    first = frame_number(min(a["min"][0] for a in inputs) * fps)
    last = frame_number(max(a["max"][0] for a in inputs) * fps)
    return sorted({first, last, *range(math.ceil(first), math.floor(last) + 1)})


def check_clip(doc, animation, profile, target):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.fps = profile["fps"]
    if bpy.ops.import_scene.gltf(filepath=str(target)) != {"FINISHED"}:
        raise ValueError("Blender import failed")
    owners = list(scene.objects) + list(bpy.data.shape_keys)
    active = [o.animation_data.action for o in owners if o.animation_data and o.animation_data.action]
    if not active:
        raise ValueError("No active imported object or morph action")
    name = animation["name"]
    frames = frame_range(doc, animation, profile["fps"])
    actual = (min(a.frame_range[0] for a in active), max(a.frame_range[1] for a in active))
    if max(abs(a - b) for a, b in zip(actual, (frames[0], frames[-1]))) > 0.01:
        raise ValueError(f"Imported timeline {actual} differs from source {frames[0], frames[-1]}")

    pairs = profile.get("clear_pairs", [])
    fabrics = {k: mesh_for(scene, doc, k) for k in profile.get("cloth_meshes", [])}
    fabric_frames = {k: {} for k in fabrics}
    first_state = {}
    meshes = {key: mesh_for(scene, doc, key) for pair in pairs for key in pair}
    rules = [r for r in profile.get("layers", []) if r["clip"] == name]
    layers = layer_checks.prepare(rules, frames, scene, lambda key: mesh_for(scene, doc, key))
    for rule in rules:
        if rule["kind"] == "sleeve_clearance":
            for key in (rule["body"], rule["mesh"]):
                meshes[key] = mesh_for(scene, doc, key)
    if len(set(meshes.values())) != len(meshes):
        raise ValueError("Two different mesh nodes resolved to one Blender object")
    contacts = [{"nodes": pair, "failed_frames": [], "max_face_pairs": 0} for pair in pairs]
    angles = []
    for rule in profile.get("joint_checks", []):
        if rule["clip"] != name:
            continue
        rigs = [o for o in scene.objects if o.type == "ARMATURE" and
                all(o.pose.bones.get(b) for b in rule["chain"])]
        if len(rigs) != 1:
            raise ValueError(f"Expected one armature with joint chain {rule['chain']}")
        start, end = rule["frames"]
        if start < frames[0] or end > frames[-1]:
            raise ValueError(f"Requested joint check lies outside {name}")
        angles.append((rule, rigs[0], {"chain": rule["chain"], "max_deg": rule["max_deg"],
                                       "angles_deg": {}, "failed_frames": []}))
    if not contacts and not angles and not layers and not fabrics:
        raise ValueError(f"No checks selected for {name}")
    for frame in frames:
        whole = math.floor(frame)
        scene.frame_set(whole, subframe=frame - whole)
        graph = bpy.context.evaluated_depsgraph_get()
        for key, obj in fabrics.items():
            state = fabric.snapshot(obj, graph, scene.unit_settings.scale_length)
            first_state.setdefault(key, state)
            fabric_frames[key][str(frame)] = fabric.measure(state, first_state[key])
        trees = {key: world_bvh(obj, graph) for key, obj in meshes.items()}
        layer_checks.sample(layers, frame, graph, trees)
        for result in contacts:
            a, b = result["nodes"]
            count = len(trees[a].overlap(trees[b]))
            if count:
                result["failed_frames"].append(frame)
                result["max_face_pairs"] = max(result["max_face_pairs"], count)
        for rule, rig, result in angles:
            if rule["frames"][0] <= frame <= rule["frames"][1]:
                evaluated = rig.evaluated_get(graph)
                a, b, c = [evaluated.matrix_world @ evaluated.pose.bones[key].head for key in rule["chain"]]
                angle = math.degrees((b - a).angle(c - b))
                result["angles_deg"][str(frame)] = round(angle, 3)
                if angle > rule["max_deg"]:
                    result["failed_frames"].append(frame)
    if any(not result["angles_deg"] for _, _, result in angles):
        raise ValueError("Joint interval did not include any sampled frame")
    joints = [result for _, _, result in angles]
    layer_rows = [result for _, _, _, result in layers]
    status = "defect" if any(r["failed_frames"] for r in contacts + joints + layer_rows) else "pass"
    if any(r["unverified_frames"] for r in layer_rows):
        status = "unverified"
    if status == "pass" and any(r["crossing_pairs"] for rows in fabric_frames.values() for r in rows.values()):
        status = "defect"
    return dict(status=status, frames=frames, clear_pairs=contacts, joints=joints, layers=layer_rows,
                cloth_self_crossings=fabric_frames)


def names(values):
    return isinstance(values, list) and bool(values) and all(isinstance(v, str) and v for v in values)


def check_profile(p):
    unknown = set(p) - {"fps", "clips", "clear_pairs", "joint_checks", "layers", "cloth_meshes"}
    if unknown:
        raise ValueError(f"Unknown profile fields: {sorted(unknown)}")
    if type(p.get("fps")) is not int or not 1 <= p["fps"] <= 240:
        raise ValueError("Specify an integer sampling fps from 1 to 240")
    if not names(p.get("clips")) or len(set(p["clips"])) != len(p["clips"]):
        raise ValueError("Specify distinct clip names")
    layer_checks.validate(p)
    if "cloth_meshes" in p and (not names(p["cloth_meshes"]) or len(set(p["cloth_meshes"])) != len(p["cloth_meshes"])):
        raise ValueError("Specify distinct mesh node names for the cloth")
    for pair in p.get("clear_pairs", []):
        if not names(pair) or len(pair) != 2 or pair[0] == pair[1]:
            raise ValueError("Specify two distinct mesh node names per contact test")
    for r in p.get("joint_checks", []):
        if set(r) != {"clip", "chain", "frames", "max_deg"}:
            raise ValueError(f"Unexpected or missing joint rule fields: {r}")
        if (r["clip"] not in p["clips"] or not names(r["chain"]) or len(set(r["chain"])) != 3
                or len(r["chain"]) != 3 or not 0 <= r["max_deg"] <= 180 or len(r["frames"]) != 2
                or not all(type(f) is int for f in r["frames"]) or r["frames"][0] > r["frames"][1]):
            raise ValueError(f"Invalid joint rule: {r}")


def run():
    if not bpy.app.background:
        raise RuntimeError("Run in a separate background Blender process")
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("asset", "profile", "out"):
        parser.add_argument("--" + key, type=Path, required=True)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    if args.out.suffix.lower() != ".json" or args.out.resolve() in (args.asset.resolve(), args.profile.resolve()):
        raise ValueError("Choose a separate JSON report path")
    report = dict(asset=str(args.asset.resolve()), blender=bpy.app.version_string, status="unverified", clips={})
    try:
        doc = read_header(args.asset)
        report["asset_sha256"] = file_digest(args.asset)
        report["profile_sha256"] = file_digest(args.profile)
        p = json.loads(args.profile.read_text(encoding="utf-8-sig"))
        check_profile(p)
        report["profile"] = p
        if args.asset.suffix.lower() != ".glb" or len(doc.get("scenes", [])) != 1 or any(
                "uri" in item and not item["uri"].startswith("data:")
                for key in ("images", "buffers") for item in doc.get(key, [])):
            raise ValueError("Use a single-scene GLB with embedded resources")
        animations = doc.get("animations", [])
        report["available_clips"] = [a.get("name") for a in animations]
        with tempfile.TemporaryDirectory(prefix="character-motion-") as tmp:
            target = Path(tmp) / "clip.glb"
            for name in p["clips"]:
                try:
                    matches = [a for a in animations if a.get("name") == name]
                    if len(matches) != 1:
                        raise ValueError(f"Expected one clip named {name}, found {len(matches)}")
                    stage_clip(args.asset, doc, matches[0], target)
                    report["clips"][name] = check_clip(doc, matches[0], p, target)
                except Exception as exc:
                    report["clips"][name] = dict(status="unverified", error=str(exc))
        states = {r["status"] for r in report["clips"].values()}
        report["status"] = "unverified" if "unverified" in states else "defect" if "defect" in states else "pass"
    except Exception as exc:
        report["error"] = str(exc)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf8", dir=args.out.parent, delete=False) as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
        f.write("\n")
    Path(f.name).replace(args.out)
    print(f"Motion fit: {report['status']} ({args.out})", flush=True)
    if report["status"] != "pass":
        raise RuntimeError(f"Motion fit: {report['status']}. See report.")


if __name__ == "__main__":
    run()
