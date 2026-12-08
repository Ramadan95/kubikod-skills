"""Собирает пакет изображений по списку записей JSON рядом с изображениями."""
import argparse
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"character-assembly"/"scripts"))
from contract import checked, load, save, require
from inspect_glb import file_digest

p=argparse.ArgumentParser(description=__doc__)
p.add_argument("index",type=Path)
args=p.parse_args()
folder=args.index.resolve().parent
items=load(args.index)
for row in items:
    path=(folder/row["file"]).resolve()
    require(path.is_relative_to(folder), "изображение выходит за границы пакета")
    row["sha256"]=file_digest(path)
manifest=folder/"manifest.json"
draft=folder/"manifest.pending.json"
try:
    save(draft,{"version":1,"kind":"references","items":items})
    checked(draft)
    draft.replace(manifest)
finally:
    draft.unlink(missing_ok=True)
print(manifest)

