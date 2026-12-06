"""Read-only embedded lyrics check. The manual editor uses the same inspector."""
import argparse
import json
import os
import shutil
import hashlib
from datetime import datetime
from mutagen.id3 import ID3, USLT
from pathlib import Path
from lyrics_core import inspect_file, to_lrc, initial_zero_repair, sylt_lines, canonical_lrc, has_lrc_timestamps
from repertoire_walk import excluded_names, walk_scope, song_scope, marked_mp3s

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--report-file", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--song-folder", type=Path)
    args = parser.parse_args()
    root = args.source.resolve()
    cfg = json.loads(args.config.read_text(encoding="utf-8-sig"))
    excluded = excluded_names(cfg)
    scope = song_scope(root, args.song_folder, excluded)
    report = {"issues": [], "warnings": [], "checked": 0,
              "planned_counts":{"Проверено MP3":0,"Обновление USLT из SYLT":0},
              "completed_counts":{"Обновление USLT из SYLT":0}}
    for key in ("planned_counts", "completed_counts"):
        report[key]["Удаление пустых начальных меток"] = 0
    backup_root = Path(__file__).resolve().parents[1] / "data" / "lyrics_backups" / datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    for folder, names in walk_scope(root, excluded, scope):
        for path in marked_mp3s(folder, names, cfg["filename_marker"]):
            report["checked"] += 1
            rel = path.relative_to(root).as_posix()
            try:
                entry = inspect_file(path)
                if entry.status in {"Обновление USLT", "Удаление нулевых меток"}:
                    zero = entry.status == "Удаление нулевых меток"
                    counter = "Удаление пустых начальных меток" if zero else "Обновление USLT из SYLT"
                    report["planned_counts"][counter] += 1
                    if args.apply:
                        tags = ID3(path)
                        # Reinspect to avoid writing a stale decision.
                        fresh = inspect_file(path)
                        if fresh.status != entry.status or fresh.sylt_lines != entry.sylt_lines or fresh.uslt_lines != entry.uslt_lines:
                            raise RuntimeError("Лирика изменилась во время проверки")
                        backup = backup_root / rel
                        backup.parent.mkdir(parents=True, exist_ok=True)
                        with path.open("rb") as src, backup.open("xb") as dst:
                            shutil.copyfileobj(src, dst)
                        def digest(p):
                            with p.open("rb") as stream:
                                return hashlib.file_digest(stream, "sha256").digest()
                        if digest(path) != digest(backup):
                            raise RuntimeError("Резервная копия не совпала")
                        try:
                            for frame in tags.getall("SYLT"):
                                # Preserve all original SYLT text and metadata; only
                                # remove the explicitly authorized empty zero prefix.
                                while frame.text and frame.text[0][1] == 0 and not frame.text[0][0].strip():
                                    frame.text = frame.text[1:]
                            if zero:
                                for frame in tags.getall("USLT"):
                                    if has_lrc_timestamps(frame.text):
                                        frame.text = to_lrc(entry.uslt_lines)
                            else:
                                # Keep existing language/description metadata.
                                frames = tags.getall("USLT")
                                if not frames:
                                    tags.add(USLT(encoding=3, lang=tags.getall("SYLT")[0].lang,
                                                  desc="LRC from SYLT", text=to_lrc(entry.uslt_lines)))
                                else:
                                    for frame in frames:
                                        frame.text = to_lrc(entry.uslt_lines)
                            tags.save(path, v2_version=tags.version[1] if tags.version[1] in (3,4) else 4)
                            verified = inspect_file(path)
                            if zero:
                                saved = ID3(path)
                                values = [sylt_lines(f) for f in saved.getall("SYLT")]
                                values += [canonical_lrc(f.text) for f in saved.getall("USLT") if has_lrc_timestamps(f.text)]
                                if not values or any(v != entry.uslt_lines for v in values):
                                    raise RuntimeError("Проверка удаления нулевых меток не пройдена")
                            elif verified.status != "Совпадает" or verified.sylt_lines != entry.uslt_lines:
                                raise RuntimeError("Проверка обновлённого SYLT не пройдена")
                        except Exception:
                            shutil.copy2(backup, path)
                            raise
                        report["completed_counts"][counter] += 1
                elif entry.status in {"Конфликт", "Без USLT"}:
                    report["warnings"].append({"file":rel,"reason":entry.detail})
            except Exception as exc:
                report["issues"].append({"file":rel,"reason":str(exc)})
    report["planned_counts"]["Проверено MP3"] = report["checked"]
    args.report_file.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print("Проверено MP3:", report["checked"], "Ошибок:",len(report["issues"]), "Для разбора:",len(report["warnings"]))
    return int(bool(report["issues"]))

if __name__ == "__main__":
    raise SystemExit(main())
