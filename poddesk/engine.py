"""Use only a fixed, app-local protocol worker, never PATH or a system installation."""
import hashlib
import sys
from contextlib import contextmanager
from pathlib import Path

from .files import Item, hold

ROOT = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[1]
ENGINE = ROOT / "transfer" / "nekodrop-engine.exe"
SHA256 = "f78872c7cabdeb3329ada76f0d2950d79d1f3ed247332b3e82f8e451c2419e17"


@contextmanager
def verified(path: Path):
    """Keep the validated executable read-only through CreateProcess on Windows."""
    try:
        item = Item.read(str(path))
    except OSError as exc:
        raise ValueError("内置投送引擎缺失，请重新解压完整安装包") from exc
    with hold([item]):
        with path.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != SHA256:
                raise ValueError("内置投送引擎校验失败，请重新解压完整安装包")
        yield
