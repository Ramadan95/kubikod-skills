"""Подготовить локальную библиотеку для сборки. Источники — распакованные папки или локальные ZIP."""
import argparse
from pathlib import Path, PurePosixPath
import shutil
import stat
import tempfile
import zipfile

def unpack(source, scratch, marker):
    if source.is_dir():
        if not (source/marker).exists():
            raise ValueError(f'В {source} отсутствует {marker}')
        return source
    with zipfile.ZipFile(source) as archive:
        for entry in archive.infolist():
            rel=PurePosixPath(entry.filename.replace('\\','/'))
            target=(scratch/rel).resolve()
            if not target.is_relative_to(scratch) or stat.S_ISLNK(entry.external_attr>>16):
                raise ValueError(f'Недопустимый путь {entry.filename}')
        archive.extractall(scratch)
    matches=[p.parent for p in scratch.rglob(marker) if '__MACOSX' not in p.parts]
    if len(matches)!=1:
        raise ValueError(f'Ожидается один {marker} в {source}')
    return matches[0]

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination',type=Path)
    parser.add_argument('--mpfb',type=Path,required=True,help='Расширение с blender_manifest.toml')
    parser.add_argument('--assets',type=Path,required=True,help='Библиотека MPFB с eyes/ или системный ZIP')
    parser.add_argument('--eyes',default='high-poly')
    parser.add_argument('--skin',required=True)
    args=parser.parse_args()
    root=args.destination.resolve()
    root.mkdir(exist_ok=True,parents=True)
    extension=root/'extensions/user_default/mpfb'
    data=root/'extensions/.user/user_default/mpfb/data'
    if any(Path(x).name!=x or x in ('.','..') for x in [args.eyes,args.skin]):
        parser.error('Передайте имя группы ассета')
    with tempfile.TemporaryDirectory(dir=root) as temp:
        scratch=Path(temp)
        addon=unpack(args.mpfb.resolve(strict=True),scratch/'addon','blender_manifest.toml')
        import tomllib
        manifest=tomllib.loads((addon/'blender_manifest.toml').read_text(encoding='utf8'))
        if manifest.get('id')!='mpfb':
            raise ValueError('Ожидается расширение mpfb')
        assets=unpack(args.assets.resolve(strict=True),scratch/'assets','eyes')
        eye=Path('eyes')/args.eyes
        skin=Path('skins')/args.skin
        for file in (assets/eye/(args.eyes+'.mhclo'),assets/skin/(args.skin+'.mhmat')):
            file.resolve(strict=True)
        for source,target in [(addon,extension), (assets/eye,data/eye), (assets/skin,data/skin)]:
            if source==target or target.is_relative_to(source):
                raise ValueError('Назначение должно быть отдельной рабочей копией')
            shutil.copytree(source,target,dirs_exist_ok=True,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
        if (assets/'eyes/materials').is_dir():
            shutil.copytree(assets/'eyes/materials',data/'eyes/materials',dirs_exist_ok=True)
    print(f"MPFB {manifest['version']} · {root}")
if __name__=='__main__':
    main()
