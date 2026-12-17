"""What still needs capturing, built from what the code and config actually use:
the go_home handlers, the bottom-menu tabs, and every id/key in config/actions/.
"""

import re

from . import nav, vision
from .actions import load_actions
from .session import Session

LAYOUT_KEY = re.compile(r"[a-z_][a-z0-9_]*(\.[a-z0-9_]+)+")


def words_in_actions(pattern: re.Pattern) -> dict[str, str]:
    found = {}
    for action in load_actions().values():
        for line in action.lines:
            for word in line.replace(":", " ").split():
                if pattern.fullmatch(word):
                    found.setdefault(word, f"used by action {action.name}")
    return found


def templates() -> dict[str, str]:
    """Every template id in use -> what to crop."""
    needed = {
        "buttons/close": "close button of a popup (X, Confirm, ...). Same id for all popups, one image each",
        **{
            f"nav/{tab}": f"{tab.capitalize()} tab in the bottom menu while it's selected (crop just the tab)"
            for tab in nav.TABS
        },
    }
    for template_id, _ in nav.HANDLERS:
        needed.setdefault(template_id, "used by go_home")
    return {**needed, **{k: v for k, v in words_in_actions(vision.ID_PATTERN).items() if k not in needed}}


def layout_keys() -> dict[str, str]:
    """Every layout.toml key in use -> what it is."""
    needed = {
        f"nav.{tab}": f"center of the {tab.capitalize()} tab (the recorder shows coordinates on hover)"
        for tab in nav.TABS
    }
    return {**needed, **{k: v for k, v in words_in_actions(LAYOUT_KEY).items() if k not in needed}}


def image_count(template_id: str) -> int:
    return len(list((vision.TEMPLATES / template_id).glob("*.png")))


def layout_value(layout: dict, key: str):
    value = layout
    for part in key.split("."):
        value = value.get(part) if isinstance(value, dict) else None
    return value


def template_choices() -> dict[str, str]:
    """For the capture dialog: missing ids first, then the rest, each with a hint."""
    needed = templates()
    missing = {i: f"MISSING. {h}" for i, h in needed.items() if not image_count(i)}
    have = {
        i: f"Has {image_count(i)} image(s); saving adds another. {needed.get(i, '')}"
        for i in [*needed, *vision.all_ids()]
        if i not in missing
    }
    return {**missing, **have}


def report(s: Session) -> None:
    s.log("Templates (Record action: drag a box):")
    for template_id, hint in templates().items():
        n = image_count(template_id)
        mark = f"[x] {n} image{'s' if n > 1 else ''}" if n else "[ ] missing"
        own = vision.match_settings(template_id)
        strict = ", ".join(f"{k} {v:g}" for k, v in own.items()) if own else "default strictness"
        s.log(f"  {mark:12}  {template_id:24} {hint} ({strict})")
    s.log("Positions (config/layout.toml):")
    for key, hint in layout_keys().items():
        value = layout_value(s.settings.layout, key)
        mark = f"[x] {value}" if value else "[ ] missing"
        s.log(f"  {mark:12}  {key:24} {hint}")
