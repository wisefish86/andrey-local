"""Per-user Windows URL handler; only existing local directories, no shell."""
import base64
import binascii
import ctypes
import os
from pathlib import Path
import re
import shutil
import sys
import winreg

SCHEME = "andrey-folder"
KEY = r"Software\Classes\andrey-folder"
INSTALL = Path(os.environ["LOCALAPPDATA"]) / "AndreyTools" / "FolderLinks"
HANDLER = INSTALL / "folder_links.py"
MARKER = "AndreyTools.FolderLinks.v1"

def decode_url(url):
    match = re.fullmatch(r"andrey-folder://open/([A-Za-z0-9_-]+={0,2})/?", url, re.ASCII | re.IGNORECASE)
    if not match or len(url) > 16000:
        raise ValueError("Invalid folder link")
    token = match[1]
    raw = base64.b64decode(token + "=" * (-len(token) % 4), altchars=b"-_", validate=True).decode("utf-8")
    if not re.fullmatch(r"[A-Za-z]:\\[^<>:\"|?*\x00-\x1f]*", raw):
        raise ValueError("Only absolute local drive paths are allowed")
    path = Path(raw).resolve(strict=True)
    if not path.is_dir() or not re.fullmatch(r"[A-Za-z]:\\[^<>:\"|?*\x00-\x1f]*", str(path)):
        raise ValueError("Not a local directory")
    # Reject remote drives, including mapped shares.
    if ctypes.windll.kernel32.GetDriveTypeW(str(path.anchor)) not in (2, 3, 5, 6):
        raise ValueError("Remote or unavailable drive")
    return path

def owned():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, KEY) as key:
            return winreg.QueryValueEx(key, "AndreyOwner")[0] == MARKER
    except FileNotFoundError:
        return False

def install():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, KEY):
            if not owned():
                raise RuntimeError("Protocol already belongs to another application")
    except FileNotFoundError:
        pass
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    if not pythonw.is_file():
        raise RuntimeError("pythonw.exe not found")
    INSTALL.mkdir(parents=True, exist_ok=True)
    if Path(__file__).resolve() != HANDLER.resolve():
        shutil.copy2(__file__, HANDLER)
    # The URL is quoted and passed directly to Python; no cmd.exe or shell.
    command = f'"{pythonw}" "{HANDLER}" "%1"'
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, KEY) as key:
        winreg.SetValueEx(key, "", 0, winreg.REG_SZ, "URL:Andrey Folder Links")
        winreg.SetValueEx(key, "URL Protocol", 0, winreg.REG_SZ, "")
        winreg.SetValueEx(key, "AndreyOwner", 0, winreg.REG_SZ, MARKER)
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, KEY + r"\shell\open\command") as key:
        winreg.SetValueEx(key, "", 0, winreg.REG_SZ, command)
    print("Installed for current Windows user:", SCHEME)
    # Produce a real browser test link with a harmless existing local directory.
    test = INSTALL / "test.html"
    token = base64.urlsafe_b64encode(str(INSTALL).encode("utf-8")).decode("ascii").rstrip("=")
    test.write_text(f'<!doctype html><meta charset="utf-8"><title>Folder link test</title><p><a href="{SCHEME}://open/{token}">Open test folder in Explorer</a></p>', encoding="utf-8")
    print("Test HTML:", test)
    chrome = [Path(os.environ[name]) / "Google/Chrome/Application/chrome.exe" for name in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA") if os.environ.get(name)]
    for exe in chrome:
        if exe.is_file():
            import subprocess
            subprocess.Popen([str(exe), test.as_uri()])
            break
    else:
        print("Open test HTML manually in Chrome.")

def uninstall():
    if not owned():
        print("No owned protocol registration found.")
        return
    for suffix in (r"\shell\open\command", r"\shell\open", r"\shell", ""):
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, KEY + suffix)
    print("Protocol unregistered. Installed files retained:", INSTALL)

def main():
    if sys.argv[1:] == ["--install"]:
        install()
    elif sys.argv[1:] == ["--uninstall"]:
        uninstall()
    elif len(sys.argv) == 2:
        try:
            path = decode_url(sys.argv[1])
            # Use explicit Explorer executable with one validated directory argument.
            import subprocess
            explorer = Path(os.environ["WINDIR"]) / "explorer.exe"
            subprocess.Popen([str(explorer), str(path)], shell=False)
        except (ValueError, OSError, UnicodeError, binascii.Error, RuntimeError) as exc:
            ctypes.windll.user32.MessageBoxW(None, str(exc), "Folder link", 0x10)
            return 1
    else:
        return 2
    return 0

if __name__ == "__main__":
    sys.exit(main())
