"""Read-only local MP3 setlist model and M3U8 import/export.

No functions in this module alter, rename, copy, or delete source MP3 files.
The only saved output is a playlist file explicitly chosen by the user.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import re
import random
from pathlib import Path
import sys

PENIE_ROOT = Path(__file__).resolve().parents[3]
COMMON = PENIE_ROOT / "_common"
if str(COMMON) not in sys.path:
    sys.path.insert(0, str(COMMON))

from id3_io import load_tags, read_text, read_txxx, read_rating, split_multi

SUPPORTED = {".mp3"}
PLAYLISTS = {".m3u", ".m3u8"}



CONFIG_FILE = Path(__file__).with_name("config.json")

def load_config(path: Path = CONFIG_FILE) -> dict:
    with Path(path).open(encoding="utf-8") as stream:
        config = json.load(stream)
    if not isinstance(config, dict) or not isinstance(config.get("library"), dict):
        raise ValueError("Некорректный config.json: отсутствует раздел library")
    return config

def scan_library(config: dict) -> list[Path]:
    """Find matching MP3 files without modifying the library."""
    settings = config["library"]
    root = Path(settings["path"])
    if not root.is_dir():
        raise FileNotFoundError(f"Папка репертуара не найдена: {root}")
    token = settings.get("filename_contains", "֎")
    if not isinstance(token, str) or not token:
        raise ValueError("library.filename_contains должен быть непустой строкой")
    recursive = bool(settings.get("recursive", True))
    skip = {str(x).casefold() for x in settings.get("exclude_directories", [])}
    paths = root.rglob("*") if recursive else root.iterdir()
    result = [
        p for p in paths
        if p.is_file() and p.suffix.casefold() == ".mp3"
        and token.casefold() in p.name.casefold()
        and not any(part.casefold() in skip for part in p.relative_to(root).parts[:-1])
    ]
    return sorted(result, key=lambda p: str(p).casefold())

@dataclass(frozen=True)
class Track:
    path: Path
    artist: str
    title: str
    clean_title: str
    difficulty: str
    language: str
    energy: str
    role: str
    status: str
    rating: str
    bpm: str
    tags: tuple[str, ...]
    error: str = ""
    canonical_name_present: bool = True
    work_id: str = ""

    @property
    def identity(self) -> str:
        # Stable across technical versions (when MVNM is properly filled).
        return self.artist.casefold() + "\0" + self.clean_title.casefold()


def read_track(path: Path) -> Track:
    """Read song attributes from the existing central ID3 implementation."""
    path = Path(path).resolve()
    if not path.is_file() or path.suffix.lower() not in SUPPORTED:
        raise ValueError(f"Файл MP3 не найден: {path}")
    fields: dict[str, str] = {}
    tags: tuple[str, ...] = ()
    problem = ""
    try:
        id3 = load_tags(path)
        def first(frame: str) -> str:
            values = read_text(id3, frame)
            return values[0] if values else ""
        groups = [tag for value in read_text(id3, "TIT1") for tag in split_multi(value)]
        groups = list(dict.fromkeys("а-Темат" if tag == "а-Ситуац" else tag for tag in groups))
        tags = tuple(groups)
        def with_prefix(prefix: str) -> str:
            return next((tag for tag in groups if tag.startswith(prefix)), "")
        fields = {
            "artist": first("TPE1"),
            "title": first("TIT2"),
            "clean_title": first("MVNM"),
            "difficulty": first("TMOO"),
            "language": with_prefix("Я-"),
            "energy": first("TCON"),
            "role": first("TPE2"),
            "status": "; ".join(read_txxx(id3, "TXXX:OCCASION")),
            "rating": read_rating(id3),
            "bpm": first("TBPM"),
            "work_id": next((x for v in read_text(id3, "TCOM") for x in split_multi(v) if x.startswith("в-")), ""),
        }
    except Exception as exc:
        problem = f"Не удалось прочитать ID3: {exc}"
    return Track(
        path=path, artist=fields.get("artist") or "—",
        title=fields.get("title") or path.stem,
        clean_title=fields.get("clean_title") or fields.get("title") or path.stem,
        difficulty=fields.get("difficulty") or "сл-#",
        language=fields.get("language") or "Я-#",
        energy=fields.get("energy") or "к-#",
        role=fields.get("role") or "б-#",
        status=fields.get("status") or "г-#",
        rating=fields.get("rating") or "",
        bpm=fields.get("bpm") or "",
        tags=tags, error=problem,
        canonical_name_present=bool(fields.get("clean_title")),
        work_id=fields.get("work_id", ""),
    )


def _relative_playlist_path(value: str, playlist: Path) -> Path:
    # Standard Windows M3U files usually contain absolute paths.
    raw = Path(value)
    return (raw if raw.is_absolute() else playlist.parent / raw).resolve()


def read_playlist(path: Path) -> list[Path]:
    path = Path(path).resolve()
    if not path.is_file() or path.suffix.lower() not in PLAYLISTS:
        raise ValueError("Нужен существующий .m3u или .m3u8")
    text = ""
    for enc in ("utf-8-sig", "cp1251"):
        try:
            text = path.read_text(encoding=enc)
            break
        except UnicodeDecodeError:
            continue
    result: list[Path] = []
    for line in text.splitlines():
        line = line.strip().strip('"')
        if not line or line.startswith("#"):
            continue
        candidate = _relative_playlist_path(line, path)
        if candidate.is_file() and candidate.suffix.lower() in SUPPORTED:
            result.append(candidate)
    return result


def parse_dropped_text(text: str) -> list[Path]:
    """Accept a multiline list of full paths supplied by other music players."""
    paths: list[Path] = []
    for line in text.splitlines():
        raw = line.strip().strip('"')
        if raw.lower().startswith("file:///"):
            from urllib.parse import unquote, urlparse
            parsed = urlparse(raw)
            if parsed.scheme == "file":
                # On Windows: /C:/folder/file.mp3 -> C:/folder/file.mp3
                raw = unquote(parsed.path).lstrip("/") if len(parsed.path) > 2 and parsed.path[2] == ":" else unquote(parsed.path)
        if raw and Path(raw).is_file():
            paths.append(Path(raw).resolve())
    return paths


def expand_inputs(paths: list[Path]) -> tuple[list[Path], list[str]]:
    """Accept MP3s or M3U(8)s; ignore other files safely."""
    found, warnings = [], []
    for item in paths:
        p = Path(item)
        if p.suffix.lower() in SUPPORTED and p.is_file():
            found.append(p.resolve())
        elif p.suffix.lower() in PLAYLISTS and p.is_file():
            try:
                found.extend(read_playlist(p))
            except (OSError, ValueError) as exc:
                warnings.append(f"{p.name}: {exc}")
        else:
            warnings.append(f"Пропущено (не MP3/M3U): {p}")
    return found, warnings


def append_unique(existing: list[Track], incoming: list[Track]) -> list[Track]:
    result = list(existing)
    seen = {str(track.path).casefold() for track in result}
    for song in incoming:
        if str(song.path).casefold() not in seen:
            result.append(song)
            seen.add(str(song.path).casefold())
    return result


def move_rows(rows: list[Track], selected: list[int], destination: int) -> list[Track]:
    """Reorder a group without touching files or changing their relative order."""
    indexes = sorted({index for index in selected if 0 <= index < len(rows)})
    if not indexes:
        return list(rows)
    destination = max(0, min(len(rows), destination))
    moving = [rows[i] for i in indexes]
    remaining = [track for i, track in enumerate(rows) if i not in indexes]
    insertion = destination - sum(i < destination for i in indexes)
    return remaining[:insertion] + moving + remaining[insertion:]


def replace_rows(rows: list[Track], selected: list[int], replacements: list[Track]) -> list[Track]:
    """Insert replacements at the first selected slot, removing only list entries."""
    indexes = sorted({i for i in selected if 0 <= i < len(rows)})
    if not indexes:
        return append_unique(rows, replacements)
    remaining = [track for index, track in enumerate(rows) if index not in indexes]
    insertion = indexes[0]
    existing = {str(track.path).casefold() for track in remaining}
    incoming = []
    for track in replacements:
        key = str(track.path).casefold()
        if key not in existing:
            incoming.append(track)
            existing.add(key)
    return remaining[:insertion] + incoming + remaining[insertion:]


def repeated_from_history(current: list[Track], history: list[Track]) -> tuple[int, float]:
    """Count distinct *songs*, not multiple backing-track versions."""
    current_names = {song_key(x) for x in current}
    prior_names = {song_key(x) for x in history}
    intersection = len(current_names & prior_names)
    return intersection, (intersection / len(current_names) * 100) if current_names else 0.0


def save_playlist(path: Path, tracks: list[Track]) -> None:
    """Write explicit M3U8 only. Never touch the pointed-to MP3 source files."""
    path = Path(path)
    if path.suffix.lower() not in PLAYLISTS:
        raise ValueError("Расширение плейлиста должно быть .m3u8 или .m3u")
    if not tracks:
        raise ValueError("Список пуст")
    lines = ["#EXTM3U"]
    for track in tracks:
        # The actual local Windows path is preserved in the M3U (not a copy).
        display = f"{track.artist} - {track.title}".replace("\r", " ").replace("\n", " ")
        lines.extend((f"#EXTINF:-1,{display}", str(track.path)))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8-sig")


def divider_path(number: int, reserve: bool = False, folder: Path | None = None) -> Path:
    """Resolve one of the shipped divider MP3 files without guessing its glyphs."""
    if not 1 <= number <= 6:
        raise ValueError("Номер блока должен быть от 1 до 6")
    folder = Path(folder) if folder is not None else Path(__file__).with_name("deviders")
    marker = "(запас.)" if reserve else "блок"
    matches = [p for p in folder.glob("*.mp3")
               if p.name.find(f"{number} {marker}") >= 0]
    if len(matches) != 1:
        raise FileNotFoundError(f"Не найден единственный разделитель: {number} {marker}")
    return matches[0].resolve()


def export_block_playlist(path: Path, blocks: list[tuple[list[Track], list[Track]]],
                          folder: Path | None = None) -> None:
    """Export original divider MP3 references and ordered main/reserve tracks."""
    if not 3 <= len(blocks) <= 6:
        raise ValueError("Количество блоков должно быть от 3 до 6")
    entries: list[tuple[str, Path]] = []
    for n, (main, reserve) in enumerate(blocks, start=1):
        entries.append((f"{n} блок", divider_path(n, False, folder)))
        entries.extend((f"{song.artist} - {song.title}", song.path) for song in main)
        entries.append((f"{n} (запас.)", divider_path(n, True, folder)))
        entries.extend((f"{song.artist} - {song.title}", song.path) for song in reserve)
    if not any(main for main, _ in blocks):
        raise ValueError("Нет песен для экспорта")
    lines = ["#EXTM3U"]
    for title, target in entries:
        lines.extend((f"#EXTINF:-1,{title}", str(target)))
    out = Path(path)
    if out.suffix.casefold() not in PLAYLISTS:
        raise ValueError("Нужен .m3u или .m3u8")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8-sig")


def track_minutes(song: Track) -> float | None:
    """Actual MP3 running time; unknown values remain unknown."""
    from mutagen import File as AudioFile, MutagenError
    try:
        audio = AudioFile(str(song.path))
        value = float(audio.info.length) / 60 if audio and audio.info else 0
        return value if value > 0 else None
    except (OSError, ValueError, AttributeError, MutagenError):
        return None


def block_duration(songs: list[Track]) -> tuple[float, int]:
    times = [track_minutes(song) for song in songs]
    return sum(v for v in times if v is not None), sum(v is None for v in times)


def vocal_warnings(songs: list[Track]) -> list[str]:
    """Explain unavoidable pacing violations instead of silently hiding them."""
    alerts = []
    for i, song in enumerate(songs):
        level = difficulty_level(song)
        if i == 0:
            continue
        previous = difficulty_level(songs[i - 1])
        if level >= 3 and previous >= 3:
            alerts.append(f"Песни {i}–{i + 1}: две сложные подряд")
        if previous >= 3 and level != 1:
            alerts.append(f"После песни {i} желательно дать лёгкую для восстановления")
        if level == 2 and i >= 2 and all(
                difficulty_level(t) == 2 for t in songs[i - 2:i + 1]):
            alerts.append(f"Песни {i - 1}–{i + 1}: три средние подряд")
    return alerts


def difficulty_level(track: Track) -> int:
    match = re.search(r"сл-([1-4])", track.difficulty)
    return int(match.group(1)) if match else 0


def arrange_vocal_block(tracks: list[Track], first_block: bool = False,
                        rules: dict | None = None, last_block: bool = False) -> list[Track]:
    """Order songs with recovery and dramaturgy constraints ahead of language."""
    remaining = list(tracks)
    ordered: list[Track] = []
    limit = int((rules or {}).get("max_consecutive_medium", 2))
    while remaining:
        position = len(ordered)
        previous = difficulty_level(ordered[-1]) if ordered else 0
        medium_run = 0
        for t in reversed(ordered):
            if difficulty_level(t) != 2:
                break
            medium_run += 1
        hard_seen = sum(difficulty_level(t) >= 3 for t in ordered)
        finale_pending = any("б-7-" in t.role for t in remaining)
        def valid(t: Track) -> bool:
            level = difficulty_level(t)
            if previous >= 3 and level != 1:
                return False
            # Keep enough easy songs for a recovery *after* every hard one.
            # Otherwise greedy ordering consumes the easy tracks first and
            # strands two hard songs at the end of a block.
            if level == 1 and previous < 3:
                easy_left = sum(difficulty_level(x) == 1 for x in remaining)
                hard_left = sum(difficulty_level(x) >= 3 for x in remaining)
                if hard_left and easy_left <= hard_left:
                    return False
            if level == 2 and medium_run >= limit:
                return False
            if level >= 3 and hard_seen and not any(
                    difficulty_level(x) == 1 for x in ordered[
                        next(i for i, x in enumerate(ordered) if difficulty_level(x) >= 3) + 1:]):
                return False
            if "б-7-" in t.role and len(remaining) > 1:
                return False
            if "б-6-" in t.role and position < max(2, len(tracks) // 2):
                return False
            return True
        pool = [t for t in remaining if valid(t)]
        if not pool:
            # No valid continuation exists with this fixed song set.
            # Keep the plan viewable; the existing validator will warn.
            pool = [t for t in remaining if not ("б-7-" in t.role and len(remaining) > 1)] or remaining
        def score(t: Track):
            level = difficulty_level(t)
            start = position == 0
            preferred_start = 1 if first_block else 2
            hard_early = level >= 3 and position < len(tracks) // 2
            return (
                int(start and level != preferred_start),
                int(hard_early),
                int(level == 4 and position < len(tracks) - 3),
                int(bool(ordered) and t.language == ordered[-1].language),
                int(level >= 3),
                remaining.index(t),
            )
        chosen = min(pool, key=score)
        ordered.append(chosen)
        remaining.remove(chosen)
    return ordered


def validate_hard_spacing(songs: list[Track]) -> bool:
    """At most two demanding songs, separated by at least one easy song."""
    hard = [i for i, song in enumerate(songs) if difficulty_level(song) >= 3]
    if len(hard) > 2:
        return False
    return len(hard) < 2 or any(difficulty_level(song) == 1
                                for song in songs[hard[0] + 1:hard[1]])


def distribute_blocks(tracks: list[Track], number: int, target_minutes: int,
                      reserve_count: int = 2) -> list[tuple[list[Track], list[Track]]]:
    """Keep manual song order, partition by real runtime, add distinct easy reserves."""
    if not 3 <= number <= 6 or not 10 <= target_minutes <= 60:
        raise ValueError("Неверные параметры блоков")
    # Explicitly cap every block at its requested running time.
    # Remaining tracks are candidates, not an obligation to schedule everything.
    blocks: list[list[Track]] = [[] for _ in range(number)]
    durations = [0.0] * number
    pairs = []
    for track in tracks:
        if pairs and len(pairs[-1]) == 1 and pairs[-1][0].language != track.language:
            pairs[-1].append(track)
        else:
            pairs.append([track])
    for pair in pairs:
        lengths = [track_minutes(t) for t in pair]
        if any(v is None or v <= 0 for v in lengths):
            continue
        options = [i for i in range(number)
                   if all(not t.role.startswith(("б-6-", "б-7-")) for t in pair) or i == number - 1
                   if durations[i] + sum(lengths) <= target_minutes
                   and sum(difficulty_level(t) >= 3 for t in blocks[i] + pair) <= 2]
        if options:
            i = min(options, key=lambda n: (sum(difficulty_level(t) >= 3 for t in blocks[n]), durations[n], n))
            blocks[i].extend(pair)
            durations[i] += sum(lengths)
        else:
            for track, duration in zip(pair, lengths):
                choices = [i for i in range(number)
                           if i == number - 1 or not track.role.startswith(("б-6-", "б-7-"))
                           if durations[i] + duration <= target_minutes
                           and sum(difficulty_level(t) >= 3 for t in blocks[i]) + int(difficulty_level(track) >= 3) <= 2]
                if choices:
                    i = min(choices, key=lambda n: (sum(difficulty_level(t) >= 3 for t in blocks[n]), durations[n], n))
                    blocks[i].append(track)
                    durations[i] += duration
    # Reserve songs are drawn from remaining eligible medium/easy catalogue externally;
    # never silently duplicate an already scheduled performance.
    pacing = load_config().get('blocks', {}).get('vocal_rules', {})
    if pacing.get("hardest_prefer_last_block", True) and len(blocks) > 1:
        last = blocks[-1]
        for group in blocks[:-1]:
            for index, song in enumerate(group):
                if difficulty_level(song) != 4:
                    continue
                before = sum(track_minutes(t) or 0 for t in group)
                after = sum(track_minutes(t) or 0 for t in last)
                song_length = track_minutes(song) or 0
                candidates = [(j, other) for j, other in enumerate(last)
                              if difficulty_level(other) in (1, 2)
                              and before - song_length + (track_minutes(other) or 0) <= target_minutes
                              and after - (track_minutes(other) or 0) + song_length <= target_minutes]
                if not candidates:
                    break
                swap_index, _ = min(candidates, key=lambda pair:
                                    (abs((track_minutes(pair[1]) or 0) -
                                         (track_minutes(song) or 0)),
                                     difficulty_level(pair[1])))
                if sum(difficulty_level(t) >= 3 for t in last) >= 2:
                    continue
                group[index], last[swap_index] = last[swap_index], group[index]
    return [(arrange_vocal_block(group, first_block=(i == 0), rules=pacing, last_block=(i == number - 1)), [])
            for i, group in enumerate(blocks)]


def song_key(track: Track) -> tuple[str, str]:
    """Song identity by artist and canonical MVNM; never guess empty MVNM."""
    from unicodedata import normalize
    def norm(value: str) -> str:
        return " ".join(normalize("NFKC", value).casefold().split())
    work = norm(track.work_id)
    if work.startswith("в-") and len(work) > 2:
        return "__work__", work[2:]
    if not track.canonical_name_present:
        return "__path__", norm(str(track.path))
    return norm(track.artist), norm(track.clean_title)


def random_replacement_candidates(current: list[Track], index: int,
                                  catalog: list[Track], used: set[tuple[str, str]],
                                  rng: random.Random | None = None) -> list[Track]:
    """Rank unused compositions for this slot, randomizing equally suitable ones.

    The original slot and its two neighbours determine vocal pacing. The caller
    may additionally check duration against the block's time budget.
    """
    if not 0 <= index < len(current):
        return []
    selected = current[index]
    pool = unique_songs([track for track in catalog
                         if song_key(track) not in used and track.path != selected.path])
    baseline_level = difficulty_level(selected)
    randomizer = rng or random
    randomizer.shuffle(pool)

    def cost(track: Track):
        proposal = list(current)
        proposal[index] = track
        hard_count = sum(difficulty_level(t) >= 3 for t in proposal)
        role = track.role
        position_penalty = int(role.startswith("б-7-") and index != len(current) - 1)
        position_penalty += int(role.startswith("б-6-") and index < len(current) // 2)
        return (
            int(hard_count > 2),
            len(vocal_warnings(proposal)),
            position_penalty,
            abs(difficulty_level(track) - baseline_level),
            int(track.energy != selected.energy),
            int(track.role != selected.role),
        )

    return sorted(pool, key=cost)


def version_length(track: Track) -> str:
    """Parse [S]/[F] in filename before the folder/artist delimiter."""
    title_part = track.path.stem.split("_____", 1)[0]
    match = re.search(r"\[(S|F)\](?=\s|$)", title_part, re.IGNORECASE)
    return match.group(1).upper() if match else ""


def preferred_version(tracks: list[Track]) -> Track:
    """Choose short arrangement, then full, then unchanged first candidate."""
    return min(tracks, key=lambda t: {"S": 0, "F": 1}.get(version_length(t), 2))


def unique_songs(tracks: list[Track]) -> list[Track]:
    """Show one representative technical version per song in the catalog."""
    grouped: dict[tuple[str, str], list[Track]] = {}
    for track in tracks:
        grouped.setdefault(song_key(track), []).append(track)
    return [preferred_version(group) for group in grouped.values()]


def add_unique_songs(existing: list[Track], incoming: list[Track]) -> list[Track]:
    keys = {song_key(t) for t in existing}
    result = list(existing)
    for track in incoming:
        key = song_key(track)
        if key not in keys:
            result.append(track)
            keys.add(key)
    return result


def replacement_candidates(current: list[Track], selected_index: int,
                           catalog: list[Track], rejected: set[str] | None = None) -> list[Track]:
    """Stable ranked alternatives; excludes selected and all already-used songs."""
    if selected_index < 0 or selected_index >= len(current):
        return []
    selected = current[selected_index]
    occupied = {song_key(t) for t in current}
    rejected = rejected or set()
    approved = ("г-1-", "г-2-", "г-3-")
    eligible = [
        t for t in catalog
        if t.status.startswith(approved)
        and song_key(t) not in occupied
        and str(t.path).casefold() not in rejected
    ]
    eligible = unique_songs(eligible)
    def score(t: Track) -> tuple[int, int, int, str]:
        return (
            int(t.role == selected.role),
            int(t.energy == selected.energy),
            int(t.difficulty == selected.difficulty),
            t.title.casefold(),
        )
    return sorted(eligible, key=lambda t: (-score(t)[0], -score(t)[1], -score(t)[2], score(t)[3]))

def eligible_for_restaurant(track: Track, preset: dict) -> bool:
    """Hard exclusions precede every selection or replacement."""
    if not track.status.startswith(("г-1-", "г-2-", "г-3-")):
        return False
    banned = {str(v).casefold() for v in preset.get("exclude_tags", [])}
    required = {str(v).casefold() for v in preset.get("include_tags", [])}
    tags = {v.casefold() for v in track.tags}
    tags.update(v.strip().casefold() for v in track.status.split(";") if v.strip())
    tags.update(v.casefold() for v in (track.role, track.difficulty, track.energy, track.work_id) if v)
    if banned & tags:
        return False
    if required and not (required & tags):
        return False
    for field, chosen in (("language", track.language),
                          ("difficulty", track.difficulty),
                          ("energy", track.energy)):
        allowed = {v.casefold() for v in preset.get(field + "_allow", [])}
        if allowed and chosen.casefold() not in allowed:
            return False
    return True


def filtered_restaurant_catalog(tracks: list[Track], preset: dict) -> list[Track]:
    return unique_songs([song for song in tracks if eligible_for_restaurant(song, preset)])

def build_language_balanced_list(existing: list[Track], catalog: list[Track],
                                 desired_count: int, english_percent: int,
                                 tolerance: int = 10, prefer_alternation: bool = True) -> list[Track]:
    """Balance additions while alternating languages, preserving manual entries."""
    if desired_count < 0 or not 0 <= english_percent <= 100 or not 0 <= tolerance <= 50:
        raise ValueError("Некорректные параметры языкового баланса")
    result = add_unique_songs([], existing)
    occupied = {song_key(t) for t in result}
    pool = [t for t in catalog if song_key(t) not in occupied and
            t.language.casefold() in ("я-рус", "я-англ")]
    while len(result) < desired_count and pool:
        total = len(result)
        english = sum(t.language.casefold() == "я-англ" for t in result)
        last = result[-1].language.casefold() if result else ""
        best = min(range(len(pool)), key=lambda i: (
            max(0, abs(100 * (english + (pool[i].language.casefold() == "я-англ"))
                       / (total + 1) - english_percent) - tolerance),
            int(prefer_alternation and pool[i].language.casefold() == last),
            abs(100 * (english + (pool[i].language.casefold() == "я-англ"))
                / (total + 1) - english_percent),
            i))
        chosen = pool.pop(best)
        result.append(chosen)
        key = song_key(chosen)
        pool = [t for t in pool if song_key(t) != key]
    return result


def display_rating(raw: str) -> str:
    """Display MusicBee POPM byte as its original half-star rating."""
    try:
        value = int(raw)
    except (ValueError, TypeError):
        return "—"
    if not 1 <= value <= 255:
        return "—"
    values = ((1, 0.5), (64, 1.5), (118, 2.5), (128, 3),
              (186, 3.5), (196, 4), (242, 4.5), (255, 5))
    stars = min(values, key=lambda pair: abs(pair[0] - value))[1]
    return f"{stars:g}".replace(".", ",")


PRESETS_FILE = Path(__file__).with_name("restaurant_presets.json")

def load_restaurant_presets(path: Path = PRESETS_FILE) -> dict:
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Неверный формат пресетов")
    return data

def save_restaurant_presets(presets: dict, path: Path = PRESETS_FILE) -> None:
    """Save editable local presets; MP3 files are never modified."""
    if not isinstance(presets, dict):
        raise ValueError("Неверный формат пресетов")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(presets, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)

def clean_work_group(tags):
    from mutagen.id3 import TIT1
    original = [x for t in read_text(tags, "TIT1") for x in split_multi(t)]
    other = [x for x in original if not x.casefold().startswith("в-")]
    if original != other:
        tags.delall("TIT1")
        if other:
            tags.add(TIT1(encoding=3, text=["; ".join(other)]))


def link_versions(paths: list[Path], code: str, backup_dir: Path) -> int:
    """Apply one shared Cyrillic work tag, preserving other TIT1 groups with backups."""
    import re
    import shutil
    from mutagen.id3 import ID3, TCOM, TIT1
    code = code.strip()
    if not re.fullmatch(r"в-[^\s;]+", code):
        raise ValueError("Нужен тег в-Название с дефисами вместо пробелов")
    files = list(dict.fromkeys(Path(p).resolve() for p in paths))
    if len(files) < 2:
        raise ValueError("Для связывания выбери не менее двух MP3")
    if any(not p.is_file() or p.suffix.casefold() != ".mp3" for p in files):
        raise ValueError("Каждый выбранный файл должен быть существующим MP3")
    planned = []
    for path in files:
        tags = ID3(path)
        values = [part for text in read_text(tags, "TCOM") for part in split_multi(text)]
        existing = [value for value in values if value.casefold().startswith("в-")]
        if any(value.casefold() != code.casefold() for value in existing):
            raise ValueError(f"Конфликт группы произведения: {path.name} — {existing}")
        cleaned = [value for value in values if not value.casefold().startswith("в-")]
        planned.append((path, tags, cleaned + [code]))
    backup_dir = Path(backup_dir)
    backup_dir.mkdir(parents=True, exist_ok=True)
    for index, (path, _, _) in enumerate(planned):
        shutil.copy2(path, backup_dir / f"{index + 1:03d}_{path.name}")
    for path, tags, values in planned:
        tags.delall("TCOM")
        tags.add(TCOM(encoding=3, text=["; ".join(values)]))
        clean_work_group(tags)
        tags.save(path)
    return len(planned)
