"""Prepare only missing dependencies in a local virtual environment."""
import os
import subprocess
import sys
from pathlib import Path
from category_input import ask_category

ROOT = Path(__file__).resolve().parent
ENV = ROOT / ".venv"
PYTHON = ENV / "Scripts" / "python.exe" if os.name == "nt" else ENV / "bin" / "python"
BROWSERS = ROOT / ".browsers"


def run(*args):
    subprocess.run([str(x) for x in args], cwd=ROOT, check=True)


def check(*args):
    return subprocess.run([str(x) for x in args], cwd=ROOT,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0


def main():
    arguments = sys.argv[1:]
    if not arguments:
        url = ask_category()
        if not url:
            print('Запуск отменён.')
            return
        arguments = [url]
    if not PYTHON.is_file():
        print("Creating local Python environment...", flush=True)
        run(sys.executable, "-m", "venv", ENV)
    if not check(PYTHON, "-c", "import pip"):
        run(PYTHON, "-m", "ensurepip", "--upgrade")
    required = [("bs4", "beautifulsoup4")]
    offline = any(a in sys.argv[1:] for a in ("--saved", "--list-only", "--no-browser", "--help", "-h"))
    if not offline:
        required.append(("playwright.sync_api", "playwright"))
    missing = [package for module, package in required
               if not check(PYTHON, "-c", "import " + module)]
    if missing:
        print("Installing missing dependencies:", ", ".join(missing), flush=True)
        run(PYTHON, "-m", "pip", "install", *missing)
    if not offline:
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(BROWSERS)
        probe = ("from playwright.sync_api import sync_playwright\n"
                 "from pathlib import Path\n"
                 "with sync_playwright() as p:\n"
                 "    assert Path(p.chromium.executable_path).is_file()\n"
                 "    b = p.chromium.launch(headless=True)\n"
                 "    b.close()\n")
        if not check(PYTHON, "-c", probe):
            print("Preparing Chromium for Playwright...", flush=True)
            run(PYTHON, "-m", "playwright", "install", "chromium")
            run(PYTHON, "-c", probe)
    run(PYTHON, ROOT / "parse_prazdnik.py", *arguments)


if __name__ == "__main__":
    try:
        main()
    except (OSError, subprocess.CalledProcessError) as exc:
        print("Startup failed:", exc, file=sys.stderr)
        sys.exit(1)
