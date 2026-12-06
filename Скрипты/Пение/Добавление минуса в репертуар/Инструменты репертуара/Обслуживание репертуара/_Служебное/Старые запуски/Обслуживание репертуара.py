import runpy
import sys
from pathlib import Path
p=Path(__file__).resolve().parents[2] / "modules"
sys.path.insert(0,str(p))
runpy.run_path(str(p/"update_lyrics.py"),run_name="__main__")
