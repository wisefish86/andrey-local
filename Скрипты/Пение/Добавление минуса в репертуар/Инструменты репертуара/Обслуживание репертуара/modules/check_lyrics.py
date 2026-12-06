"""Read-only embedded lyrics check. The manual editor uses the same inspector."""
import argparse
import json
import os
from pathlib import Path
from lyrics_core import inspect_file
from repertoire_walk import excluded_names, walk_repertoire, marked_mp3s

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--report-file", type=Path, required=True)
    args = parser.parse_args()
    root = args.source.resolve()
    cfg = json.loads(args.config.read_text(encoding="utf-8-sig"))
    excluded = excluded_names(cfg)
    report = {"issues": [], "warnings": [], "checked": 0}
    for folder, names in walk_repertoire(root, excluded):
        for path in marked_mp3s(folder, names, cfg["filename_marker"]):
            report["checked"] += 1
            rel = path.relative_to(root).as_posix()
            try:
                entry = inspect_file(path)
                if entry.status in {"Конфликт", "Без USLT"}:
                    report["warnings"].append({"file":rel,"reason":entry.detail})
            except Exception as exc:
                report["issues"].append({"file":rel,"reason":str(exc)})
    args.report_file.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print("Проверено MP3:", report["checked"], "Ошибок:",len(report["issues"]), "Для разбора:",len(report["warnings"]))
    return int(bool(report["issues"]))

if __name__ == "__main__":
    raise SystemExit(main())
