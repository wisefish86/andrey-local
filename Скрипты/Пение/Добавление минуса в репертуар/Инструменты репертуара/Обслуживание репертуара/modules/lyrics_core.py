from __future__ import annotations
import re
from dataclasses import dataclass, field
from pathlib import Path
from mutagen.id3 import ID3, ID3NoHeaderError, SYLT, USLT

DEFAULT_ROOT = r"D:\YandexDisk\Проекты\Пение\Минусы\1. Основной репертуар"
MARK = "֎"
LRC_RE = re.compile(r"^\s*\[(\d+):(\d{1,2})(?:[.:](\d{1,3}))?]\s*(.*)$")


@dataclass
class Entry:
    path: Path
    status: str
    detail: str = ""
    sylt_frames: list = field(default_factory=list)
    uslt_frames: list = field(default_factory=list)
    sylt_lines: list[tuple[int, str]] | None = None
    uslt_lines: list[tuple[int, str]] | None = None


def normalized(lines):
    return [(int(ms), text.replace("\r", "").strip()) for ms, text in lines]


def sylt_lines(frame: SYLT):
    return normalized([(stamp, text) for text, stamp in frame.text])


def parse_lrc(text: str):
    result, bad_nonempty = [], False
    for raw in text.replace("\r", "").split("\n"):
        if not raw.strip():
            continue
        m = LRC_RE.match(raw)
        if not m:
            bad_nonempty = True
            continue
        minute, second, fraction, lyric = m.groups()
        if int(second) > 59:
            bad_nonempty = True
            continue
        if fraction is None:
            millis = 0
        elif len(fraction) == 1:
            millis = int(fraction) * 100
        elif len(fraction) == 2:
            millis = int(fraction) * 10
        else:
            millis = int(fraction)
        result.append((int(minute) * 60000 + int(second) * 1000 + millis, lyric.strip()))
    return normalized(result) if result and not bad_nonempty else None



