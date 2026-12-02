"""Общие Windows-операции для этапов 4 и 5. Без сторонних зависимостей."""
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import subprocess
import time


def _win():
    if os.name != "nt":
        raise OSError("Операция поддерживается только в Windows")
    return ctypes.WinDLL("kernel32", use_last_error=True), ctypes.WinDLL("user32", use_last_error=True)


def _clipboard(value, is_file=False):
    """CF_HDROP для файла, Unicode text для номера. Повтор при занятом буфере."""
    _win()
    if is_file and not Path(value).is_file():
        raise FileNotFoundError(value)
    env = os.environ.copy()
    env["ORDER_CLIPBOARD_VALUE"] = str(value)
    statement = (
        "$files = New-Object System.Collections.Specialized.StringCollection; "
        "[void]$files.Add($env:ORDER_CLIPBOARD_VALUE); "
        "[System.Windows.Forms.Clipboard]::SetFileDropList($files)"
        if is_file else
        "[System.Windows.Forms.Clipboard]::SetText($env:ORDER_CLIPBOARD_VALUE)"
    )
    command = (
        "$ErrorActionPreference='Stop'; Add-Type -AssemblyName System.Windows.Forms; "
        "for ($i=0; $i -lt 10; $i++) { try { " + statement +
        "; exit 0 } catch { if ($i -eq 9) { throw }; Start-Sleep -Milliseconds 150 } }"
    )
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-STA", "-Command", command],
        env=env, capture_output=True, timeout=30, creationflags=0x08000000,
    )
    if result.returncode:
        raise OSError("Не удалось записать данные в буфер обмена (PowerShell).")


def copy_file(path):
    _clipboard(str(Path(path).resolve()), is_file=True)


def copy_text(text):
    if not str(text).strip():
        raise ValueError("Пустое значение для буфера обмена")
    _clipboard(str(text))


def message(text, title="Заказы", error=False):
    _, user = _win()
    user.MessageBoxW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT]
    user.MessageBoxW(None, text, title, 0x00040000 | (0x10 if error else 0x40))


def _delete_access_error(path):
    """Неразрушающая проверка DELETE-доступа, без изменения файла."""
    kernel, _ = _win()
    create = kernel.CreateFileW
    create.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                       ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    create.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = create(str(path), 0x00010000, 7, None, 3, 0x02000000, None)
    if handle == ctypes.c_void_p(-1).value:
        return ctypes.get_last_error()
    kernel.CloseHandle(handle)
    return 0


class _UniqueProcess(ctypes.Structure):
    _fields_ = [("pid", wintypes.DWORD), ("start", wintypes.FILETIME)]


class _ProcessInfo(ctypes.Structure):
    _fields_ = [
        ("process", _UniqueProcess),
        ("app_name", wintypes.WCHAR * 256),
        ("service_name", wintypes.WCHAR * 64),
        ("app_type", wintypes.DWORD),
        ("app_status", wintypes.DWORD),
        ("session_id", wintypes.DWORD),
        ("restartable", wintypes.BOOL),
    ]


def locking_apps(paths):
    """Restart Manager: приложения, использующие указанные файлы; ничего не закрывает."""
    _win()
    names = [str(p) for p in paths if not p.is_dir()]
    if not names:
        return []
    rm = ctypes.WinDLL("Rstrtmgr")
    rm.RmStartSession.argtypes = [ctypes.POINTER(wintypes.DWORD), wintypes.DWORD, wintypes.LPWSTR]
    rm.RmRegisterResources.argtypes = [wintypes.DWORD, wintypes.UINT, ctypes.POINTER(wintypes.LPCWSTR),
                                      wintypes.UINT, ctypes.c_void_p, wintypes.UINT, ctypes.c_void_p]
    rm.RmGetList.argtypes = [wintypes.DWORD, ctypes.POINTER(wintypes.UINT),
                            ctypes.POINTER(wintypes.UINT), ctypes.POINTER(_ProcessInfo),
                            ctypes.POINTER(wintypes.DWORD)]
    rm.RmEndSession.argtypes = [wintypes.DWORD]
    session = wintypes.DWORD()
    key = ctypes.create_unicode_buffer(33)
    rc = rm.RmStartSession(ctypes.byref(session), 0, key)
    if rc:
        raise OSError(rc, "Restart Manager: запуск сеанса")
    try:
        # Небольшие группы предотвращают превышение ограничений списка ресурсов.
        for start in range(0, len(names), 100):
            batch = names[start:start + 100]
            resources = (wintypes.LPCWSTR * len(batch))(*batch)
            rc = rm.RmRegisterResources(session, len(batch), resources, 0, None, 0, None)
            if rc:
                raise OSError(rc, "Restart Manager: регистрация файлов")
        needed, count, reason = wintypes.UINT(), wintypes.UINT(), wintypes.DWORD()
        rc = rm.RmGetList(session, ctypes.byref(needed), ctypes.byref(count), None, ctypes.byref(reason))
        for _ in range(5):
            if rc == 0:
                return []
            if rc != 234:
                raise OSError(rc, "Restart Manager: список приложений")
            count.value = needed.value
            entries = (_ProcessInfo * count.value)()
            rc = rm.RmGetList(session, ctypes.byref(needed), ctypes.byref(count), entries, ctypes.byref(reason))
            if rc == 0:
                return sorted({f"{p.app_name or p.service_name or 'Процесс'} (PID {p.process.pid})"
                               for p in entries[:count.value]})
        raise OSError("Список приложений изменяется; повторите проверку")
    finally:
        rm.RmEndSession(session)


