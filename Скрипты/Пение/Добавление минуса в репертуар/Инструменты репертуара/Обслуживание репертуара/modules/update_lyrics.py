"""Archive original lyrics and generate managed LRC sidecars; MP3 read-only."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import shutil
import subprocess
from html_report import render_report
from lyric_compare import compare
from mutagen.id3 import ID3, ID3NoHeaderError, USLT
from lyrics_core import canonical_lrc, zero_only, parse_lrc, authoritative_sylt, to_lrc
from repertoire_walk import excluded_names, walk_scope, song_scope, marked_mp3s, study_material
from collections import Counter
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parents[2]))
from _common.id3_io import load_tags

CONFIG = HERE / "config.json"
DATA = HERE / "data"
LEGACY_DATA = DATA / "legacy_lyrics"
STAMP = re.compile(r"\[(\d+):([0-5]?\d)(?:[.:](\d{1,3}))?\]")
META = re.compile(r"^\s*\[(?:ar|al|ti|au|by|offset|re|ve|length):.*\]\s*$", re.I)
EXT = {".txt", ".lrc"}
BACKUP_DIR = "Лирика — бэкап"
VIDEO_DIR = "Video"
VIDEO_EXT = {".mp4", ".webm", ".mkv", ".avi", ".mov", ".m4v", ".wmv"}

def digest(data):
    return hashlib.sha256(data).hexdigest()

def linked(p):
    return p.is_symlink() or getattr(p, "is_junction", lambda: False)()

def safe(root, rel):
    p = root / rel
    if not p.resolve().is_relative_to(root) or any(linked(q) for q in (p, *p.parents) if q != root and root in q.parents):
        raise ValueError(f"Небезопасный путь: {p}")
    return p

def tidy(s):
    return s.replace("\r\n", "\n").replace("\r", "\n").strip()

def plain(s):
    return tidy("\n".join(STAMP.sub("", line).strip() for line in tidy(s).split("\n") if not META.match(line)))

def timed(s):
    return any(STAMP.match(line.lstrip()) for line in s.splitlines())

def choose(values):
    unique = list(dict.fromkeys(tidy(v) for v in values if plain(v)))
    if len(unique) > 1:
        raise ValueError("Несколько разных текстов одного приоритета")
    return unique[0] if unique else ""

def sylt_text(frame):
    if frame.format != 2 or frame.type != 1:
        raise ValueError("SYLT не в миллисекундах или не является лирикой")
    lines = []
    for value, ms in sorted(frame.text, key=lambda x: x[1]):
        m, rest = divmod(ms, 60000)
        s, milli = divmod(rest, 1000)
        lines.append(f"[{m:02d}:{s:02d}.{milli:03d}]{value.strip()}")
    return "\n".join(lines)

def embedded(tags):
    target = authoritative_sylt(tags)
    if target is not None:
        return to_lrc(target), "SYLT"
    texts = [str(f.text) for f in tags.getall("USLT")]
    lrc = choose([s for s in texts if timed(s)])
    if lrc:
        return lrc, "USLT/LRC"
    return choose([s for s in texts if not timed(s)]), "USLT"

def decode(p):
    b = p.read_bytes()
    if b.startswith((b"\xff\xfe", b"\xfe\xff")):
        return b.decode("utf-16")
    try:
        return b.decode("utf-8-sig")
    except UnicodeDecodeError:
        return b.decode("cp1251")

def title_key(name):
    """Song title precedes underscores; ignore arrangement/key annotations."""
    name = re.split(r"_{2,}", name, maxsplit=1)[0]
    name = re.sub(r"\([^()]*\)|\[[^\[\]]*\]|«[^»]*»|“[^”]*”|\"[^\"]*\"", " ", name)
    name = name.casefold().replace("ё", "е")
    return " ".join(re.findall(r"[^\W_]+", name, flags=re.UNICODE))

def archive_text(mp3, files):
    exact = [p for p in files if p.stem.casefold() == mp3.stem.casefold()]
    title = title_key(mp3.stem)
    matched = [p for p in files if title and
               f" {title} " in f" {title_key(p.stem)} "]
    selected = exact or matched or (files if len(files) == 1 else [])
    if not selected and files:
        raise ValueError("Нет совпадения по названию песни: " + title +
                         "; архив: " + ", ".join(p.name for p in files))
    pairs = [(p, decode(p)) for p in selected]
    pairs = [(p, s) for p, s in pairs if plain(s)]
    preferred = [(p, s) for p, s in pairs if timed(s)] or pairs
    try:
        lyric = choose([s for p, s in preferred])
    except ValueError as exc:
        raise ValueError(str(exc) + "; кандидаты: " +
                         ", ".join(p.name for p, s in preferred)) from exc
    if not lyric:
        return "", "archive"
    source = next(p for p, s in preferred if tidy(s) == lyric)
    return lyric, "archive: " + str(source.name)

def atomic(p, data):
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=p.parent, prefix=".lyrics-")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
        os.replace(name, p)
    finally:
        if os.path.exists(name):
            os.unlink(name)

def open_chrome(path):
    candidates = [shutil.which("chrome.exe"), shutil.which("chrome")]
    for name in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        if os.environ.get(name):
            candidates.append(Path(os.environ[name]) / "Google" / "Chrome" / "Application" / "chrome.exe")
    if os.name == "nt":
        import winreg
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            for view in (0, winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY):
                try:
                    with winreg.OpenKey(hive, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe", 0, winreg.KEY_READ | view) as key:
                        candidates.append(winreg.QueryValue(key, None))
                except OSError:
                    pass
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            subprocess.Popen([str(candidate), path.resolve().as_uri()])
            return True
    return False

def main():
    from migrate_legacy import migrate
    migrate()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", nargs="?", default="all", choices=["archive", "update", "all"])
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--open-report", action="store_true", help="Открыть HTML-отчёт после ручного запуска")
    parser.add_argument("--source", type=Path)
    parser.add_argument("--report-file", type=Path)
    parser.add_argument("--no-html", action="store_true")
    parser.add_argument("--song-folder", type=Path)
    args = parser.parse_args()
    cfg = json.loads(CONFIG.read_text(encoding="utf-8-sig"))
    root = (args.source or Path(cfg["source_root"])).resolve()
    if not root.is_dir():
        parser.error("Репертуар не найден")
    backup_stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    marker = cfg["filename_marker"]
    excluded = excluded_names(cfg)
    scope = song_scope(root, args.song_folder, excluded)
    legacy_dirs = set()
    statefile = DATA / "manifests" / (digest(str(root).casefold().encode())[:24] + ".json")
    legacy_state = LEGACY_DATA / "manifests" / statefile.name
    state_source = statefile if statefile.exists() else legacy_state
    state = json.loads(state_source.read_text(encoding="utf-8")) if state_source.exists() else {"root": str(root), "files": {}}
    if state_source == legacy_state and legacy_state.exists() and args.apply:
        atomic(statefile, json.dumps(state, ensure_ascii=False, indent=2).encode("utf-8"))
    if state["root"] != str(root):
        raise RuntimeError("Реестр относится к другому репертуару")
    managed = state["files"]
    actions, issues, missing, warnings = [], [], [], []
    diagnostics = Counter()
    resolved_mp3 = set()
    protected_old = set()
    desired = {}
    seen_mp3 = set()
    def rel(p):
        return p.relative_to(root).as_posix()
    def note(p, msg):
        issues.append({"file": rel(p), "reason": str(msg)})
    def walk_error(exc):
        raise exc
    for folder, names in walk_scope(root, excluded, scope):
        if folder == root:
            continue
        paths = [folder / n for n in names if not study_material(folder / n) and not linked(folder / n) and (folder / n).is_file()]
        mp3s = marked_mp3s(folder, names, marker)
        if not mp3s:
            continue
        archivedir = folder / "TXT"
        try:
            safe(root, rel(archivedir))
            plusdir = safe(root, rel(folder / "+"))
            if plusdir.exists() and not plusdir.is_dir():
                raise ValueError("Путь + не является папкой")
            sidecars = {mp3.with_suffix(".lrc").name.casefold() for mp3 in mp3s}
            originals = [p for p in paths if p.suffix.lower() in EXT and rel(p) not in managed
                         and p.name.casefold() not in sidecars]
            virtual = {}
            moved_sources = set()
            if args.mode in {"archive", "all"}:
                # Migrate legacy archive and loose pluses without overwriting anything.
                legacy = []
                if archivedir.is_dir():
                    for current_archive, adirs, anames in os.walk(archivedir, followlinks=False, onerror=walk_error):
                        here = Path(current_archive)
                        adirs[:] = [n for n in adirs if not linked(here / n)]
                        legacy_dirs.add(rel(here))
                        legacy.extend(here / n for n in anames if not study_material(here / n) and not linked(here / n) and (here / n).is_file())
                moves = [(p, plusdir / BACKUP_DIR / p.relative_to(archivedir)
                          if p.suffix.lower() == ".lrc" and BACKUP_DIR.casefold() not in {x.casefold() for x in p.relative_to(archivedir).parts[:-1]}
                          else plusdir / p.relative_to(archivedir)) for p in legacy]
                moves += [(p, plusdir / p.name) for p in originals]
                moves += [(p, plusdir / p.name) for p in paths
                          if p.suffix.lower() == ".mp3" and marker not in p.name]
                moves += [(p, folder / VIDEO_DIR / p.name) for p in paths
                          if p.suffix.casefold() in VIDEO_EXT]
                # Also identify old backups already migrated by an earlier release:
                # only explicit TXT.lrc or clearly named backup files, never a paired LRC.
                if plusdir.is_dir():
                    paired = {q.with_suffix(".lrc").name.casefold() for q in plusdir.iterdir()
                              if q.is_file() and q.suffix.lower() == ".mp3"}
                    moves.extend((q, plusdir / BACKUP_DIR / q.name) for q in plusdir.iterdir()
                                 if q.is_file() and not linked(q) and q.suffix.lower() == ".lrc"
                                 and q.name.casefold() not in paired
                                 and q.stem.casefold() in {"txt", "лирика бэкап", "лирика — бэкап"})
                reserved = {a["dest"].casefold() for a in actions if "dest" in a}
                for p, dest in moves:
                    safe(root, rel(dest))
                    if dest.exists() or linked(dest) or rel(dest).casefold() in reserved:
                        warnings.append({"file": rel(p), "reason": "Конфликт переноса; исходник оставлен", "dest": rel(dest)})
                        continue
                    reserved.add(rel(dest).casefold())
                    actions.append({"action":"archive","file":rel(p),"dest":rel(dest),"sha":digest(p.read_bytes())})
                    if dest.is_relative_to(plusdir):
                        virtual[dest] = p
                    moved_sources.add(p)
                if args.mode == "archive":
                    continue
            if any(p not in moved_sources for p in originals):
                warnings.append({"file": rel(folder), "reason": "Есть исходные тексты рядом с минусовками; запустите архивирование для переноса в +"})
            archived = []
            groups = {}
            if archivedir.is_dir():
                archived.extend(p for p in archivedir.iterdir() if p not in moved_sources and p.is_file() and not study_material(p) and not linked(p) and p.suffix.lower() == ".txt")
            if plusdir.is_dir():
                for pc, pd, pn in os.walk(plusdir, followlinks=False, onerror=walk_error):
                    pf = Path(pc)
                    pd[:] = [n for n in pd if n.casefold() not in excluded and not linked(pf / n)]
                    groups[pf] = {pf / n: pf / n for n in pn if pf / n not in moved_sources
                                  and not linked(pf / n) and (pf / n).is_file()}
            for dest, origin in virtual.items():
                if any(x.casefold() in excluded for x in dest.relative_to(plusdir).parts[:-1]):
                    continue
                groups.setdefault(dest.parent, {})[dest] = origin
            for pf, local in groups.items():
                texts = [q for q in local if not study_material(q) and q.suffix.lower() in EXT
                         and not (q.suffix.lower() == ".lrc" and q.stem.casefold() in {"txt", "лирика бэкап", "лирика — бэкап"})]
                audio = [q for q in local if not study_material(q) and q.suffix.lower() == ".mp3" and marker not in q.name]
                archived.extend(local[q] for q in texts)
                if not audio and not texts:
                    continue
                if len(audio) > 1:
                    warnings.append({"file":rel(pf),
                                     "reason":f"Несколько плюсовок ({len(audio)}): проверьте, нет ли среди них минусовки без маркера; обработка продолжается",
                                     "pluses":[q.name for q in sorted(audio)]})
                try:
                    if not audio:
                        raise ValueError("Нет плюсовок")
                    raw_by_file = {q: decode(local[q]) for q in texts}
                    normalized = {q: tidy(plain(raw)) for q, raw in raw_by_file.items()}
                    def pairing_key(p):
                        name = re.sub(r"\s*\(minus\)\s*$", "", p.stem, flags=re.I)
                        return tuple(w for w in re.findall(r"[^\W_]+", name.casefold())
                                     if w not in {"it", "s"})
                    destinations = {safe(root, rel(song.with_suffix(".txt"))) for song in audio}
                    if len({str(q).casefold() for q in destinations}) != len(audio):
                        raise ValueError("Совпадают имена плюсовок")
                    pending, used = [], {}
                    for song in sorted(audio):
                        dest = safe(root, rel(song.with_suffix(".txt")))
                        exact = [q for q in texts if q.stem.casefold() == song.stem.casefold()]
                        txt = [q for q in exact if q.suffix.lower() == ".txt"]
                        matched = txt or exact or [q for q in texts if pairing_key(q) == pairing_key(song)]
                        candidates = matched or texts
                        original = None
                        try:
                            tags = ID3(local[song])
                        except ID3NoHeaderError:
                            tags = ID3()
                        if candidates:
                            if any(not normalized[q] for q in candidates) or len({normalized[q] for q in candidates}) != 1:
                                raise ValueError("Нет однозначного текста для " + song.name)
                            original = candidates[0]
                            raw = normalized[original]
                        else:
                            raw = choose([plain(f.text) for f in tags.getall("USLT")])
                            if not raw:
                                raise ValueError("Нет текста песни: " + song.name)
                        data = (raw + "\n").encode("utf-8")
                        existing = next((q for q in texts if q.name.casefold() == dest.name.casefold()), None)
                        oldsha = digest(local[existing].read_bytes()) if existing else None
                        # Preserve unchanged TXT formatting/encoding when its plain
                        # content already matches and contains no timing metadata.
                        if existing and not timed(raw_by_file[existing]) and tidy(raw_by_file[existing]) == raw:
                            sha = oldsha
                        else:
                            sha = digest(data)
                            pending.append({"action":"plus_write","file":rel(dest),"sha":sha,
                                            "oldsha":oldsha,"text":data.decode("utf-8")})
                        check = {"file":rel(dest),"sha":sha}
                        frames = tags.getall("USLT")
                        if not frames or any(tidy(f.text) != raw for f in frames):
                            pending.append({"action":"plus_embed","file":rel(song),
                                            "text":raw,"txt":check,
                                            "oldsha":digest(local[song].read_bytes())})
                        if original is not None and original not in destinations:
                            used.setdefault(original, []).append(check)
                        # Retire matching legacy LRC only if its text agrees;
                        # preserve differing LRC as an unresolved alternate.
                        for q in exact:
                            if q.suffix.lower() == ".lrc" and normalized[q] == raw and q != original:
                                used.setdefault(q, []).append(check)
                        for q in exact:
                            if q.suffix.lower() == ".lrc" and normalized[q] != raw:
                                warnings.append({"file":rel(q),"reason":"Старый LRC отличается от основного TXT; сохранён"})
                    for q, checks in used.items():
                        if q in destinations:
                            continue
                        pending.append({"action":"plus_convert_cleanup","file":rel(q),
                                        "sha":digest(local[q].read_bytes()),"replacements":checks,
                                        "preserve_original":True})
                    actions.extend(pending)
                except Exception as exc:
                    warnings.append({"file":rel(pf),"reason":"Требуется ручной разбор: "+str(exc),
                                     "pluses":[q.name for q in audio],"texts":[q.name for q in texts]})
            archived.extend(q for q in originals if q not in moved_sources and q.suffix.lower() == ".txt")
            for mp3 in mp3s:
                seen_mp3.add(rel(mp3))
                try:
                    dest = safe(root, rel(mp3.with_suffix(".lrc")))
                    key = rel(dest)
                    previous_lyric = decode(dest) if dest.is_file() else ""
                    # An orphaned managed LRC may be the only surviving copy after a rename.
                    orphaned = [old for old, record in managed.items()
                                if Path(old).suffix.lower() == ".lrc"
                                and Path(old).parent == Path(key).parent
                                and not safe(root, record["mp3"]).exists()
                                and safe(root, old).is_file()
                                and title_key(Path(old).stem) == title_key(mp3.stem)]
                    lyric, source = embedded(load_tags(mp3))
                    reason = ""
                    if not plain(lyric) and plain(previous_lyric) and timed(previous_lyric):
                        reason = "Встроенная лирика исчезла; сохранён существующий LRC"
                    elif timed(previous_lyric) and not timed(lyric):
                        reason = "Синхронная лирика исчезла из MP3; сохранён прежний LRC с метками"
                    elif source != "SYLT" and plain(previous_lyric) and plain(lyric) and len(plain(lyric)) < len(plain(previous_lyric)) * 0.6:
                        reason = "Встроенный текст существенно сократился; сохранён прежний LRC для проверки"
                    if reason:
                        warnings.append({"file": rel(mp3), "reason": reason, "recovery": key})
                        protected_old.update(orphaned)
                        if key in managed and digest(dest.read_bytes()) != managed[key]["sha"]:
                            warnings.append({"file": key, "reason": "LRC изменён вручную; оставлен без изменений"})
                        continue
                    if orphaned and (not plain(lyric) or not timed(lyric)):
                        protected_old.update(orphaned)
                        warnings.append({"file": rel(mp3), "reason": "Возможное переименование и потеря синхронной лирики; старые LRC сохранены, проверьте соответствие версии", "recovery": orphaned})
                        continue
                    if not lyric:
                        lyric, source = archive_text(mp3, archived)
                        # Text from a plus/legacy archive is not timed to this arrangement.
                        lyric = plain(lyric)
                    if not plain(lyric) and plain(previous_lyric):
                        warnings.append({"file":rel(mp3),"reason":"Источник текста отсутствует; сохранён прежний LRC","recovery":key})
                        continue
                    if not plain(lyric):
                        missing.append(rel(mp3))
                        note(mp3, "Текст отсутствует: нет пригодной встроенной лирики или архивного текста")
                        continue
                    for ext, value in ((".lrc", tidy(lyric)),):
                        dest = mp3.with_suffix(ext)
                        key = rel(dest)
                        safe(root, key)
                        data = (value + "\n").encode("utf-8")
                        if key in desired:
                            raise ValueError("Коллизия имени")
                        desired[key] = (data, rel(mp3), source)
                except Exception as exc:
                    note(mp3, exc)
        except Exception as exc:
            note(folder, exc)
    if args.mode in {"update", "all"}:
        if not seen_mp3:
            issues.append({"reason":"Не найдено минусовок; очистка запрещена"})
        for key, (data, mp3, source) in desired.items():
            dest = safe(root, key)
            newsha = digest(data)
            oldsha = digest(dest.read_bytes()) if dest.is_file() else None
            if dest.is_file():
                difference = compare(decode(dest), data.decode("utf-8"))
                zero_update = zero_only(parse_lrc(decode(dest)), parse_lrc(data.decode("utf-8")))
                if difference is None and not zero_update:
                    # Do not rewrite formatting or adopt a byte hash that was not read.
                    diagnostics["matching_existing_lrc"] += 1
                    resolved_mp3.add(mp3)
                    actions.append({"action":"keep","file":key,"sha":oldsha,"oldsha":oldsha,"mp3":mp3,"source":source})
                    continue
                # A known unchanged generated file may follow a legitimate MP3
                # update. Unknown or manually edited files need a choice.
                # A matching timed sidecar with only caret edits is a routine
                # update from embedded lyrics, including previously unowned LRC.
                if not (source == "SYLT" or zero_update) and (key not in managed or oldsha != managed[key]["sha"]):
                    reason = ("Различаются временные метки" if difference["kind"] == "timing"
                              else "Различается текст песни")
                    warnings.append({"file":key,"reason":reason+"; существующий LRC сохранён",
                                     "source":source,"mp3":mp3,"diff":difference})
                    continue
            resolved_mp3.add(mp3)
            actions.append({"action":"keep" if oldsha == newsha else "write","file":key,"sha":newsha,"oldsha":oldsha,"mp3":mp3,"source":source})
        # Remove stale output only when its associated MP3 is gone, never on a failed lyrics read.
        for key, record in managed.items():
            if study_material(Path(key)) or study_material(Path(record['mp3'])):
                continue
            if scope is not None and Path(key).parent != scope.relative_to(root):
                continue
            if key in desired or key in protected_old:
                continue
            old_mp3 = safe(root, record["mp3"])
            if any(part.casefold() in excluded for part in Path(key).parts[:-1]):
                continue
            if old_mp3.exists():
                if Path(key).suffix.lower() != ".txt" or record["mp3"] not in resolved_mp3:
                    continue
                old_path = safe(root, key)
                replacement = desired.get(str(Path(key).with_suffix(".lrc").as_posix()))
                if old_path.is_file() and (not replacement or plain(decode(old_path)) != plain(replacement[0].decode("utf-8"))):
                    warnings.append({"file": key, "reason": "Старый TXT отличается от LRC; сохранён для проверки"})
                    continue
            else:
                # Retain old text unless an equivalent replacement is planned nearby.
                old_path = safe(root, key)
                if old_path.is_file():
                    old_text = decode(old_path)
                    replacements = [(data, mp3) for newkey, (data, mp3, source) in desired.items()
                                    if Path(newkey).parent == Path(key).parent
                                    and mp3 in resolved_mp3
                                    and title_key(Path(newkey).stem) == title_key(Path(key).stem)]
                    if not replacements or not any(
                        tidy(old_text) == tidy(data.decode("utf-8")) if Path(key).suffix.lower() == ".lrc"
                        else plain(old_text) == plain(data.decode("utf-8"))
                        for data, mp3 in replacements):
                        warnings.append({"file": key, "reason": "MP3 отсутствует; прежний текст сохранён до подтверждения равноценной замены"})
                        continue
            p = safe(root, key)
            if p.exists() and digest(p.read_bytes()) != record["sha"]:
                note(p, "Старый текст изменён вручную; не удаляем")
                continue
            actions.append({"action":"delete","file":key,"sha":record["sha"]})
    # Local lyrics problems must not prevent safe writes elsewhere.
    # Keep destructive cleanup disabled whenever the scan is incomplete.
    # Move sources before converting; all writes precede cleanup of old minus files.
    order = {"archive": 0, "plus_write": 1, "plus_embed": 2, "plus_convert_cleanup": 3, "write": 4, "keep": 4, "delete": 5}
    actions.sort(key=lambda a: order[a["action"]])
    planned_counts = dict(Counter(a["action"] for a in actions))
    blocked = bool(issues) and (args.mode == "archive" or not seen_mp3)
    executable = [] if blocked else [
        a for a in actions if not (issues and a["action"] in {"delete"})
    ]
    completed = Counter()
    report = {"mode":args.mode,"apply":args.apply,"root":str(root),"actions":actions,"issues":issues,"missing":missing,"warnings":warnings}
    reportfile = args.report_file or DATA / "reports" / (datetime.now().strftime("%Y%m%d_%H%M%S_%f") + ".json")
    def save_report():
        atomic(reportfile, json.dumps(report, ensure_ascii=False, indent=2).encode("utf-8"))
    report["diagnostics"] = dict(diagnostics)
    report["planned_counts"] = planned_counts
    report["completed_counts"] = {}
    report["deferred_count"] = len(actions) - len(executable)
    report["completed"] = False
    save_report()
    if args.apply and not blocked:
        try:
            for a in executable:
                p = safe(root, a["file"])
                kind = a["action"]
                if kind == "archive":
                    dest = safe(root, a["dest"])
                    if dest.exists() or linked(dest) or digest(p.read_bytes()) != a["sha"]:
                        raise RuntimeError("Файл изменился после планирования")
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    # Exclusive copy first; original removed only after verification.
                    with dest.open("xb") as f:
                        f.write(p.read_bytes())
                    if digest(dest.read_bytes()) != a["sha"] or digest(p.read_bytes()) != a["sha"]:
                        raise RuntimeError("Контрольная сумма архива не совпала")
                    p.unlink()
                elif kind == "plus_write":
                    current = digest(p.read_bytes()) if p.is_file() else None
                    if linked(p) or current != a["oldsha"]:
                        raise RuntimeError("TXT плюсовки изменился после планирования")
                    data = a["text"].encode("utf-8")
                    if digest(data) != a["sha"]:
                        raise RuntimeError("Контрольная сумма текста плюсовки не совпала")
                    if current is not None:
                        backup = DATA / "plus_lyrics_backups" / backup_stamp / a["file"]
                        backup.parent.mkdir(parents=True, exist_ok=True)
                        with backup.open("xb") as stream:
                            stream.write(p.read_bytes())
                        if digest(backup.read_bytes()) != current:
                            raise RuntimeError("Резервная копия TXT не совпала")
                    atomic(p, data)
                elif kind == "plus_embed":
                    txt = safe(root, a["txt"]["file"])
                    if digest(txt.read_bytes()) != a["txt"]["sha"] or digest(p.read_bytes()) != a["oldsha"]:
                        raise RuntimeError("Плюсовка или её TXT изменились после планирования")
                    backup = DATA / "plus_mp3_backups" / backup_stamp / a["file"]
                    backup.parent.mkdir(parents=True, exist_ok=True)
                    with backup.open("xb") as stream:
                        stream.write(p.read_bytes())
                    if digest(backup.read_bytes()) != a["oldsha"]:
                        raise RuntimeError("Резервная копия MP3 не совпала")
                    try:
                        try:
                            tags = ID3(p)
                        except ID3NoHeaderError:
                            tags = ID3()
                        frames = tags.getall("USLT")
                        if frames:
                            for frame in frames:
                                frame.text = a["text"]
                        else:
                            tags.add(USLT(encoding=3, lang="und", desc="", text=a["text"]))
                        tags.save(p, v2_version=tags.version[1] if tags.version[1] in (3,4) else 4)
                        verified = ID3(p).getall("USLT")
                        if not verified or any(tidy(f.text) != a["text"] for f in verified):
                            raise RuntimeError("Встроенная лирика плюсовки не прошла проверку")
                    except Exception:
                        shutil.copy2(backup, p)
                        raise
                elif kind == "plus_convert_cleanup":
                    checks = a.get("replacements") or [{"file":a["replacement"],"sha":a["replacement_sha"]}]
                    for check in checks:
                        replacement = safe(root, check["file"])
                        if not replacement.is_file() or digest(replacement.read_bytes()) != check["sha"]:
                            raise RuntimeError("Не подтверждена сохранность всех LRC плюсовок")
                    if digest(p.read_bytes()) != a["sha"]:
                        raise RuntimeError("Исходный текст изменился")
                    if a.get("preserve_original"):
                        backup = DATA / "plus_lyrics_backups" / backup_stamp / a["file"]
                        backup.parent.mkdir(parents=True, exist_ok=True)
                        with backup.open("xb") as stream:
                            stream.write(p.read_bytes())
                        if digest(backup.read_bytes()) != a["sha"]:
                            raise RuntimeError("Резервная копия исходного текста не совпала")
                    p.unlink()
                elif kind in {"write","keep"}:
                    current = digest(p.read_bytes()) if p.is_file() else None
                    if current != a["oldsha"]:
                        raise RuntimeError("Файл изменился после планирования")
                    if kind == "write":
                        if p.is_file():
                            backup = DATA / "lrc_backups" / backup_stamp / a["file"]
                            backup.parent.mkdir(parents=True, exist_ok=True)
                            with backup.open("xb") as stream:
                                stream.write(p.read_bytes())
                            if digest(backup.read_bytes()) != current:
                                raise RuntimeError("Резервная копия LRC не совпала")
                        atomic(p, desired[a["file"]][0])
                    managed[a["file"]] = {"sha":a["sha"],"mp3":a["mp3"]}
                    atomic(statefile, json.dumps(state, ensure_ascii=False, indent=2).encode("utf-8"))
                elif kind == "delete":
                    if p.exists():
                        if digest(p.read_bytes()) != a["sha"]:
                            raise RuntimeError("Старый текст изменился")
                        p.unlink()
                    managed.pop(a["file"], None)
                    atomic(statefile, json.dumps(state, ensure_ascii=False, indent=2).encode("utf-8"))
                completed[kind] += 1
            if args.mode in {"archive", "all"}:
                for old in sorted(legacy_dirs, key=lambda x: -len(Path(x).parts)):
                    folder = safe(root, old)
                    if folder.is_dir():
                        try:
                            folder.rmdir()
                        except OSError:
                            pass
            report["completed"] = not issues and len(executable) == len(actions)
        except Exception as exc:
            issues.append({"reason":str(exc)})
        report["completed_counts"] = dict(completed)
        save_report()
    print("Режим:", "Обслуживание репертуара" if args.mode == "all" else args.mode, "ВЫПОЛНЕНИЕ" if args.apply else "ПРЕДПРОСМОТР")
    print("Запланировано:", planned_counts)
    if args.apply:
        print("Фактически выполнено:", dict(completed))
        print("Не выполнено:", len(actions) - sum(completed.values()))
        if blocked:
            print("Выполнение заблокировано: ошибка архивирования или нет обработанных минусовок")
        elif issues:
            print("Обработка частичная: проблемные файлы пропущены; при ошибках проверки очистка отложена")
    elif issues:
        print("При выполнении: безопасные записи разрешены, очистка отложена" if not blocked else "Выполнение заблокировано")
    print("Без текста:", len(missing))
    print("Ошибок:", len(issues))
    print("Предупреждений:", len(warnings))
    print("Совпадающих существующих LRC (не ошибки):", diagnostics["matching_existing_lrc"])
    for item in warnings:
        print(f"ПРЕДУПРЕЖДЕНИЕ: {item['file']} — {item['reason']}")
        if "pluses" in item or "texts" in item:
            print("  Плюсовки:", "; ".join(item.get("pluses", [])) or "нет")
            print("  Тексты:", "; ".join(item.get("texts", [])) or "нет")
    for item in issues:
        print(f"ОШИБКА: {item.get('file', '')} — {item['reason']}")
    print("JSON-отчёт:", reportfile)
    if args.no_html:
        return int(bool(issues))
    htmlfile = reportfile.with_suffix(".html")
    try:
        atomic(htmlfile, render_report(report, reportfile).encode("utf-8"))
        print("HTML-отчёт:", htmlfile)
        if args.open_report and not open_chrome(htmlfile):
            print("Google Chrome не найден; откройте HTML-отчёт в Chrome вручную")
    except Exception as exc:
        print("Ошибка HTML-отчёта:", exc)
        return 1
    return int(bool(issues))

if __name__ == "__main__":
    sys.exit(main())
