"""Remember a child's favourite characters between nights.

A small JSON file on this machine, one profile per child name. Nothing here is sent anywhere:
the child's name stays in this file, and only the characters a parent chooses to bring back
are added to the story request.

Design choices:
- Characters are counted each night they appear in a story, and ranked by count, then recency.
- A request that needed a safety reframe is not remembered, so a scary character never becomes a "favourite".
- The file is private to the user (0600), written atomically, and a damaged file is backed up, never lost.
- A parent can clear a child's profile with `forget`.
"""

from __future__ import annotations

import json
import os
import re
from datetime import date
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
# Kept inside the project by default, as <project>/.profiles/profiles.json. BEDTIME_STORYTELLER_HOME names a
# different folder to hold profiles.json, and --profile-file names the file itself.
DEFAULT_PATH = Path(os.environ.get("BEDTIME_STORYTELLER_HOME", PROJECT_ROOT / ".profiles")) / "profiles.json"
MAX_NAME_LEN = 60

_LEADING_ARTICLE = re.compile(r"^(a|an|the)\s+", re.IGNORECASE)


def character_key(name: str) -> str:
    """'The Dragon' and 'a dragon' are the same character, and so are 'Bob' and 'Bob the cat'.

    A name that does not start with an article is a given name, optionally followed by 'the <kind>', so the
    given name is the key. 'the king of the forest' starts with an article and is left whole."""
    text = " ".join(name.lower().split())
    if _LEADING_ARTICLE.match(text):
        return _LEADING_ARTICLE.sub("", text)
    head, _, kind = text.partition(" the ")
    return head if kind and head else text


def child_key(name: str) -> str:
    return " ".join(name.lower().split())


class ProfileStore:
    def __init__(self, path: Path | str = DEFAULT_PATH):
        self.path = Path(path)

    # Reading --------------------------------------------------------------

    def _load(self) -> dict:
        if not self.path.exists():
            return {}
        try:
            data = json.loads(self.path.read_text())
            if isinstance(data, dict):
                return data
        except (json.JSONDecodeError, OSError):
            pass
        # Damaged file: keep it for the parent to inspect instead of silently overwriting it.
        self.path.replace(self.path.with_suffix(".json.bak"))
        return {}

    def favorites(self, child: str, limit: int = 5) -> list[str]:
        """The child's characters, most-loved first: by number of nights, then most recent."""
        chars = self._load().get(child_key(child), {}).get("characters", {})
        ranked = sorted(chars.values(), key=lambda c: (c["count"], c["last_seen"]), reverse=True)
        return [c["name"] for c in ranked[:limit]]

    # Writing --------------------------------------------------------------

    def remember(self, child: str, characters: list[str], today: date | None = None) -> None:
        """Count each character once for tonight's story."""
        today_s = (today or date.today()).isoformat()
        data = self._load()
        profile = data.setdefault(child_key(child), {"characters": {}})
        seen = set()
        for name in characters:
            name = " ".join(name.split())
            key = character_key(name)
            if not key or len(name) > MAX_NAME_LEN or key in seen:
                continue
            seen.add(key)
            entry = profile["characters"].setdefault(key, {"name": name, "count": 0, "last_seen": today_s})
            if len(name) > len(entry["name"]):
                entry["name"] = name  # "Bob the cat" says more than "Bob"
            entry["count"] += 1
            entry["last_seen"] = today_s
        self._save(data)

    def forget(self, child: str) -> bool:
        data = self._load()
        removed = data.pop(child_key(child), None) is not None
        if removed:
            self._save(data)
        return removed

    def _save(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False))
        os.chmod(tmp, 0o600)
        tmp.replace(self.path)
