"""Stage local regular files, and hold the validated Windows handles until completion."""
from __future__ import annotations

import os
import stat
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path


def _check_local(path: Path) -> None:
    if not path.is_absolute() or path.drive.startswith("\\") or ".." in path.parts:
        raise ValueError("请使用本机的绝对路径")
    if os.name == "nt":
        import ctypes
        if (len(path.drive) != 2 or ":" in str(path)[2:] or os.path.isreserved(path)
                or ctypes.windll.kernel32.GetDriveTypeW(path.anchor) not in (2, 3, 6)):
            raise ValueError("请先将文件保存到本机磁盘")
    for parent in reversed(path.parents):
        if parent.is_symlink() or parent.is_junction():
            raise ValueError("请直接选择原文件，不接受链接目录")


@dataclass(frozen=True)
class Item:
    path: Path
    size: int
    stamp: tuple[int, ...] = ()

    def as_view(self):
        return dict(path=str(self.path), name=self.path.name, size=self.size)

    @classmethod
    def read(cls, raw: str):
        path = Path(raw)
        _check_local(path)
        st = path.lstat()
        if (not stat.S_ISREG(st.st_mode)
                or getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise ValueError("仅支持本机普通文件，不接受文件夹、符号链接或云端占位文件")
        return cls(path, st.st_size, (st.st_dev, st.st_ino, st.st_mtime_ns))


def hold(items: list[Item]) -> ExitStack:
    """Deny concurrent edits/deletion before rechecking the staged identity on Windows."""
    with ExitStack() as leases:
        for item in items:
            _check_local(item.path)
            if os.name == "nt":
                import _winapi
                # GENERIC_READ, FILE_SHARE_READ, OPEN_EXISTING, FILE_FLAG_OPEN_REPARSE_POINT
                handle = _winapi.CreateFile(str(item.path), 0x80000000, 1, 0, 3, 0x00200000, 0)
                leases.callback(_winapi.CloseHandle, handle)
            else:
                leases.enter_context(item.path.open("rb"))
            if item != Item.read(str(item.path)):
                raise ValueError("待发文件已更改，请移除后重新选择")
        return leases.pop_all()
