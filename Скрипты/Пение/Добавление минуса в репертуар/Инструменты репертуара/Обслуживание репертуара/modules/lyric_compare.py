"""Compare lyrics semantically without ignoring real timing or wording changes."""
import re
import unicodedata
from difflib import SequenceMatcher

STAMP = re.compile(r"\[(\d+):(\d{1,2})(?:[.:](\d{1,3}))?\]")
META = re.compile(r"^\[(ar|al|ti|au|by|offset|re|ve|length):([^\]]*)\]$", re.I)

def parse(value):
    rows, offsets = [], []
    for line in value.lstrip("\ufeff").splitlines():
        line = unicodedata.normalize("NFC", line).strip()
        meta = META.fullmatch(line)
        if meta:
            if meta[1].lower() == "offset":
                try:
                    offsets.append(int(meta[2].strip()))
                except ValueError:
                    rows.append((line, ()))
            continue
        stamps = []
        rest = line
        while (match := STAMP.match(rest)):
            minute, second, frac = match.groups()
            stamps.append((int(minute)*60+int(second))*1000+int((frac or "").ljust(3,"0")))
            rest = rest[match.end():].lstrip()
        text = " ".join(rest.split())
        if text or stamps:
            rows.append((text, tuple(stamps)))
    offset = offsets[-1] if offsets else 0
    return [(text, tuple(t+offset for t in stamps)) for text, stamps in rows]

def formatted(row):
    text, stamps = row
    def stamp(t):
        sign = "-" if t < 0 else ""
        m, rest = divmod(abs(t), 60000)
        s, ms = divmod(rest, 1000)
        return f"[{sign}{m:02d}:{s:02d}.{ms:03d}]"
    return "".join(map(stamp, stamps)) + text

def compare(old, new):
    a, b = parse(old), parse(new)
    if a == b:
        return None
    # Match sung lines independently of timestamps; empty timed cues remain
    # significant for timing, but not for wording.
    at = [r[0] for r in a if r[0]]
    bt = [r[0] for r in b if r[0]]
    kind = "timing" if at == bt else "text"
    rows = []
    for tag,i,j,k,l in SequenceMatcher(None,a,b,autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        for n in range(max(j-i,l-k)):
            rows.append({"old_line":i+n+1 if i+n<j else None,
                         "new_line":k+n+1 if k+n<l else None,
                         "old":formatted(a[i+n]) if i+n<j else "",
                         "new":formatted(b[k+n]) if k+n<l else ""})
    return {"kind":kind,"rows":rows}
