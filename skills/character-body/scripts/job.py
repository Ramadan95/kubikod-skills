import json
import os
from pathlib import Path

profile = Path(os.environ['BODY_PROFILE']).resolve(strict=True)
cfg = json.loads(profile.read_text(encoding='utf-8-sig'))
def path(key):
    return (profile.parent / cfg[key]).resolve()

stage = path('stage')
refs = path('references')
out = path('output')
def dump(filename, value):
    Path(filename).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf8')
