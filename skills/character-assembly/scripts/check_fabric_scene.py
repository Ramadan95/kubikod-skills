"""Check one cloth mesh before fitting, at rest, and on an active Blender timeline."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

import bpy

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import fabric_geometry as fabric


def run(args):
    if not bpy.app.background or not bpy.data.filepath:
        raise ValueError("Use a separate background process with a saved .blend")
    if args.out.suffix.lower() != ".json":
        raise ValueError("Use a separate JSON output path")
    scene = bpy.context.scene
    path = Path(bpy.data.filepath)
    report = {"scene": str(path), "mesh": args.mesh, "blender": bpy.app.version_string,
              "status": "unverified", "fit_key": args.fit_key, "frames": {}}
    try:
        with path.open("rb") as f:
            report["scene_sha256"] = hashlib.file_digest(f, "sha256").hexdigest()
        if args.start > args.end:
            raise ValueError("Empty frame range")
        obj = scene.objects.get(args.mesh)
        if obj is None or obj.type != "MESH":
            raise ValueError("Unknown mesh: " + args.mesh)
        def capture():
            bpy.context.view_layer.update()
            return fabric.snapshot(obj, bpy.context.evaluated_depsgraph_get(), scene.unit_settings.scale_length)
        scene.frame_set(args.start)
        fitted = capture()
        if args.fit_key:
            keys = obj.data.shape_keys
            key = keys.key_blocks.get(args.fit_key) if keys else None
            if not key or key == keys.reference_key or not keys.use_relative or key.mute or key.value == 0:
                raise ValueError("Expected an active relative fitting shape key at the rest frame")
            saved = key.value
            key.value = 0
            try:
                source = capture()
                if key.value != 0:
                    raise ValueError("Fitting shape key overridden during evaluation")
            finally:
                key.value = saved
            report["before_fit"] = fabric.measure(source)
            report["fitted_rest"] = fabric.measure(fitted, source)
        else:
            report["before_fit"] = {"status": "unverified", "reason": "No pre-fit shape specified"}
            report["fitted_rest"] = fabric.measure(fitted)
        for frame in range(args.start, args.end+1):
            scene.frame_set(frame)
            report["frames"][str(frame)] = fabric.measure(capture(), fitted)
        report["first_crossing_frame"] = next((int(f) for f,r in report["frames"].items() if r["crossing_pairs"]), None)
        bad = report["fitted_rest"]["crossing_pairs"] or report["first_crossing_frame"] is not None
        report["status"] = "defect" if bad else "pass"
    except Exception as exc:
        report["error"] = str(exc)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
    print(report["status"], args.out, flush=True)
    if report["status"] != "pass":
        raise RuntimeError(f"Cloth audit: {report['status']}; see report")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--mesh", required=True)
    p.add_argument("--fit-key")
    p.add_argument("--start", required=True, type=int, help="Fitted neutral frame")
    p.add_argument("--end", required=True, type=int)
    p.add_argument("--out", required=True, type=Path)
    run(p.parse_args(sys.argv[sys.argv.index("--")+1:]))
