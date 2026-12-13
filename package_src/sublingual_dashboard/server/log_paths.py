import os
import stat
from pathlib import Path

import config


class InvalidLogPath(ValueError):
    pass


def log_directory():
    directory = Path(config.project_dir).resolve() / "logs"
    if directory.resolve() != directory:
        raise InvalidLogPath("Use a directory inside the project for logs.")
    return directory


def log_file(value):
    if not isinstance(value, str) or not value or "\0" in value:
        raise InvalidLogPath("A log filename is required.")

    directory = log_directory()
    requested = Path(value)
    if requested.name != value:
        requested = Path(os.path.abspath(value))
        project_logs = Path(os.path.abspath(config.project_dir)) / "logs"
        if requested.parent not in (directory, project_logs):
            raise InvalidLogPath("Choose a file in the project log directory.")

    name = requested.name
    if not name or name in {".", ".."} or ":" in name:
        raise InvalidLogPath("Choose a file in the project log directory.")
    path = directory / name
    if not stat.S_ISREG(path.lstat().st_mode) or path.resolve() != path:
        raise InvalidLogPath("Choose a regular file in the project log directory.")
    return path


def list_log_files():
    directory = log_directory()
    try:
        entries = list(directory.iterdir())
    except FileNotFoundError:
        return []

    files = []
    for entry in entries:
        try:
            info = entry.lstat()
            if stat.S_ISREG(info.st_mode):
                files.append((str(entry), info.st_ctime))
        except FileNotFoundError:
            # A concurrent rotation or deletion can remove a listed entry.
            continue
    return [name for name, _ in sorted(files, key=lambda item: item[1], reverse=True)]