def canonical_lrc(text: str):
    """Recognize only byte-content-equivalent repeated LRC blocks in USLT.

    Some tag editors append a second identical LRC sequence after '; '.
    Do not mask malformed lyrics, changed words or changed timestamps.
    """
    parsed = parse_lrc(text)
    # A semicolon followed by a new LRC timestamp may be consumed by
    # parse_lrc as part of the preceding line's lyric. Split before trusting it.
    chunks = re.split(r";\s*(?=\[\d+:\d{1,2}(?:[.:]\d{1,3})?\])", text)
    if len(chunks) > 1:
        values = [parse_lrc(chunk.strip()) for chunk in chunks]
        if all(value is not None for value in values) and all(
            value == values[0] for value in values[1:]
        ):
            parsed = values[0]
    if parsed is None:
        return None
    # Already-valid USLT may also contain repeated full timed sequences.
    for size in range(1, len(parsed) // 2 + 1):
        if len(parsed) % size == 0:
            base = parsed[:size]
            if all(parsed[i:i + size] == base for i in range(size, len(parsed), size)):
                return base
    return parsed


def has_lrc_timestamps(text: str):
    """Есть ли хотя бы одна поддерживаемая временная метка в квадратных скобках."""
    for raw in text.replace("\r", "").split("\n"):
        m = LRC_RE.match(raw)
        if m and int(m.group(2)) <= 59:
            return True
    return False


def strip_initial_empty_zero(lines):
    if lines is None:
        return None
    i = 0
    while i < len(lines) and lines[i][0] == 0 and not lines[i][1].strip():
        i += 1
    return lines[i:]


def zero_only(old, new):
    return bool(old and new and old != new and strip_initial_empty_zero(old) == new
                and any(text.strip() for _, text in new))


def initial_zero_repair(path, tags):
    """Use the exact sibling LRC to confirm a safe prefix-only repair."""
    sylts = tags.getall("SYLT")
    uslts = [f for f in tags.getall("USLT") if f.text.strip()]
    if any(f.format != 2 or f.type != 1 for f in sylts):
        return None
    timed = [f for f in uslts if has_lrc_timestamps(f.text)]
    values = [sylt_lines(f) for f in sylts] + [canonical_lrc(f.text) for f in timed]
    if not any(v and strip_initial_empty_zero(v) != v for v in values):
        return None
    sidecar = path.with_suffix(".lrc")
    if not sidecar.is_file() or sidecar.is_symlink():
        return Entry(path, "Конфликт", "Пустые начальные нулевые метки: нет соседнего LRC для проверки")
    raw = sidecar.read_bytes()
    try:
        text = raw.decode("utf-16") if raw.startswith((b"\\xff\\xfe", b"\\xfe\\xff")) else raw.decode("utf-8-sig")
    except UnicodeError:
        text = raw.decode("cp1251")
    target = strip_initial_empty_zero(parse_lrc(text))
    if (not target or not any(t.strip() for _, t in target)
            or any(v is None or strip_initial_empty_zero(v) != target for v in values)
            or has_duplicate_empty_zero(target)):
        return Entry(path, "Конфликт", "Пустые начальные нулевые метки: остальной текст или тайминг не совпадает с соседним LRC")
    return Entry(path, "Удаление нулевых меток", "Удалить пустые начальные нулевые метки по соседнему LRC",
                 sylts, timed, target, target)


def has_duplicate_empty_zero(lines):
    """Две и более пустые метки [00:00.000] считаются ошибочной заглушкой."""
    return bool(lines) and sum(1 for ms, text in lines if ms == 0 and not text.strip()) >= 2


def to_lrc(lines):
    out = []
    for ms, text in lines:
        minute, rest = divmod(int(ms), 60000)
        second, milli = divmod(rest, 1000)
        out.append(f"[{minute:02d}:{second:02d}.{milli:03d}]{text}")
    return "\n".join(out)


def unique_nonempty(values):
    unique = []
    for value in values:
        if value and value not in unique:
            unique.append(value)
    return unique


def caret_only(s, u):
    """Only explicit vocal caret annotations may be auto-synchronized."""
    return bool(s and u and s != u and len(s) == len(u) and all(
        sm == um and st.replace("^", "") == ut.replace("^", "")
        for (sm, st), (um, ut) in zip(s, u)
    ))


def inspect_file(path: Path):
    try:
        tags = ID3(path)
    except ID3NoHeaderError:
        return Entry(path, "Нет SYLT", "В файле нет ID3")
    repair = initial_zero_repair(path, tags)
    if repair is not None:
        return repair
    sylts = tags.getall("SYLT")
    uslts = [x for x in tags.getall("USLT") if x.text.strip()]
    if not sylts:
        timed_uslts = [x for x in uslts if has_lrc_timestamps(x.text)]
        if not timed_uslts:
            detail = "Обычная лирика без таймкодов — это нормально" if uslts else "Лирики нет"
            return Entry(path, "Нет SYLT", detail, sylts, uslts)
        parsed = unique_nonempty([canonical_lrc(x.text) for x in timed_uslts])
        invalid = any(canonical_lrc(x.text) is None for x in timed_uslts)
        if any(has_duplicate_empty_zero(canonical_lrc(x.text)) for x in timed_uslts):
            shown = parsed[0] if len(parsed) == 1 else None
            return Entry(path, "Конфликт", "USLT содержит повторяющуюся пустую метку [00:00.000]", sylts, uslts, None, shown)
        if invalid or len(parsed) != 1:
            return Entry(path, "Конфликт", "В USLT есть таймкоды, но LRC неоднозначен или содержит ошибки; SYLT отсутствует", sylts, uslts)
        return Entry(path, "Совпадает", "Валидная синхронная лирика в USLT", sylts, uslts, None, parsed[0])

    s_values = unique_nonempty([sylt_lines(x) for x in sylts if x.text])
    u_values = unique_nonempty([canonical_lrc(x.text) for x in uslts])
    invalid_uslt = any(canonical_lrc(x.text) is None for x in uslts)
    bad_sylt_zero = any(has_duplicate_empty_zero(sylt_lines(x)) for x in sylts if x.text)
    bad_uslt_zero = any(has_duplicate_empty_zero(canonical_lrc(x.text)) for x in uslts)
    if bad_sylt_zero or bad_uslt_zero:
        sides = " и ".join(name for name, bad in (("SYLT", bad_sylt_zero), ("USLT", bad_uslt_zero)) if bad)
        return Entry(
            path, "Конфликт", f"{sides} содержит повторяющуюся пустую метку [00:00.000]",
            sylts, uslts,
            s_values[0] if len(s_values) == 1 else None,
            u_values[0] if len(u_values) == 1 else None,
        )
    if len(s_values) != 1:
        return Entry(path, "Конфликт", "Несколько разных или пустых SYLT", sylts, uslts)
    s = s_values[0]
    if not uslts:
        return Entry(path, "Без USLT", "Можно исправить автоматически", sylts, uslts, s, None)
    if invalid_uslt:
        return Entry(path, "Конфликт", "USLT не является валидным LRC", sylts, uslts, s, None)
    if len(u_values) != 1:
        return Entry(path, "Конфликт", "Несколько разных USLT", sylts, uslts, s, None)
    u = u_values[0]
    if s == u:
        return Entry(path, "Совпадает", sylt_frames=sylts, uslt_frames=uslts, sylt_lines=s, uslt_lines=u)
    if caret_only(s, u) and all(f.format == 2 and f.type == 1 for f in sylts):
        return Entry(path, "Обновление пометок", "USLT: изменены только вокальные пометки ^; обновить SYLT",
                     sylts, uslts, s, u)
    text_diff = [x[1] for x in s] != [x[1] for x in u]
    time_diff = [x[0] for x in s] != [x[0] for x in u]
    kinds = " и ".join(x for x, yes in (("текст", text_diff), ("тайминг", time_diff)) if yes)
    examples = []
    for index in range(max(len(s), len(u))):
        left = s[index] if index < len(s) else None
        right = u[index] if index < len(u) else None
        if left == right:
            continue
        def display(line):
            if line is None:
                return "нет строки"
            minute, rest = divmod(line[0], 60000)
            second, millis = divmod(rest, 1000)
            return f"[{minute:02d}:{second:02d}.{millis:03d}]{line[1][:75]}"
        examples.append(f"строка {index + 1}: SYLT «{display(left)}» / USLT «{display(right)}»")
        if len(examples) >= 3:
            break
    detail = f"Различается: {kinds}; " + " | ".join(examples)
    return Entry(path, "Конфликт", detail, sylts, uslts, s, u)


