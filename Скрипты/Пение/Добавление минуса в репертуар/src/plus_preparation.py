"""Verified immediate import of a selected plus and lyric."""
from pathlib import Path
import hashlib
import shutil
import tempfile
import sys
import os
from mutagen.id3 import ID3, ID3NoHeaderError, USLT

APP = Path(__file__).resolve().parents[1]
MODULES = APP / "Инструменты репертуара" / "Обслуживание репертуара" / "modules"
sys.path.insert(0, str(MODULES))
from update_lyrics import decode, plain

def digest(p):
    return hashlib.sha256(p.read_bytes()).digest()

def prepare_plus(source, text, directory, backup_root):
    source, text, directory = map(Path, (source, text, directory))
    if source.name.startswith("@") or text.name.startswith("@") or "֎" in source.name:
        raise ValueError("Учебный материал или минусовка не может быть плюсом.")
    for p in (source, text, directory, *directory.parents):
        if p.is_symlink() or getattr(p, "is_junction", lambda: False)():
            raise ValueError("Ссылки не поддерживаются: " + str(p))
    lyric = plain(decode(text))
    if not lyric or "\x00" in lyric:
        raise ValueError("Текст пуст или повреждён.")
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / source.name
    txt = target.with_suffix(".txt")
    for p in (target, txt):
        if p.is_symlink():
            raise ValueError("Назначение является ссылкой.")
    if target.exists() and target.resolve() != source.resolve() and digest(target) != digest(source):
        raise FileExistsError("Плюсовка уже существует: " + str(target))
    if txt.exists() and txt.resolve() != text.resolve() and plain(decode(txt)) != lyric:
        raise FileExistsError("Другой текст уже существует: " + str(txt))
    source_hash, text_hash = digest(source), digest(text)
    backup_root.mkdir(parents=True, exist_ok=True)
    backup = Path(tempfile.mkdtemp(prefix="plus-", dir=backup_root))
    for label, p in (("audio.mp3", source), ("lyrics" + text.suffix, text)):
        shutil.copy2(p, backup / label)
        if digest(backup / label) != digest(p):
            raise RuntimeError("Резервная копия не совпала.")
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        staged = Path(tmp) / source.name
        shutil.copy2(source, staged)
        try:
            tags = ID3(staged)
        except ID3NoHeaderError:
            tags = ID3()
        frames = tags.getall("USLT")
        if not tags.getall("SYLT"):
            if frames:
                for frame in frames:
                    frame.text = lyric
            else:
                tags.add(USLT(encoding=3, lang="und", desc="", text=lyric))
            tags.save(staged, v2_version=3 if tags.version[1] == 3 else 4)
            verified = ID3(staged).getall("USLT")
            if not verified or any(f.text != lyric for f in verified):
                raise RuntimeError("Не удалось проверить встроенный текст.")
        else:
            # Existing synchronized lyrics remain authoritative; do not overwrite.
            raise ValueError("В плюсовке есть SYLT; требуется ручная проверка перед публикацией.")
        staged_txt = Path(tmp) / txt.name
        staged_txt.write_text(lyric + "\n", encoding="utf-8")
        if plain(decode(staged_txt)) != lyric:
            raise RuntimeError("Не удалось проверить TXT.")
        if digest(source) != source_hash or digest(text) != text_hash:
            raise RuntimeError("Исходники изменились во время подготовки.")
        os.replace(staged, target)
        os.replace(staged_txt, txt)
    if source.resolve() != target.resolve() and digest(source) == source_hash:
        source.unlink()
    if text.resolve() != txt.resolve() and digest(text) == text_hash:
        text.unlink()
    return target, txt
