"""Build one character in a new review folder with a reproducible local Blender run."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time
from character_profile import resolve_profile

sys.dont_write_bytecode = True
from inspect_glb import file_digest, read_header

HERE = Path(__file__).resolve().parent


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf8")


def prepare(spec_path, out, preview):
    data = resolve_profile(spec_path)
    inputs = {}

    def resolve_files(item):
        if isinstance(item, dict):
            for k, v in item.items():
                if k == "file" and isinstance(v, str):
                    path = (spec_path.parent / v).resolve()
                    if not path.is_file():
                        raise FileNotFoundError(str(path))
                    item[k] = str(path)
                    if str(path) not in inputs:
                        inputs[str(path)] = file_digest(path)
                else:
                    resolve_files(v)
        elif isinstance(item, list):
            for elem in item:
                resolve_files(elem)

    resolve_files(data)
    data.update(out=str(out), preview=preview)
    return data, inputs


def stage(blender, project, script, args, out):
    cmd = [blender, "--background", "-noaudio", "--factory-startup"]
    if project:
        cmd.append(str(project))
    cmd.extend(["--python-exit-code", "2", "--python-expr", "import sys; sys.dont_write_bytecode=True",
                "-P", str(HERE / script), "--", *map(str, args)])
    log = out / (Path(script).stem + ".log")
    with log.open("wb") as stream:
        proc = subprocess.run(cmd, stdout=stream, stderr=subprocess.STDOUT)
    if proc.returncode:
        raise RuntimeError(f"{script} returned {proc.returncode}. See {log.name}")
    return log


def failed_checks(path):
    checks = [row for row in read_json(path) if "ok" in row]
    if not checks:
        raise ValueError(f"No completed checks in {path.name}")
    return [r for r in checks if not r["ok"]]


def run(args):
    out = args.out.resolve()
    # Reserving a fresh directory also keeps concurrent or repeated runs apart.
    out.mkdir(parents=True, exist_ok=False)
    report = {"status": "unverified", "stages": {}, "scope": "neutral assembly", "renders": []}
    start = time.monotonic()
    try:
        spec, inputs = prepare(args.spec.resolve(), out, args.preview)
        report["input_seconds"] = round(time.monotonic()-start,3)
        report.update(inputs=inputs, spec_sha256=file_digest(args.spec))
        blender = shutil.which(args.blender)
        if not blender:
            raise FileNotFoundError(f"Blender executable: {args.blender}")
        report["blender"] = subprocess.check_output([blender, "-v"], text=True).splitlines()[0]
        spec_path = out / "character.resolved.json"
        write_json(spec_path, spec)
        t = time.monotonic()
        stage(blender, None, "assemble.py", [spec_path], out)
        report["assembly_seconds"] = round(time.monotonic()-t, 3)
        blend = out / (spec["name"] + "_assembled.blend")
        if not blend.is_file():
            raise FileNotFoundError(blend)
        failures = failed_checks(out / "gate.json")
        report["stages"]["assembly"] = {"failed": failures, "blend": blend.name}
        for angle in (range(0,360,45) if args.preview == "full" else (0,90,180)):
            png = out / f"turn_full_tex_{angle:03d}.png"
            with png.open("rb") as handle:
                if handle.read(8) != b"\x89PNG\r\n\x1a\n":
                    raise ValueError(f"Invalid PNG: {png.name}")
            report["renders"].append(png.name)
        fabric_path = out / "fabric-fit.json"
        fabric_fail = False
        if fabric_path.is_file():
            fabric_fail = any(v["fitted"]["crossing_pairs"] for v in read_json(fabric_path).values())
            report["stages"]["assembly"]["fabric_report"] = fabric_path.name
        if args.rig and fabric_fail and not args.diagnostic:
            report["stages"]["rig"] = {"status": "skipped", "reason": "Cloth already crosses itself in the fitted rest pose"}
        elif args.rig:
            report["scope"] = "neutral assembly and diagnostic rig; no authored clips"
            t = time.monotonic()
            rig_opts = spec.get("rig", {})
            extra = [f"{key}={value}" for key,value in rig_opts.items() if key in ("voxel","skirt_follow","extreme")]
            log = stage(blender, blend, "rig.py", [out, *extra], out)
            report["rig_export_reimport_seconds"] = round(time.monotonic()-t, 3)
            rig_errors = failed_checks(out / "rig_gate.json")
            reimport = "REIMPORT PASS" in log.read_text(encoding="utf8", errors="replace").splitlines()
            glb = out / (spec["name"] + "_game.glb")
            data = read_header(glb)
            if not data.get("skins") or not data.get("meshes") or not (out / (spec["name"] + "_rigged.blend")).is_file():
                raise ValueError("Missing rigged source, mesh or skin")
            report["stages"]["rig"] = dict(failed=rig_errors, reimport=reimport, glb=glb.name,
                                           exported_clips=[a.get("name") for a in data.get("animations", [])])
            report["stages"]["rig"]["warnings"] = [r["note"] for r in read_json(out / "rig_gate.json") if r.get("note","").startswith("WARNING")]
            failures = failures + rig_errors
            t = time.monotonic()
            subprocess.run([sys.executable, str(HERE / "pose_sheet.py"), str(out), str(out / "poses.jpg"), "285"], check=True)
            if args.preview == "full":
                subprocess.run([sys.executable, str(HERE / "contact_sheet.py"), str(out), "turn_full_tex", str(out / "views.jpg"), "350"], check=True)
            report["sheets_seconds"] = round(time.monotonic()-t, 3)
            if not reimport:
                failures.append("reimport")
        report["status"] = "defect" if failures else "pass"
    except Exception as exc:
        print(f'Причина: {exc}')
        report["reason"] = str(exc)
    finally:
        report["elapsed_seconds"] = round(time.monotonic() - start, 2)
        write_json(out / "build.json", report)
    print(f"{report['status']}  {out / 'build.json'}")
    return {"pass": 0, "defect": 1, "unverified": 2}[report["status"]]


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("spec", type=Path)
    p.add_argument("--out", type=Path, required=True, help="A new directory for this run")
    p.add_argument("--blender", default="blender")
    p.add_argument("--preview", choices=("quick", "full"), default="quick")
    p.add_argument("--rig", action="store_true")
    p.add_argument("--diagnostic", action="store_true", help="Продолжить испытания при дефекте ткани, сохранив отказ в приёмке")
    sys.exit(run(p.parse_args()))
