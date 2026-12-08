"""Собирает локально сохранённые части Base64 part_N.json в проверенный GLB."""
import base64
import json
from pathlib import Path
import re
import sys
import tempfile
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"character-assembly"/"scripts"))
from inspect_glb import read_header

folder,target=map(Path,sys.argv[1:])
pieces=sorted((int(m[1]),p) for p in folder.iterdir() if (m:=re.fullmatch(r"part_(\d+)\.json",p.name)))
numbers=[n for n,_ in pieces]
if not numbers or numbers[0] not in (0,1) or numbers!=list(range(numbers[0],numbers[0]+len(numbers))):
    sys.exit("Проверьте последовательность part_N.json")
target.parent.mkdir(parents=True,exist_ok=True)
with tempfile.NamedTemporaryFile(dir=target.parent,suffix=".glb",delete=False) as fp:
    tmp=Path(fp.name)
try:
    with tmp.open("wb") as stream:
        for _,path in pieces:
            stream.write(base64.b64decode(json.loads(path.read_text(encoding="utf-8-sig")),validate=True))
    read_header(tmp)
    tmp.replace(target)
finally:
    tmp.unlink(missing_ok=True)

