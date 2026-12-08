"""Импорт по карте слотов, с сохранением исходных файлов."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"character-assembly"/"scripts"))
from part_io import convert
plan,output=sys.argv[sys.argv.index("--")+1:]
convert(Path(plan).resolve(),Path(output).resolve(),"generated")

