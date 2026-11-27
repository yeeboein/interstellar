"""Reading and safely extracting archives (.tar.gz, .gz.tar, .tar.xz, .zip, ...)."""

from __future__ import annotations

import bz2
import gzip
import lzma
import os
import shutil
import stat
import subprocess
import tarfile
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Callable, Optional

ProgressCb = Optional[Callable[[float, str], None]]

ARCHIVE_SUFFIXES = (
    ".tar.gz", ".tgz", ".gz.tar", ".tar.xz", ".txz", ".tar.bz2", ".tbz", ".tbz2",
    ".tar.zst", ".tzst", ".tar.lz", ".tar.lzma", ".tar", ".zip", ".gz", ".xz", ".bz2",
)


class ArchiveError(Exception):
    pass


@dataclass
class Entry:
    name: str
    size: int
    is_dir: bool
    is_link: bool = False
    executable: bool = False


def is_archive_name(name: str) -> bool:
    lower = name.lower()
    return any(lower.endswith(s) for s in ARCHIVE_SUFFIXES)


def strip_archive_suffix(name: str) -> str:
    lower = name.lower()
    for s in sorted(ARCHIVE_SUFFIXES, key=len, reverse=True):
        if lower.endswith(s):
            return name[: -len(s)]
    return name


def _is_zst(path: Path) -> bool:
    with open(path, "rb") as fh:
        return fh.read(4) == b"\x28\xb5\x2f\xfd"


def detect_format(path: str | os.PathLike) -> str:
    """Return 'tar', 'zip', 'zst-tar', 'gz', 'xz', 'bz2' or raise ArchiveError.

    Detection is by content, so oddly named files such as ``foo.gz.tar`` work.
    """
    path = Path(path)
    if not path.is_file():
        raise ArchiveError(f"File not found: {path}")
    if zipfile.is_zipfile(path):
        return "zip"
    try:
        if tarfile.is_tarfile(path):
            return "tar"
    except (OSError, EOFError, tarfile.TarError):
        pass
    if _is_zst(path):
        return "zst-tar"
    with open(path, "rb") as fh:
        magic = fh.read(6)
    if magic[:2] == b"\x1f\x8b":
        return "gz"
    if magic[:6] == b"\xfd7zXZ\x00":
        return "xz"
    if magic[:3] == b"BZh":
        return "bz2"
    raise ArchiveError(f"{path.name} is not a supported archive")


def _single_name(path: Path) -> str:
    name = path.name
    for s in (".gz", ".xz", ".bz2"):
        if name.lower().endswith(s):
            return name[: -len(s)] or "file"
    return name + ".out"


def list_entries(path: str | os.PathLike) -> list[Entry]:
    path = Path(path)
    fmt = detect_format(path)
    if fmt == "zip":
        with zipfile.ZipFile(path) as zf:
            out = []
            for info in zf.infolist():
                mode = (info.external_attr >> 16) & 0o777
                out.append(Entry(info.filename.rstrip("/"), info.file_size, info.is_dir(),
                                 executable=bool(mode & 0o111)))
            return out
    if fmt == "tar":
        with tarfile.open(path) as tf:
            return [
                Entry(m.name.rstrip("/"), m.size, m.isdir(), m.issym() or m.islnk(),
                      bool(m.mode & 0o111) and m.isfile())
                for m in tf.getmembers()
            ]
    if fmt == "zst-tar":
        with tempfile.TemporaryDirectory() as tmp:
            tar_path = _decompress_zst(path, Path(tmp))
            return list_entries(tar_path)
    # single compressed file
    return [Entry(_single_name(path), 0, False)]


def _decompress_zst(path: Path, workdir: Path) -> Path:
    out = workdir / "archive.tar"
    try:
        import zstandard  # type: ignore

        with open(path, "rb") as src, open(out, "wb") as dst:
            zstandard.ZstdDecompressor().copy_stream(src, dst)
        return out
    except ImportError:
        pass
    if shutil.which("zstd"):
        subprocess.run(["zstd", "-d", "-q", "-f", "-o", str(out), str(path)], check=True)
        return out
    raise ArchiveError("Zstandard archives need the 'zstd' program (e.g. apt install zstd)")


