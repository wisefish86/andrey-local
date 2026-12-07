"""Config-driven placement of song folders."""
from pathlib import Path
import re

def route_parent(root, routing, audience, situations):
    root = Path(root)
    if not routing.get("enabled", False):
        return root
    def component(value):
        if not isinstance(value, str) or not value.strip() or value in {".", ".."} or re.search(r'[<>:"/\\|?*\x00-\x1f]', value) or value.endswith((" ", ".")):
            raise ValueError("Недопустимое имя категории: " + repr(value))
        return value
    if audience == routing.get("thematic_audience"):
        base = root / component(routing["thematic_folder"])
        choices = routing.get("situation_folders", {})
        matches = list(dict.fromkeys(choices[v] for v in situations if v in choices))
        if len(matches) != 1:
            raise ValueError("Для тематической песни выбери одну ситуацию для папки: " + (", ".join(matches) or "ситуация не выбрана"))
        return base / component(matches[0])
    name = routing.get("audience_folders", {}).get(audience)
    return root / component(name) if name else root
