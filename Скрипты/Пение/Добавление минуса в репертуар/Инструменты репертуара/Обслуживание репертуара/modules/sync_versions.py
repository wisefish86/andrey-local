"""Синхронизация общего тега в- у прямых MP3-версий одной папки.

По умолчанию только проверка. Запись возможна лишь с --apply.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import re
import shutil
import sys

ROOT = Path(__file__).resolve().parents[3]
VERSION_DATA = Path(__file__).resolve().parents[1] / "data" / "versions"
MAINTENANCE_CONFIG = Path(__file__).resolve().parents[1] / "config.json"
PENIE = ROOT.parent
sys.path.insert(0, str(PENIE / "_common"))
from id3_io import read_text, split_multi  # noqa: E402
from mutagen.id3 import ID3, TCOM, TIT1  # noqa: E402
from repertoire_walk import excluded_names, marked_mp3s, walk_repertoire

VERSION_PREFIX = "в-"
MARKER = "֎"
SEPARATOR = "_____"


def version_values(tags: ID3) -> list[str]:
    return list(dict.fromkeys(p.strip() for txt in read_text(tags, "TCOM")
                              for p in split_multi(txt)
                              if p.strip().casefold().startswith(VERSION_PREFIX)))


def current_version(tags: ID3) -> str:
    values = version_values(tags)
    return values[0] if values else ""


VARIANT_WORDS = ("cover", "кавер", "remix", "ремикс", "mix", "акустика",
                 "acoustic", "acoustics", "live", "unplugged", "instrumental",
                 "инструментал", "version", "ver.", "slow", "country", "edit", "remaster")


def normalize_title(title: str) -> tuple[str, bool]:
    """Remove edition metadata, preserve meaningful parenthetical titles."""
    variant = False
    while True:
        found = re.search(r"\s*\(([^()]*)\)\s*$", title)
        if not found:
            break
        words = found.group(1).casefold()
        if not any(re.search(r"(?<!\w)" + re.escape(word) + r"(?!\w)", words)
                   for word in VARIANT_WORDS):
            break
        title = title[:found.start()].strip()
        variant = True
    title = re.sub(r"\s*\[[+-]?[0-9]+\]\s*$", "", title).strip()
    return title, variant


def clean_old_group(tags):
    values = [part for value in read_text(tags, "TIT1") for part in split_multi(value)]
    remaining = [part for part in values if not part.casefold().startswith("в-")]
    if values != remaining:
        tags.delall("TIT1")
        if remaining:
            tags.add(TIT1(encoding=3, text=["; ".join(remaining)]))

def legacy_work_tag(tags):
    parts = [x for value in read_text(tags, "TIT1") for x in split_multi(value)]
    return next((x for x in parts if x.casefold().startswith("в-")), "")


def manual_original_tag(title: str, artist: str) -> str:
    """Canonical shared version for covers without an MP3 of the original."""
    title, artist = title.strip(), artist.strip()
    if not title or not artist:
        raise ValueError("Укажи название произведения и исполнителя оригинала.")
    if any(ch in title + artist for ch in (";", "\\n", "\\r")):
        raise ValueError("В названии и исполнителе нельзя использовать ; или перенос строки.")
    return VERSION_PREFIX + "-".join((title + " " + artist).split())


def generated_version(folder_name: str, separator: str = SEPARATOR) -> str:
    if separator not in folder_name:
        raise ValueError("В имени папки отсутствует разделитель: " + folder_name)
    title = folder_name.split(separator, 1)[0].strip()
    title, _ = normalize_title(title)
    if not title:
        raise ValueError("Не удалось выделить название песни из папки: " + folder_name)
    return VERSION_PREFIX + "-".join(title.split())


def song_folder_info(folder: Path, separator: str = SEPARATOR):
    """Return (title, artist, normalized_title, edition_flag), or None."""
    if separator not in folder.name:
        return None
    title, artist = [part.strip() for part in folder.name.split(separator, 1)]
    if not title or not artist:
        return None
    base, variant = normalize_title(title)
    return title, artist, base, variant


def version_song_folders(library: Path, marker: str = MARKER,
                         separator: str = SEPARATOR):
    """Song folders at ANY depth, except maintenance exclusions and symlinks.

    The editor and automated version stage share this source of candidates.
    """
    cfg = json.loads(MAINTENANCE_CONFIG.read_text(encoding="utf-8-sig"))
    excluded = excluded_names(cfg)
    for folder, filenames in walk_repertoire(library, excluded):
        if folder == library or song_folder_info(folder, separator) is None:
            continue
        tracks = marked_mp3s(folder, filenames, marker)
        if tracks:
            yield folder, tracks


def cross_folder_suggestions(library: Path, marker: str = MARKER,
                             separator: str = SEPARATOR) -> list[dict]:
    """Report candidates only. Never use fuzzy matches to rewrite ID3."""
    from collections import defaultdict
    groups = defaultdict(list)
    for folder, files in version_song_folders(library, marker, separator):
        info = song_folder_info(folder, separator)
        if info is None:
            continue
        title, artist, base, variant = info
        groups[base.casefold()].append({"folder": str(folder), "title": title,
                                        "artist": artist, "variant": variant,
                                        "files": [str(p) for p in files]})
    proposals = []
    for base, items in sorted(groups.items()):
        if len(items) < 2 or not any(x["variant"] for x in items):
            continue
        originals = [x for x in items if not x["variant"]]
        versions = [x for x in items if x["variant"]]
        # Same-artist versions: likely match. Different performers: ask the user.
        for item in versions:
            # Explicit existing tags are authoritative, even if the original
            # lives elsewhere or is absent. Conflicts are handled by the planner.
            try:
                if any(version_values(ID3(Path(p))) for p in item["files"]):
                    continue
            except Exception:
                # The planner will report the unreadable file.
                continue
            matching = [x for x in originals if x["artist"].casefold() == item["artist"].casefold()]
            if len(matching) == 1:
                status, choices = "likely", matching
            elif len(originals) == 1:
                status, choices = "review", originals
            else:
                status, choices = "ambiguous", originals
            proposals.append({"title": base, "version": item, "status": status,
                              "possible_originals": choices,
                              "action": "review_only"})
    return proposals


def duplicate_title_targets(library: Path, marker: str = MARKER,
                            separator: str = SEPARATOR) -> dict[str, str]:
    """Distinguish unqualified originals sharing a title across performers."""
    from collections import defaultdict
    groups = defaultdict(list)
    for folder, _files in version_song_folders(library, marker, separator):
        info = song_folder_info(folder, separator)
        if info is None:
            continue
        _, artist, base, variant = info
        if not variant:
            groups[base.casefold()].append((folder, base, artist))
    targets = {}
    for originals in groups.values():
        if len({a.casefold() for _, _, a in originals}) > 1:
            for folder, base, artist in originals:
                targets[str(folder)] = VERSION_PREFIX + "-".join((base + " " + artist).split())
    return targets


def planned_folders(library: Path, marker: str = MARKER, separator: str = SEPARATOR):
    """Проверка всех папок песен, включая тематические и вложенные."""
    result = []
    duplicate_targets = duplicate_title_targets(library, marker, separator)
    pending_covers = {v["version"]["folder"]: v for v in cross_folder_suggestions(library, marker, separator)}
    for folder, files in version_song_folders(library, marker, separator):
        forced = duplicate_targets.get(str(folder))
        try:
            entries = [(p, ID3(p)) for p in files]
            explicit = {value for _, tags in entries for value in version_values(tags)}
            if len(explicit) > 1:
                result.append({"folder":str(folder),"status":"review",
                               "question":"Различные существующие теги TCOM в-: " + " / ".join(sorted(explicit)),
                               "options":sorted(explicit),"changes":[]})
                continue
            selected = next(iter(explicit), "")
            if not selected and str(folder) in pending_covers:
                option = pending_covers[str(folder)]
                result.append({"folder":str(folder),"status":"review",
                               "question":"К какому оригиналу относится эта версия?",
                               "options":[x["folder"] for x in option["possible_originals"]],
                               "changes":[]})
                continue
            legacy = {legacy_work_tag(tags) for _, tags in entries} - {""}
            if not selected and len(legacy) > 1:
                result.append({"folder":str(folder),"status":"review",
                               "question":"Различные старые теги версий TIT1",
                               "options":sorted(legacy),"changes":[]})
                continue
            if len(files) < 2 and not forced and not legacy and not selected:
                continue
            selected = selected or next(iter(legacy), "")
            target = selected or forced or generated_version(folder.name, separator)
            changes = [str(p) for p, tags in entries if current_version(tags) != target or legacy_work_tag(tags)]
            result.append({"folder": str(folder), "target": target, "files": [str(p) for p in files],
                           "changes": changes, "source": "existing" if selected else ("duplicate_title" if forced else "folder"),
                           "status": "change" if changes else "ok"})
        except Exception as exc:
            result.append({"folder": str(folder), "status": "error", "error": str(exc), "changes": []})
    return result


def apply_changes(plan: list[dict], backup_root: Path) -> tuple[int, list[dict]]:
    changed = 0
    failures = []
    for item in plan:
        if item["status"] != "change":
            continue
        paths = [Path(p) for p in item["changes"]]
        try:
            # Уникальный каталог на каждую папку; копии всех изменяемых MP3 до первой записи.
            dest = backup_root / f"{len(failures):03d}_{Path(item['folder']).name}"
            if dest.exists():
                dest = backup_root / f"{len(failures):03d}_{Path(item['folder']).name}_{len(list(backup_root.iterdir()))}"
            dest.mkdir(parents=True, exist_ok=False)
            for p in paths:
                shutil.copy2(p, dest / p.name)
            for p in paths:
                tags = ID3(p)
                parts = [v for txt in read_text(tags, "TCOM") for v in split_multi(txt)]
                parts = [v for v in parts if not v.strip().casefold().startswith(VERSION_PREFIX)]
                parts.append(item["target"])
                tags.delall("TCOM")
                tags.add(TCOM(encoding=3, text=["; ".join(parts)]))
                clean_old_group(tags)
                tags.save(p)
                changed += 1
        except Exception as exc:
            failures.append({"folder": item["folder"], "error": str(exc)})
    return changed, failures


def main(argv=None) -> int:
    from migrate_legacy import migrate
    migrate()
    parser = argparse.ArgumentParser(description="Проверка и синхронизация тегов в-")
    parser.add_argument("--apply", action="store_true", help="Применить изменения после создания резервных копий")
    parser.add_argument("--root", type=Path, help="Переопределить каталог минусов (для тестов)")
    parser.add_argument("--report-dir", type=Path, help="Каталог отчётов")
    parser.add_argument("--report-file", type=Path)
    parser.add_argument("--safe-only", action="store_true")
    args = parser.parse_args(argv)
    try:
        config = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
        library = args.root or Path(config["paths"]["library_root"])
        if not library.is_dir():
            raise FileNotFoundError(f"Не найдена фонотека: {library}")
        separator = config["filename"]["separator"]
        marker = config["filename"]["info_separator"]
        plan = planned_folders(library, marker, separator)
        if args.safe_only:
            for entry in plan:
                if entry["status"] != "change":
                    continue
                try:
                    tags_list = [ID3(Path(p)) for p in entry.get("files", [])]
                    values = {v for tags in tags_list for v in version_values(tags)}
                    if not values:
                        values = {legacy_work_tag(tags) for tags in tags_list}
                    values.discard("")
                    if len(values) > 1 or (values and entry["target"] not in values):
                        entry.update(status="review", question="Различные существующие теги версий; нужен ручной выбор",
                                     options=sorted(values), changes=[])
                except Exception as exc:
                    entry.update(status="error", error=str(exc), changes=[])
        report_dir = args.report_dir or VERSION_DATA / "reports"
        report_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        changed, errors = (0, [])
        if args.apply:
            changed, errors = apply_changes(plan, report_dir / f"backup_{stamp}")
        suggestions = cross_folder_suggestions(library, marker, separator)
        summary = dict(cross_folder_suggestions=suggestions,
                       mode="apply" if args.apply else "preview", library=str(library),
                       folders=len(plan), review_folders=sum(x["status"] == "review" for x in plan), pending_files=sum(len(v["changes"]) for v in plan),
                       written_files=changed, errors=errors, plan=plan)
        destination = args.report_file or report_dir / f"{summary['mode']}_{stamp}.json"
        destination.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        for entry in plan:
            print(f"{entry['status'].upper()}: {Path(entry['folder']).name} | {entry.get('target', entry.get('error', ''))} | исправить {len(entry['changes'])}")
        print(f"Папок: {len(plan)}; нужно исправить MP3: {summary['pending_files']}; записано: {changed}; ошибок: {len(errors) + sum(e['status'] == 'error' for e in plan)}")
        print(f"Предложений по разным папкам: {len(suggestions)} (только в отчёте; без записи).")
        for item in plan:
            if item["status"] == "review":
                print("ВОПРОС:", Path(item["folder"]).name, "->", " / ".join(Path(p).name for p in item["options"]))
        print("Отчёт:", destination)
        return 1 if errors or any(e["status"] == "error" for e in plan) else 0
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print("ОШИБКА:", exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
