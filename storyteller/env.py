"""Read the project's .env file, so the API key does not have to be exported every time.

Only KEY=value lines are understood. A variable that is already set in the shell wins over the file,
and values are never printed.
"""

from __future__ import annotations

import os
from pathlib import Path

DEFAULT_ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


def load_env(path: Path | str = DEFAULT_ENV_FILE) -> None:
    path = Path(path)
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip().removeprefix("export ").strip(), value.strip().strip("\"'")
        if key and value:
            os.environ.setdefault(key, value)
