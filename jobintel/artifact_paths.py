from __future__ import annotations

from pathlib import PurePath


def is_word_lock_file(path: PurePath) -> bool:
    return path.name.startswith("~$") and path.suffix.casefold() == ".docx"
