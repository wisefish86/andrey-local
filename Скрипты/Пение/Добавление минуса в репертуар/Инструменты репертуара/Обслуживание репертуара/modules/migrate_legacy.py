"""Migrate local tool state without deleting or overwriting conflicting files."""
from pathlib import Path
import hashlib
import shutil
import os

HOME = Path(__file__).resolve().parents[1]
TOOLS = HOME.parent
ARCHIVE = TOOLS / "# Архив"
DATA = HOME / "data"

def checksum(p):
    with p.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").digest()

def merge_tree(src, dest):
    if not src.is_dir():
        return
    for p in src.rglob("*"):
        if p.is_symlink() or getattr(p,"is_junction",lambda:False)():
            raise RuntimeError(f"Ссылка в старых данных: {p}")
        if not p.is_file():
            continue
        target = dest / p.relative_to(src)
        if target.exists():
            if not target.is_file() or checksum(p) != checksum(target):
                raise RuntimeError(f"Разные версии локального файла: {p} и {target}")
            continue
        target.parent.mkdir(parents=True,exist_ok=True)
        with p.open("rb") as inp, target.open("xb") as out:
            shutil.copyfileobj(inp,out)
        if checksum(p) != checksum(target):
            raise RuntimeError(f"Не совпала контрольная сумма: {target}")

def migrate():
    marker=DATA/"legacy_migration_v1.done"
    if marker.is_file():
        return
    for name, target in (("Распределение минусов",DATA/"phone"),
                         ("Синхронизация версий минусов",DATA/"versions"),
                         ("Подготовка текстов",DATA/"legacy_lyrics"),
                         ("Исправление лирики",DATA/"legacy_lyrics_editor")):
        for folder in (TOOLS/name, ARCHIVE/name):
            merge_tree(folder/"data",target)
    DATA.mkdir(parents=True,exist_ok=True)
    marker.write_text("Legacy data copied and verified; originals retained.\n",encoding="utf-8")
    print("Старые локальные данные скопированы; исходники сохранены.")

if __name__=="__main__":
    migrate()