def _safe_target(dest: Path, name: str) -> Path:
    """Resolve *name* inside *dest*, refusing absolute paths and '..' escapes."""
    pure = PurePosixPath(name)
    if pure.is_absolute() or ".." in pure.parts:
        raise ArchiveError(f"Refusing unsafe path in archive: {name}")
    target = (dest / pure).resolve()
    if target != dest and dest not in target.parents:
        raise ArchiveError(f"Refusing unsafe path in archive: {name}")
    return target


def _extract_tar(path: Path, dest: Path, progress: ProgressCb) -> None:
    with tarfile.open(path) as tf:
        members = tf.getmembers()
        total = len(members) or 1
        safe = []
        for m in members:
            _safe_target(dest, m.name)
            if m.isdev():
                continue  # never create device nodes
            if m.issym() or m.islnk():
                link = m.linkname
                base = PurePosixPath(m.name).parent if m.issym() else PurePosixPath()
                _safe_target(dest, str(base / link))
            safe.append(m)
        has_filter = hasattr(tarfile, "data_filter")
        for i, m in enumerate(safe):
            if has_filter:
                tf.extract(m, dest, filter="data")
            else:  # pragma: no cover - Python < 3.11.4
                m.mode &= 0o755
                tf.extract(m, dest)
            if progress and (i % 25 == 0 or i == len(safe) - 1):
                progress((i + 1) / total, m.name)


def _extract_zip(path: Path, dest: Path, progress: ProgressCb) -> None:
    with zipfile.ZipFile(path) as zf:
        infos = zf.infolist()
        total = len(infos) or 1
        for info in infos:
            _safe_target(dest, info.filename)
        for i, info in enumerate(infos):
            target = Path(zf.extract(info, dest))
            mode = (info.external_attr >> 16) & 0o777
            if mode and not info.is_dir():
                os.chmod(target, mode & 0o755)
            if progress and (i % 25 == 0 or i == total - 1):
                progress((i + 1) / total, info.filename)


def extract(path: str | os.PathLike, dest: str | os.PathLike, progress: ProgressCb = None) -> Path:
    """Extract *path* into directory *dest* (created if needed). Returns *dest*."""
    path = Path(path)
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    dest = dest.resolve()
    fmt = detect_format(path)
    if fmt == "zip":
        _extract_zip(path, dest, progress)
    elif fmt == "tar":
        _extract_tar(path, dest, progress)
    elif fmt == "zst-tar":
        with tempfile.TemporaryDirectory() as tmp:
            _extract_tar(_decompress_zst(path, Path(tmp)), dest, progress)
    else:
        opener = {"gz": gzip.open, "xz": lzma.open, "bz2": bz2.open}[fmt]
        target = dest / _single_name(path)
        with opener(path, "rb") as src, open(target, "wb") as dst:
            shutil.copyfileobj(src, dst)
        if progress:
            progress(1.0, target.name)
    return dest


def single_root(dest: Path) -> Path:
    """If *dest* holds exactly one directory (typical for tarballs), return it."""
    children = [c for c in dest.iterdir() if not c.name.startswith(".")]
    if len(children) == 1 and children[0].is_dir() and not children[0].is_symlink():
        return children[0]
    return dest


def default_extract_dir(archive: Path) -> Path:
    """Pick a non-existing folder next to the archive, named after it."""
    base = archive.parent / (strip_archive_suffix(archive.name) or "extracted")
    candidate, n = base, 2
    while candidate.exists():
        candidate = base.with_name(f"{base.name} ({n})")
        n += 1
    return candidate


def human_size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def is_executable_file(p: Path) -> bool:
    try:
        st = p.stat()
    except OSError:
        return False
    return stat.S_ISREG(st.st_mode) and bool(st.st_mode & 0o111)