def wait_for_unlocked(folder, logger):
    """Проверяет файлы и папки, предлагает повторить либо отменить."""
    while True:
        paths = [folder] + list(folder.rglob("*"))
        blocked = []
        for path in paths:
            error = _delete_access_error(path)
            if error not in (0, 2, 3):
                blocked.append((path, error))
        if not blocked:
            return True
        lines = [f"{p.relative_to(folder) if p != folder else p.name} (код Windows {e})"
                 for p, e in blocked]
        try:
            apps = locking_apps([p for p, _ in blocked])
        except OSError as exc:
            logger.warning("Не удалось получить список приложений: %s", exc)
            apps = []
        report = "Проблемы с доступом к файлам:\n" + "\n".join(lines)
        report += "\nПриложения, использующие эти файлы:\n" + ("\n".join(apps) if apps else "Не удалось определить; проверьте права и открытые файлы.")
        logger.warning(report)
        print("\n" + report)
        if input("Закройте приложения. Enter — проверить повторно, 0 — отменить: ").strip() == "0":
            return False


def activate_window(names, timeout=3):
    """Пытается вывести подходящее существующее окно на передний план."""
    _, user = _win()
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]
    user.IsWindowVisible.argtypes = [wintypes.HWND]
    user.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user.ShowWindowAsync.argtypes = [wintypes.HWND, ctypes.c_int]
    user.IsIconic.argtypes = [wintypes.HWND]
    user.SetForegroundWindow.argtypes = [wintypes.HWND]
    user.GetForegroundWindow.restype = wintypes.HWND
    names = tuple(n.casefold() for n in names)
    deadline = time.monotonic() + timeout
    while True:
        matches = []

        @callback_type
        def visit(hwnd, _):
            if user.IsWindowVisible(hwnd):
                buf = ctypes.create_unicode_buffer(user.GetWindowTextLengthW(hwnd) + 1)
                user.GetWindowTextW(hwnd, buf, len(buf))
                if any(n in buf.value.casefold() for n in names):
                    matches.append(hwnd)
            return True

        user.EnumWindows(visit, 0)
        for hwnd in matches:
            if user.IsIconic(hwnd):
                user.ShowWindowAsync(hwnd, 9)
            user.SetForegroundWindow(hwnd)
            if user.GetForegroundWindow() == hwnd:
                return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.25)


def open_yandex_disk(shortcut):
    """Запускает приложение без ShellExecute для .lnk, если EXE установлен."""
    base = Path(os.environ.get("APPDATA", "")) / "Yandex" / "YandexDisk2"
    candidates = []
    for exe in base.glob("*/YandexDisk2.exe"):
        try:
            version = tuple(int(part) for part in exe.parent.name.split("."))
        except ValueError:
            continue
        if exe.is_file():
            candidates.append((version, exe))
    if candidates:
        exe = max(candidates)[1]
        subprocess.Popen([str(exe), "-startmenu"], cwd=str(exe.parent))
        return
    shortcut = Path(shortcut)
    if not shortcut.is_file() or shortcut.suffix.lower() != ".lnk":
        raise FileNotFoundError(f"Яндекс.Диск не найден: {shortcut}")
    os.startfile(str(shortcut))


def open_bitrix():
    """Активирует Битрикс24; при необходимости открывает ярлык или настроенный URL."""
    names = ("Bitrix24", "Битрикс24", "Битрикс 24", "Bitrix 24")
    if activate_window(names, timeout=0):
        return True
    url = os.environ.get("ORDER_BITRIX24_URL", "").strip()
    if url:
        if not url.lower().startswith("https://"):
            raise ValueError("ORDER_BITRIX24_URL должен начинаться с https://")
        os.startfile(url)
        return activate_window(names, timeout=8)
    for var in ("APPDATA", "PROGRAMDATA"):
        base = os.environ.get(var)
        if not base:
            continue
        programs = Path(base) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
        for shortcut in programs.rglob("*.lnk"):
            if any(n.casefold() in shortcut.stem.casefold() for n in names):
                os.startfile(str(shortcut))
                return activate_window(names, timeout=8)
    return False
