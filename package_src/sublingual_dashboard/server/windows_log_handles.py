"""Windows equivalents of directory pinning and no-follow file opens."""

import ctypes
import msvcrt
import os
from contextlib import ExitStack, contextmanager
from ctypes import wintypes


FILE_TRAVERSE = 0x20
FILE_READ_ATTRIBUTES = 0x80
GENERIC_READ = 0x80000000
FILE_SHARE_READ = 0x1
FILE_SHARE_WRITE = 0x2
OPEN_EXISTING = 3
FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000
FILE_FLAG_BACKUP_SEMANTICS = 0x02000000
FILE_ATTRIBUTE_DIRECTORY = 0x10
FILE_ATTRIBUTE_REPARSE_POINT = 0x400
FILE_ATTRIBUTE_TAG_INFO = 9
FILE_TYPE_DISK = 1
INVALID_HANDLE = ctypes.c_void_p(-1).value


class AttributeTagInfo(ctypes.Structure):
    _fields_ = [("attributes", wintypes.DWORD), ("reparse_tag", wintypes.DWORD)]


kernel = ctypes.WinDLL("kernel32", use_last_error=True)
create_file = kernel.CreateFileW
create_file.argtypes = [
    wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
    wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
]
create_file.restype = wintypes.HANDLE
get_file_info = kernel.GetFileInformationByHandleEx
get_file_info.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
get_file_info.restype = wintypes.BOOL
get_file_type = kernel.GetFileType
get_file_type.argtypes = [wintypes.HANDLE]
get_file_type.restype = wintypes.DWORD
close_handle = kernel.CloseHandle
close_handle.argtypes = [wintypes.HANDLE]
close_handle.restype = wintypes.BOOL


def open_handle(path, *, directory):
    # Attribute-only handles do not participate in sharing enforcement.
    # Use traverse access and exclude delete sharing to keep the directory in place.
    handle = create_file(
        str(path),
        FILE_TRAVERSE | FILE_READ_ATTRIBUTES if directory else GENERIC_READ,
        FILE_SHARE_READ | FILE_SHARE_WRITE,
        None,
        OPEN_EXISTING,
        FILE_FLAG_OPEN_REPARSE_POINT | FILE_FLAG_BACKUP_SEMANTICS,
        None,
    )
    if handle == INVALID_HANDLE:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if get_file_type(handle) != FILE_TYPE_DISK:
            raise ValueError("Expected a filesystem entry.")
        info = AttributeTagInfo()
        if not get_file_info(handle, FILE_ATTRIBUTE_TAG_INFO, ctypes.byref(info), ctypes.sizeof(info)):
            raise ctypes.WinError(ctypes.get_last_error())
        if info.attributes & FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError("Reparse points are outside the log boundary.")
        if directory != bool(info.attributes & FILE_ATTRIBUTE_DIRECTORY):
            raise ValueError("Unexpected filesystem entry type.")
        return handle
    except BaseException:
        close_handle(handle)
        raise


@contextmanager
def pin_directories(directory):
    with ExitStack() as stack:
        for path in (*reversed(directory.parents), directory):
            stack.callback(close_handle, open_handle(path, directory=True))
        yield


def open_regular_file(path):
    handle = open_handle(path, directory=False)
    try:
        descriptor = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_NOINHERIT)
    except BaseException:
        close_handle(handle)
        raise
    try:
        return os.fdopen(descriptor, "r")
    except BaseException:
        os.close(descriptor)
        raise
