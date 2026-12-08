"""Запускает один выбранный этап с путями из профиля героя."""
import argparse
import os
from pathlib import Path
import subprocess
import sys

scripts = Path(__file__).resolve().parent
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('profile', type=Path)
parser.add_argument('step', choices=['base','guides','form','shape','paint','finish','verify','render','sheets','silhouette'])
parser.add_argument('--blender', default=os.environ.get('BLENDER', r'C:\Program Files\Blender Foundation\Blender 5.2\blender.exe'))
parser.add_argument('--resources', type=Path, help='Локальный профиль Blender с extensions/user_default/mpfb')
args = parser.parse_args()
os.environ['BODY_PROFILE'] = str(args.profile.resolve(strict=True))
from job import stage, out, path, cfg

stage.mkdir(parents=True, exist_ok=True)
out.mkdir(parents=True, exist_ok=True)
temp = stage/'temp'
temp.mkdir(exist_ok=True)
env = dict(os.environ, TEMP=str(temp), TMP=str(temp), PYTHONDONTWRITEBYTECODE='1')
if args.step not in ('guides','form','paint','sheets','silhouette'):
    root = (args.resources or stage/'blender').resolve(strict=True)
    env.update(BLENDER_USER_RESOURCES=str(root), BLENDER_USER_CONFIG=str(root/'config'),
               BLENDER_USER_EXTENSIONS=str(root/'extensions'), BLENDER_USER_CACHE=str(root/'cache'),
               CUDA_CACHE_PATH=str(root/'cache'), OPTIX_CACHE_PATH=str(root/'cache'))
source = path(args.step) if args.step in ('form','paint') and args.step in cfg else scripts/(args.step+'.py')
if args.step in ('guides','form','paint','sheets','silhouette'):
    env['PYTHONPATH'] = os.pathsep.join([str(scripts), str(args.profile.resolve().parent), env.get('PYTHONPATH','')])
    command = [sys.executable,'-B',str(source)]
else:
    command = [args.blender,'--background','-noaudio']
    previous = {'shape': stage/'base.blend', 'finish': stage/'shape.blend',
                'verify': out/'body.blend', 'render': out/'body.blend'}
    if args.step in previous:
        command.append(str(previous[args.step].resolve(strict=True)))
    command += ['--python-exit-code','2','--python-expr',
                f'import bpy,sys; sys.dont_write_bytecode=True; sys.path.insert(0,{str(scripts)!r}); bpy.context.preferences.filepaths.file_preview_type="NONE"','-P',str(source)]
subprocess.run(command, env=env, check=True)
