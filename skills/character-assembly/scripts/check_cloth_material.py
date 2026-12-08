"""Check the exported glTF doubleSided flag on every primitive of named cloth nodes."""
import argparse
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
from inspect_glb import file_digest, read_header


def evaluate(doc, names):
    nodes = doc["nodes"]
    pending = list(doc["scenes"][doc.get("scene", 0)].get("nodes", []))
    visible = set()
    while pending:
        i = pending.pop()
        if i not in visible:
            visible.add(i)
            pending.extend(nodes[i].get("children", []))
    results = []
    for name in names:
        matches = [nodes[i] for i in visible if nodes[i].get("name") == name and "mesh" in nodes[i]]
        if len(matches) != 1:
            raise ValueError(f"Expected one active mesh node named {name}, found {len(matches)}")
        prims = doc["meshes"][matches[0]["mesh"]]["primitives"]
        if not prims:
            raise ValueError(f"Empty mesh: {name}")
        for i, prim in enumerate(prims):
            mat = doc["materials"][prim["material"]] if "material" in prim else {}
            results.append({"node": name, "primitive": i, "material": mat.get("name"),
                            "double_sided": mat.get("doubleSided") is True})
    return results


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("asset", type=Path)
    p.add_argument("--node", action="append", required=True)
    p.add_argument("--out", required=True, type=Path)
    args = p.parse_args()
    if args.out.resolve() == args.asset.resolve() or args.out.suffix.lower() != ".json":
        p.error("Choose a separate JSON output")
    report = {"asset": str(args.asset.resolve()), "status": "unverified", "requested_nodes": args.node}
    try:
        report["sha256"] = file_digest(args.asset)
        report["checks"] = evaluate(read_header(args.asset), args.node)
        report["status"] = "pass" if all(row["double_sided"] for row in report["checks"]) else "defect"
    except (ValueError, OSError, KeyError, IndexError, TypeError) as exc:
        report["reason"] = str(exc)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf8")
    print(report["status"], args.out)
    sys.exit({"pass": 0, "defect": 1, "unverified": 2}[report["status"]])
