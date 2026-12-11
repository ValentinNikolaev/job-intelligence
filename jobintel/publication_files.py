from __future__ import annotations

import subprocess
from pathlib import Path


class PublicationFiles:
    """Files that can appear in the Git publication, including newly generated artifacts."""

    def __init__(self, registry_root: Path) -> None:
        registry_root = registry_root.resolve()
        project_root = registry_root.parent
        self.files: set[Path] | None = None
        self.directories: set[Path] = set()
        if (project_root / ".git").exists():
            paths = subprocess.check_output(
                ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", registry_root.name],
                cwd=project_root,
            )
            checked_out = (project_root / name for name in paths.decode("utf-8").split("\0") if name)
            self.files = {path for path in checked_out if path.is_file()}
            self.directories = {
                directory for path in self.files for directory in path.parents
                if directory.is_relative_to(registry_root)
            }

    def has_file(self, path: Path) -> bool:
        return path.is_file() if self.files is None else path in self.files

    def has_directory(self, path: Path) -> bool:
        if self.files is None:
            return path.is_dir() and any(path.iterdir())
        return path in self.directories
