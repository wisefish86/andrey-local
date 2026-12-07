"""Plan and relocate whole song directories using the app's routing rules."""
from pathlib import Path
import sys
import os
from collections import Counter
from repertoire_walk import walk_repertoire, marked_mp3s, excluded_names, linked

APP = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(APP / "src"))
sys.path.insert(0, str(APP.parent / "_common"))
from folder_routing import route_parent
from id3_io import load_tags, read_text, split_multi


def plan(root, cfg, appcfg):
    routing = appcfg["folder"].get("routing", {})
    if not routing.get("enabled", False):
        return []
    field = next(f for f in appcfg["fields"] if f["id"] == "audience")
    aliases = field.get("aliases", {})
    known = {value for value, label in field["options"]} - {field.get("placeholder_value")}
    excluded = excluded_names(cfg) | {"learn"}
    rows = []
    for folder, files in walk_repertoire(root, excluded):
        tracks = marked_mp3s(folder, files, cfg["filename_marker"])
        if folder == root or not tracks:
            continue
        row = {"source":str(folder.relative_to(root)), "status":"ok"}
        rows.append(row)
        try:
            if "_____" not in folder.name:
                raise ValueError("Имя папки не соответствует шаблону песни; перенос не выполняется")
            destinations = set()
            for track in tracks:
                values = [v for text in read_text(load_tags(track), "TIT1") for v in split_multi(text)]
                audiences = {aliases.get(v,v) for v in values if v.startswith("а-")} - {field.get("placeholder_value")}
                if len(audiences) != 1 or not audiences <= known:
                    raise ValueError(track.name + ": отсутствует однозначная известная аудитория")
                dest = route_parent(root,routing,next(iter(audiences)),[v for v in values if v.startswith("с-")]) / folder.name
                destinations.add(dest)
            if len(destinations) != 1:
                raise ValueError("Версии песни относятся к разным папкам назначения: " + " / ".join(sorted(str(p.relative_to(root)) for p in destinations)))
            dest = next(iter(destinations))
            row["target"] = str(dest.relative_to(root))
            if dest == folder:
                continue
            if dest.exists() or linked(dest):
                raise ValueError("Папка назначения уже существует: " + row["target"])
            if folder in dest.parents or not dest.resolve().is_relative_to(root):
                raise ValueError("Недопустимый путь назначения")
            if any(linked(p) for p in dest.parents if p != root and root in p.parents):
                raise ValueError("Категория назначения является ссылкой")
            row["status"] = "move"
        except (ValueError, KeyError) as exc:
            row.update(status="review", reason=str(exc))
        except Exception as exc:
            row.update(status="error", reason=str(exc))
    counts = Counter(row["target"].casefold() for row in rows if row["status"]=="move")
    sources = [root / row["source"] for row in rows]
    for row in rows:
        if row["status"] != "move":
            continue
        source = root / row["source"]
        if counts[row["target"].casefold()] > 1 or any(p != source and (source in p.parents or p in source.parents) for p in sources):
            row.update(status="review", reason="Коллизия назначения или вложенные папки песен")
    return rows


def execute(root, rows):
    for row in rows:
        if row["status"] != "move":
            continue
        source, target = root / row["source"], root / row["target"]
        try:
            if not source.is_dir() or linked(source) or target.exists() or linked(target):
                raise RuntimeError("Источник или назначение изменились после проверки")
            if any(linked(p) for p in target.parents if p != root and root in p.parents):
                raise RuntimeError("Категория является ссылкой")
            target.parent.mkdir(parents=True, exist_ok=True)
            # Same library volume: rename the entire directory, never copy/delete.
            os.rename(source, target)
            row["status"] = "moved"
        except Exception as exc:
            row.update(status="error", reason=str(exc))
