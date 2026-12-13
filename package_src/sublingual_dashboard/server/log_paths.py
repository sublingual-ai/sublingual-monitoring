import ctypes
import errno
import os
import stat
import sys
from contextlib import ExitStack, contextmanager
from pathlib import Path

import config

if os.name == "nt":
    from windows_log_handles import open_regular_file, pin_directories


class InvalidLogPath(ValueError):
    pass


@contextmanager
def posix_directory(directory):
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    descriptor = os.open(directory.anchor, flags)
    try:
        for component in directory.parts[1:]:
            child = os.open(component, flags, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
        yield descriptor
    finally:
        os.close(descriptor)


@contextmanager
def project_logs():
    directory = Path(os.path.abspath(config.project_dir)) / "logs"
    with ExitStack() as leases:
        try:
            if os.name == "nt":
                leases.enter_context(pin_directories(directory))
                descriptor = None
            else:
                descriptor = leases.enter_context(posix_directory(directory))
        except ValueError as error:
            raise InvalidLogPath("Use a real directory inside the project for logs.") from error
        except OSError as error:
            if error.errno not in {errno.ENOTDIR, errno.ELOOP}:
                raise
            raise InvalidLogPath("Use a real directory inside the project for logs.") from error
        yield LogDirectory(directory, descriptor)


def regular_file(info):
    attributes = getattr(info, "st_file_attributes", 0)
    return stat.S_ISREG(info.st_mode) and not attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT


def rename_without_replacing(descriptor, source, destination):
    # The POSIX os.rename API replaces an existing destination.
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform == "darwin":
        rename = getattr(libc, "renameatx_np", None)
        flags = 0x00000004  # RENAME_EXCL
    else:
        rename = getattr(libc, "renameat2", None)
        flags = 1  # RENAME_NOREPLACE
    if rename is None:
        raise OSError(errno.ENOTSUP, "This platform does not support renaming without replacing.")

    rename.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    rename.restype = ctypes.c_int
    if rename(descriptor, os.fsencode(source), descriptor, os.fsencode(destination), flags) != 0:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), destination)


class LogDirectory:
    def __init__(self, path, descriptor):
        self.path = path
        self.descriptor = descriptor

    def _entry(self, name):
        # Windows keeps the absolute path stable with the directory leases.
        # POSIX resolves these names relative to the retained descriptor.
        return name if self.descriptor is not None else self.path / name

    def _name(self, value):
        if not isinstance(value, str) or not value or "\0" in value:
            raise InvalidLogPath("A log filename is required.")
        requested = Path(value)
        if requested.name != value:
            requested = Path(os.path.abspath(value))
            if requested.parent != self.path:
                raise InvalidLogPath("Choose a file in the project log directory.")
        name = requested.name
        if not name or name in {".", ".."} or ":" in name:
            raise InvalidLogPath("Choose a file in the project log directory.")
        return name

    def _stat(self, name):
        return os.stat(self._entry(name), dir_fd=self.descriptor, follow_symlinks=False)

    def _regular_name(self, value):
        name = self._name(value)
        if not regular_file(self._stat(name)):
            raise InvalidLogPath("Choose a regular file in the project log directory.")
        return name

    def list(self):
        root = self.descriptor if self.descriptor is not None else self.path
        files = []
        for name in os.listdir(root):
            try:
                info = self._stat(name)
                if regular_file(info):
                    files.append((str(self.path / name), info.st_ctime))
            except FileNotFoundError:
                # A concurrent rotation or deletion can remove a listed entry.
                continue
        return [name for name, _ in sorted(files, key=lambda item: item[1], reverse=True)]

    def read(self, value):
        name = self._regular_name(value)
        if self.descriptor is None:
            try:
                return open_regular_file(self.path / name)
            except ValueError as error:
                raise InvalidLogPath("Choose a regular file in the project log directory.") from error

        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        try:
            descriptor = os.open(name, flags, dir_fd=self.descriptor)
        except OSError as error:
            if error.errno != errno.ELOOP:
                raise
            raise InvalidLogPath("Choose a regular file in the project log directory.") from error
        try:
            if not regular_file(os.fstat(descriptor)):
                raise InvalidLogPath("Choose a regular file in the project log directory.")
            return os.fdopen(descriptor, "r")
        except BaseException:
            os.close(descriptor)
            raise

    def rename(self, value, new_stem):
        if (
            not isinstance(new_stem, str)
            or not new_stem.strip()
            or new_stem in {".", ".."}
            or any(character in new_stem for character in "/\\:\0")
        ):
            raise InvalidLogPath("Use a single filename as the new log name.")
        new_name = f"{new_stem}.jsonl"
        name = self._regular_name(value)
        if name == new_name:
            raise FileExistsError
        # The native rename moves the entry itself if it changes to a link.
        if self.descriptor is None:
            # On Windows os.rename fails if the destination already exists.
            os.rename(self.path / name, self.path / new_name)
        else:
            rename_without_replacing(self.descriptor, name, new_name)
        return self.path / new_name

    def delete(self, value):
        name = self._regular_name(value)
        os.unlink(self._entry(name), dir_fd=self.descriptor)
