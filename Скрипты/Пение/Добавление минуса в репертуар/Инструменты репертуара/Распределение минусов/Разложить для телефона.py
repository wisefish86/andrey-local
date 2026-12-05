"""Compatibility entry point; implementation lives in maintenance/modules."""
import sys
from pathlib import Path
import runpy
MODULES = Path(__file__).resolve().parents[1] / "Обслуживание репертуара" / "modules"
sys.path.insert(0, str(MODULES))
if __name__ == "__main__":
    runpy.run_path(str(MODULES / "distribute_phone.py"), run_name="__main__")
else:
    globals().update({k:v for k,v in runpy.run_path(str(MODULES / "distribute_phone.py")).items() if not k.startswith("__")})
