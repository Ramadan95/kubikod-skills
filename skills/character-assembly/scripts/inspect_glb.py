"""Inventory glTF 2.0 and GLB inputs without modifying them (Python standard library)."""

import argparse
import hashlib
import json
import math
import struct
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit


def read_header(path):
    if path.suffix.lower() == ".gltf":
        return json.loads(path.read_text(encoding="utf-8-sig"))
    with path.open("rb") as handle:
        header = handle.read(12)
        magic, version, length = struct.unpack("<4sII", header)
        if magic != b"glTF" or version != 2 or length != path.stat().st_size:
            raise ValueError("Invalid GLB v2 header or file length")
        size, kind = struct.unpack("<I4s", handle.read(8))
        if kind != b"JSON" or size > length - 20:
            raise ValueError("Invalid JSON chunk")
        return json.loads(handle.read(size).decode("utf-8"))


def file_digest(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def uri_status(path, uri):
    if uri.startswith("data:"):
        return "embedded"
    parsed = urlsplit(uri)
    if parsed.scheme or parsed.netloc:
        return "external-uri"
    location = Path(unquote(parsed.path))
    resolved = (path.parent / location).resolve()
    if not resolved.is_file():
        return "missing"
    if location.is_absolute() or not resolved.is_relative_to(path.parent.resolve()):
        return "outside-asset-folder"
    return "present"


def inventory(path, fingerprint=False):
    data = read_header(path)
    if data.get("asset", {}).get("version") != "2.0":
        raise ValueError("Expected glTF 2.0")
    meshes, nodes = data.get("meshes", []), data.get("nodes", [])
    scenes = data.get("scenes", [])
    # When a default scene is absent, scene zero is a reporting convention only.
    scene = data.get("scene", 0)
    roots = scenes[scene].get("nodes", []) if scenes else []
    seen, pending = set(), list(roots)
    while pending:
        idx = pending.pop()
        if idx not in seen:
            seen.add(idx)
            pending.extend(nodes[idx].get("children", []))
    accessors = data.get("accessors", [])
    triangles = []
    for mesh in meshes:
        count = 0
        for prim in mesh.get("primitives", []):
            mode = prim.get("mode", 4)
            index = prim.get("indices", prim.get("attributes", {}).get("POSITION"))
            if index is not None:
                n = accessors[index]["count"]
                if mode == 4:
                    count += n // 3
                elif mode in (5, 6):
                    count += max(0, n - 2)
        triangles.append(count)
    mesh_nodes = [nodes[i] for i in sorted(seen) if "mesh" in nodes[i]]
    clips = []
    for i, clip in enumerate(data.get("animations", [])):
        times = [accessors[s["input"]] for s in clip.get("samplers", [])]
        has_bounds = bool(times) and all(t.get("min") and t.get("max") for t in times)
        duration = None
        if has_bounds:
            duration = max(t["max"][0] for t in times) - min(t["min"][0] for t in times)
        clips.append({"name": clip.get("name", f"#{i}"), "channels": len(clip.get("channels", [])),
                      "duration_seconds": round(duration, 6) if duration is not None and math.isfinite(duration) else None})
    resources = [{"uri": item["uri"][:150], "status": uri_status(path, item["uri"])}
                 for group in ("buffers", "images") for item in data.get(group, []) if "uri" in item]
    result = {"file": str(path), "bytes": path.stat().st_size, "scene_index": scene if scenes else None,
              "default_scene_declared": "scene" in data, "mesh_definitions": len(meshes),
              "mesh_nodes_in_scene": len(mesh_nodes),
              "triangles_in_scene": sum(triangles[n["mesh"]] for n in mesh_nodes),
              "skins": len(data.get("skins", [])), "skinned_mesh_nodes_in_scene": sum("skin" in n for n in mesh_nodes),
              "joints_per_skin": [len(s.get("joints", [])) for s in data.get("skins", [])],
              "materials": len(data.get("materials", [])), "images": len(data.get("images", [])),
              "animations": clips, "resources": resources,
              "extensions_required": data.get("extensionsRequired", [])}
    if fingerprint:
        result["sha256"] = file_digest(path)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", nargs="+", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--fingerprint", action="store_true", help="Hash exact source files (glTF sidecars excluded)")
    parser.add_argument("--require-mesh", action="store_true", help="Require triangle geometry in the selected scene")
    parser.add_argument("--require-skin", action="store_true", help="Require a mesh node with a skin in the selected scene")
    parser.add_argument("--expect-clip", action="append", default=[], metavar="NAME", help="Require a named clip with channels in each file; may repeat")
    args = parser.parse_args()
    paths, errors, models = set(), [], []
    for value in args.inputs:
        if value.is_file() and value.suffix.lower() in {".glb", ".gltf"}:
            paths.add(value.resolve())
        elif value.is_dir():
            found = {p.resolve() for p in value.rglob("*") if p.is_file() and p.suffix.lower() in {".glb", ".gltf"}}
            if not found:
                errors.append(f"No GLB/glTF files in {value}")
            paths.update(found)
        else:
            errors.append(f"Missing or unsupported input: {value}")
    for path in sorted(paths):
        try:
            info = inventory(path, args.fingerprint)
            models.append(info)
            if args.require_mesh and info["triangles_in_scene"] == 0:
                errors.append(f"No triangle geometry in the selected scene of {path}")
            if args.require_skin and info["skinned_mesh_nodes_in_scene"] == 0:
                errors.append(f"No skinned mesh node in the selected scene of {path}")
            available = {clip["name"] for clip in info["animations"] if clip["channels"]}
            errors.extend(f"Missing non-empty clip {name!r} in {path}" for name in args.expect_clip if name not in available)
            for resource in info["resources"]:
                if resource["status"] == "missing":
                    errors.append(f"Missing dependency in {path}: {resource['uri']}")
        except (OSError, ValueError, KeyError, IndexError, TypeError, struct.error) as exc:
            errors.append(f"{path}: {exc}")
    payload = json.dumps({"models": models, "errors": errors}, ensure_ascii=False, indent=2)
    if args.out:
        args.out.write_text(payload + "\n", encoding="utf-8")
    else:
        print(payload)
    return 1 if errors or not models else 0


if __name__ == "__main__":
    sys.exit(main())
