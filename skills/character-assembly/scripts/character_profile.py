"""Сопоставить слоты героя с проверенными пакетами до запуска Blender."""
from pathlib import Path
from contract import checked, load, require, NAME

ROLES = {"body","head","hair","wrap","shell","sleeve","rigid","garment","crown","drape","helmet","rest_on","prop"}

def resolve_profile(path):
    data=load(path)
    require(NAME.fullmatch(data["name"]), "недопустимое имя героя")
    height=data["height"]
    require(type(height) in (float,int) and 0<height<1000, "рост должен быть положительным числом в метрах")
    parts=data["parts"]
    require(len({p["name"] for p in parts})==len(parts) and sum(p["role"]=="body" for p in parts)==1, "нужны уникальные имена и одно тело")
    if any(p.get("fit")=="registered" for p in parts):
        body = next(p for p in parts if p["role"]=="body")
        require(body.get("fit")=="registered", "для деталей в общих координатах укажите fit=registered также у тела")
    manifests={}
    for label,filename in data["packages"].items():
        package=(path.parent/filename).resolve()
        manifest=checked(package)
        if manifest["kind"]=="parts":
            manifests[label]=(package.parent,{r["slot"]:r for r in manifest["items"]})
    for part in parts:
        name=part["name"]
        require(NAME.fullmatch(name) and part["role"] in ROLES, f"{name} — неизвестное имя или роль")
        require(part["role"] not in ("body","head") or name==part["role"], "для анатомических основ нужны имена body и head")
        label=part["package"]
        require(label in manifests, f"{name} — нет пакета {label}")
        directory,rows=manifests[label]
        slot=part.get("slot",name)
        require(part["role"] not in ("body","head") or slot==part["role"], f"{name} — для анатомической основы требуется одноимённый слот")
        require(slot in rows, f"{name} — нет слота {slot} в пакете {label}")
        row=rows[slot]
        require("file" not in part, f"{name} — файл берётся из описи")
        part["file"]=str(directory/row["file"])
        placement=part.get("fit","anatomy")
        require(placement in ("registered","anatomy"), f"{name} — неизвестный способ посадки")
        if part["role"]=="body":
            lo,hi=row["bounds_m"]
            upper=0.93 if part.get("headless",True) else 1.07
            lower=0.72 if part.get("headless",True) else 0.93
            require(lower*height <= hi[1]-lo[1] <= upper*height, f"{name} — высота тела {hi[1]-lo[1]:.3f} м расходится с ростом {height} м")
    return data

