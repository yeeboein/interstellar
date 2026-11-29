"""Install downloaded files as apps, keep a registry of them, and uninstall them again."""

from __future__ import annotations

import configparser
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import time
import uuid
from pathlib import Path
from typing import Callable, Optional

from interstellar import archive, paths

LogCb = Callable[[str], None]


class InstallError(Exception):
    pass


# --------------------------------------------------------------------------- helpers


class NeedsTerminal(InstallError):
    """Admin rights are needed but there's no graphical password prompt (pkexec)."""

    def __init__(self, cmd: list[str]):
        super().__init__("This step needs administrator rights. It will run in a terminal "
                         "where you can type your password.")
        self.cmd = cmd


class NeedsScript(InstallError):
    """The archive ships its own installer script instead of a ready-to-run program."""

    def __init__(self, script: Path):
        super().__init__(f"{script.name} must be run to finish installing")
        self.script = script


def kind_of(path: Path) -> str:
    path = Path(path)
    n = path.name.lower()
    if not path.exists():
        return kind_from_name(n)
    if n.endswith(".appimage"):
        return "appimage"
    if n.endswith(".deb"):
        return "deb"
    if n.endswith(".rpm"):
        return "rpm"
    if n.endswith(".pkg.tar.zst") or n.endswith(".pkg.tar.xz"):
        return "pacman"
    if n.endswith((".flatpakref", ".flatpak")):
        return "flatpak"
    if n.endswith(".snap"):
        return "snap"
    if n.endswith((".sh", ".run", ".bin")):
        return "script"
    try:
        archive.detect_format(path)
        return "archive"
    except archive.ArchiveError:
        pass
    if _is_elf(path):
        return "binary"
    return "unknown"


def kind_from_name(name: str) -> str:
    n = name.lower()
    for kind, suffixes in (("appimage", (".appimage",)), ("deb", (".deb",)), ("rpm", (".rpm",)),
                           ("pacman", (".pkg.tar.zst", ".pkg.tar.xz")),
                           ("flatpak", (".flatpakref", ".flatpak")), ("snap", (".snap",)),
                           ("script", (".sh", ".run", ".bin"))):
        if n.endswith(suffixes):
            return kind
    return "archive" if archive.is_archive_name(n) else "unknown"


def _is_elf(p: Path) -> bool:
    try:
        with open(p, "rb") as fh:
            return fh.read(4) == b"\x7fELF"
    except OSError:
        return False


_VERSION_TAIL = re.compile(
    r"([-_. ](v?\d[\w.+~-]*|linux|x86[-_]64|amd64|x64|aarch64|arm64|armhf|armv7l?|i[36]86|"
    r"gnu|musl|static|portable|appimage|setup|installer|release|unknown|universal|bin))+$", re.I)


def guess_app_name(filename: str) -> str:
    """'Foo_Bar-1.2.3-x86_64.AppImage' -> 'Foo Bar'."""
    base = archive.strip_archive_suffix(filename)
    for ext in (".AppImage", ".appimage", ".deb", ".rpm", ".snap", ".flatpakref", ".flatpak",
                ".run", ".sh", ".bin", ".pkg"):
        if base.lower().endswith(ext.lower()):
            base = base[: -len(ext)]
    prev = None
    while prev != base:
        prev = base
        base = _VERSION_TAIL.sub("", base)
    base = re.sub(r"[_]+", " ", base).strip(" -_.")
    return base or archive.strip_archive_suffix(filename) or "app"


def slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return s or "app"


def run(cmd: list[str], log: LogCb, cwd: Optional[Path] = None, timeout: int = 1800) -> str:
    log("$ " + " ".join(shlex.quote(c) for c in cmd))
    try:
        proc = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, text=True, errors="replace")
    except FileNotFoundError as e:
        raise InstallError(f"Program not found: {cmd[0]}") from e
    out = []
    assert proc.stdout is not None
    start = time.monotonic()
    with proc.stdout:
        for line in proc.stdout:
            line = line.rstrip()
            out.append(line)
            if line:
                log(line)
            if time.monotonic() - start > timeout:
                proc.kill()
                proc.wait()
                raise InstallError("Command took too long and was stopped")
    code = proc.wait()
    if cmd[0] == "pkexec" and code in (126, 127):
        raise InstallError("Authorization was cancelled or refused")
    if code != 0:
        raise InstallError(f"{os.path.basename(cmd[0])} failed (exit code {code})")
    return "\n".join(out)


def privileged(cmd: list[str]) -> list[str]:
    if os.geteuid() == 0:
        return cmd
    if shutil.which("pkexec"):
        return ["pkexec"] + cmd
    if shutil.which("sudo"):
        raise NeedsTerminal(cmd)
    raise InstallError("Installing system packages needs administrator rights, but neither "
                       "'pkexec' nor 'sudo' is available.")


def run_admin_in_terminal(cmd: list[str]) -> None:
    term = find_terminal()
    if term is None:
        raise InstallError("No terminal program found. Run this yourself:\nsudo "
                           + " ".join(shlex.quote(c) for c in cmd))
    line = "sudo " + " ".join(shlex.quote(c) for c in cmd)
    subprocess.Popen(term + ["bash", "-c", f"echo {shlex.quote('$ ' + line)}; {line}; echo; "
                                           "read -r -p 'Finished. Press Enter to close…' _"],
                     start_new_session=True)


def _quote_exec(arg: str) -> str:
    """Quote an argument for a .desktop Exec= line (freedesktop spec)."""
    if re.fullmatch(r"[A-Za-z0-9_@%+=:,./-]+", arg):
        return arg
    escaped = re.sub(r'(["`$\\])', r"\\\1", arg)
    return f'"{escaped}"'


def _desktop_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("\n", " ").replace("\r", " ")


def _exec_line(exec_path: Path, args=(), env: Optional[dict] = None) -> str:
    parts = []
    if env:
        parts.append("env")
        parts += [f"{k}={_quote_exec(v)}" for k, v in env.items()]
    parts.append(_quote_exec(str(exec_path)))
    parts += [_quote_exec(a) for a in args]
    return " ".join(parts) + " %U"


def write_desktop_entry(slug: str, name: str, exec_path: Path, icon: Optional[str],
                        comment: str = "", terminal: bool = False, args=(),
                        env: Optional[dict] = None) -> Path:
    paths.desktop_dir().mkdir(parents=True, exist_ok=True)
    target = paths.desktop_dir() / f"interstellar-{slug}.desktop"
    lines = [
        "[Desktop Entry]",
        "Type=Application",
        f"Name={_desktop_escape(name)}",
        f"Comment={_desktop_escape(comment or 'Installed with Interstellar')}",
        f"Exec={_exec_line(exec_path, args, env)}",
        f"Icon={_desktop_escape(icon or 'application-x-executable')}",
        f"Terminal={'true' if terminal else 'false'}",
        "Categories=Utility;",
        "X-Interstellar=true",
    ]
    target.write_text("\n".join(lines) + "\n")
    target.chmod(0o755)
    _refresh_desktop_db()
    return target


def _refresh_desktop_db() -> None:
    """Make the new menu entry show up straight away on GNOME, KDE, Xfce, Cinnamon…"""
    if shutil.which("update-desktop-database"):
        subprocess.run(["update-desktop-database", str(paths.desktop_dir())],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    hicolor = paths.icon_dir().parent.parent
    if hicolor.is_dir():
        try:
            os.utime(hicolor)  # icon themes watch the folder's timestamp
        except OSError:
            pass
        if shutil.which("gtk-update-icon-cache"):
            subprocess.run(["gtk-update-icon-cache", "-q", "-t", "-f", str(hicolor)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    for prog in ("kbuildsycoca6", "kbuildsycoca5"):  # KDE caches its menu
        if shutil.which(prog):
            subprocess.Popen([prog], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True)
            break


PATH_MARK = "# Added by Interstellar"


def ensure_path(log: LogCb) -> None:
    """Make sure ~/.local/bin is on PATH so installed commands work in a terminal."""
    bindir = str(paths.bin_dir())
    if bindir in os.environ.get("PATH", "").split(os.pathsep):
        return
    home = Path.home()
    rcs = [home / f for f in (".zshrc", ".bashrc") if (home / f).exists()] or [home / ".profile"]
    changed = []
    for rc in rcs:
        try:
            text = rc.read_text(errors="replace") if rc.exists() else ""
        except OSError:
            continue
        if ".local/bin" in text:
            continue
        with open(rc, "a") as fh:
            fh.write(f'\n{PATH_MARK}: run programs installed in ~/.local/bin\n'
                     'export PATH="$HOME/.local/bin:$PATH"\n')
        changed.append(rc.name)
    if changed:
        log(f"Added ~/.local/bin to your PATH in {', '.join(changed)} "
            "(open a new terminal to use the commands)")


def _userns_restricted() -> bool:
    """Ubuntu 24.04+ blocks the sandbox Electron/Chromium apps use unless they're set up."""
    for f, bad in (("/proc/sys/kernel/apparmor_restrict_unprivileged_userns", "1"),
                   ("/proc/sys/kernel/unprivileged_userns_clone", "0")):
        try:
            if Path(f).read_text().strip() == bad:
                return True
        except OSError:
            continue
    return False


def _has_libfuse2() -> bool:
    try:
        out = subprocess.run(["ldconfig", "-p"], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        out = ""
    if "libfuse.so.2" in out:
        return True
    return any(Path(d, "libfuse.so.2").exists() for d in
               ("/usr/lib", "/usr/lib64", "/lib", "/usr/lib/x86_64-linux-gnu",
                "/usr/lib/aarch64-linux-gnu", "/lib/x86_64-linux-gnu"))


def appimage_can_mount() -> bool:
    return Path("/dev/fuse").exists() and _has_libfuse2() and bool(
        shutil.which("fusermount") or shutil.which("fusermount3"))


def _install_icon(src: Path, slug: str) -> Optional[str]:
    if not src.is_file():
        return None
    suffix = src.suffix.lower() if src.suffix.lower() in (".png", ".svg", ".xpm") else ".png"
    dest_dir = paths.icon_dir() if suffix != ".svg" else paths.icon_dir().parent.parent / "scalable" / "apps"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"interstellar-{slug}{suffix}"
    shutil.copyfile(src.resolve(), dest)
    return str(dest)


WRAPPER_MARK = "# interstellar-wrapper"


def _link_bin(slug: str, target: Path, log: LogCb, args=(), env: Optional[dict] = None) -> Optional[Path]:
    paths.bin_dir().mkdir(parents=True, exist_ok=True)
    link = paths.bin_dir() / slug
    if link.exists() or link.is_symlink():
        ours = (link.is_symlink() and _managed(Path(os.readlink(link)))) or (
            link.is_file() and WRAPPER_MARK in link.read_text(errors="replace")[:200])
        if ours:
            link.unlink()
        else:
            log(f"Note: {link} already exists, not creating a command-line shortcut")
            return None
    if args or env:
        envs = " ".join(f"{k}={shlex.quote(v)}" for k, v in (env or {}).items())
        cmd = " ".join(shlex.quote(x) for x in [str(target), *args])
        link.write_text(f"#!/bin/sh\n{WRAPPER_MARK}\nexec {'env ' + envs + ' ' if envs else ''}{cmd} \"$@\"\n")
        link.chmod(0o755)
    else:
        link.symlink_to(target)
    log(f"Command-line shortcut: {link}")
    return link


def _managed(p: Path) -> bool:
    """Only paths inside our own folders may ever be deleted on uninstall."""
    try:
        rp = p.resolve() if not p.is_symlink() else p.parent.resolve() / p.name
    except OSError:
        return False
    roots = [paths.apps_dir(), paths.appimage_dir(), paths.bin_dir(), paths.desktop_dir(),
             paths.icon_dir().parent.parent]
    if not p.is_dir() or p.is_symlink():  # single files built from source live in ~/.local
        roots.append(Path.home() / ".local")
    for root in roots:
        root = root.resolve() if root.exists() else root
        if rp != root and root in rp.parents:
            return True
    return False


# --------------------------------------------------------------------------- registry


def load_registry() -> list[dict]:
    try:
        data = json.loads(paths.registry_file().read_text())
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def save_registry(records: list[dict]) -> None:
    f = paths.registry_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(records, indent=2))
    os.replace(tmp, f)


def _add_record(rec: dict) -> dict:
    records = [r for r in load_registry()
               if not (r.get("slug") == rec["slug"] and r.get("kind") == rec["kind"])]
    records.append(rec)
    save_registry(records)
    return rec


# --------------------------------------------------------------------------- install


def install(path: Path, log: LogCb, name: Optional[str] = None, source: str = "",
            version: str = "", progress: Optional[Callable[[float, str], None]] = None) -> dict:
    path = Path(path).resolve()
    kind = kind_of(path)
    name = name or guess_app_name(path.name)
    slug = slugify(name)
    log(f"Installing {path.name} as “{name}” ({kind})")
    rec = {
        "id": uuid.uuid4().hex, "name": name, "slug": slug, "kind": kind, "source": source,
        "version": version, "file": path.name, "installed_at": time.strftime("%Y-%m-%d %H:%M"),
        "files": [], "exec": None, "desktop_id": None, "package": None,
    }
    handler = {
        "appimage": _install_appimage, "archive": _install_archive, "binary": _install_binary,
        "deb": _install_deb, "rpm": _install_rpm, "pacman": _install_pacman,
        "flatpak": _install_flatpak, "snap": _install_snap,
    }.get(kind)
    if handler is None:
        raise InstallError(f"Don't know how to install {path.name}. "
                           "Try 'Download only' and open it yourself.")
    handler(path, rec, log, progress)
    if any(f.startswith(str(paths.bin_dir())) for f in rec["files"]):
        ensure_path(log)
    log(f"✔ {rec['name']} installed")
    return _add_record(rec)


def _appimage_metadata(appimage: Path, slug: str, log: LogCb) -> tuple[Optional[str], Optional[str]]:
    """Best effort: read the embedded .desktop file and icon. Returns (name, icon_path)."""
    with tempfile.TemporaryDirectory() as tmp:
        tmpd = Path(tmp)
        try:
            for pattern in ("*.desktop", ".DirIcon", "*.png", "*.svg", "chrome-sandbox",
                            "resources/app.asar"):
                subprocess.run([str(appimage), "--appimage-extract", pattern], cwd=tmpd,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60,
                               check=False)
        except (OSError, subprocess.TimeoutExpired):
            return None, None
        root = tmpd / "squashfs-root"
        if not root.is_dir():
            return None, None
        if (root / "chrome-sandbox").exists() or (root / "resources" / "app.asar").exists():
            appimage_flags["electron"] = True
        app_name, icon_name = None, None
        desktops = sorted(root.glob("*.desktop"))
        if desktops:
            cp = configparser.ConfigParser(interpolation=None, strict=False)
            try:
                cp.read(desktops[0], encoding="utf-8")
                sec = cp["Desktop Entry"]
                app_name, icon_name = sec.get("Name"), sec.get("Icon")
            except (KeyError, configparser.Error, UnicodeDecodeError):
                pass
        icon_src = None
        if icon_name:
            for ext in (".png", ".svg", ".xpm", ""):
                c = root / f"{icon_name}{ext}"
                if c.exists() and c.resolve().is_relative_to(root.resolve()):
                    icon_src = c
                    break
        dir_icon = root / ".DirIcon"
        if icon_src is None and dir_icon.exists():
            try:
                if dir_icon.resolve().is_relative_to(root.resolve()):
                    icon_src = dir_icon
            except OSError:
                pass
        icon = _install_icon(icon_src, slug) if icon_src else None
        if icon:
            log(f"Found app icon{f' and name “{app_name}”' if app_name else ''}")
        return app_name, icon


appimage_flags: dict = {}


def _install_appimage(path: Path, rec: dict, log: LogCb, progress) -> None:
    appimage_flags.clear()
    dest_dir = paths.appimage_dir()
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{rec['slug']}.AppImage"
    if path != dest:
        shutil.copyfile(path, dest)
    dest.chmod(0o755)
    log(f"Saved to {dest}")
    real_name, icon = _appimage_metadata(dest, rec["slug"], log)
    if real_name and rec["name"] == guess_app_name(path.name):
        rec["name"] = real_name
    if icon:
        rec["files"].append(icon)
    env, args = {}, []
    if not appimage_can_mount():
        # Without FUSE an AppImage can't mount itself; this makes it unpack and run instead.
        env["APPIMAGE_EXTRACT_AND_RUN"] = "1"
        log("FUSE isn't available, so the app will unpack itself when it starts "
            "(works everywhere, starts a bit slower)")
    if appimage_flags.get("electron") and _userns_restricted():
        args.append("--no-sandbox")
        log("Electron app on a system that restricts its sandbox: launching with --no-sandbox")
    desktop = write_desktop_entry(rec["slug"], rec["name"], dest, icon, args=args, env=env)
    link = _link_bin(rec["slug"], dest, log, args, env)
    rec["files"] += [str(dest), str(desktop)] + ([str(link)] if link else [])
    rec["exec"] = str(dest)
    rec["desktop_id"] = desktop.name


def _install_binary(path: Path, rec: dict, log: LogCb, progress) -> None:
    dest_dir = paths.apps_dir() / rec["slug"]
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / rec["slug"]
    shutil.copyfile(path, dest)
    dest.chmod(0o755)
    desktop = write_desktop_entry(rec["slug"], rec["name"], dest, None)
    link = _link_bin(rec["slug"], dest, log)
    rec["files"] += [str(dest_dir), str(desktop)] + ([str(link)] if link else [])
    rec["exec"] = str(dest)
    rec["desktop_id"] = desktop.name


SOURCE_MARKERS = ("configure", "configure.ac", "Makefile", "CMakeLists.txt", "meson.build",
                  "setup.py", "pyproject.toml", "Cargo.toml", "go.mod", "package.json")
SKIP_DIRS = {"lib", "lib64", "libexec", "share", "include", "doc", "docs", "man", "locale",
             "plugins", "resources", "node_modules", "__pycache__", "site-packages", "test",
             "tests", "examples", "src"}


def find_executables(root: Path, max_depth: int = 4) -> list[Path]:
    found = []
    root_depth = len(root.parts)
    for dirpath, dirnames, filenames in os.walk(root):
        depth = len(Path(dirpath).parts) - root_depth
        dirnames[:] = [d for d in dirnames if d.lower() not in SKIP_DIRS and not d.startswith(".")
                       and depth < max_depth]
        for fn in filenames:
            p = Path(dirpath) / fn
            if p.is_symlink() or ".so" in fn or fn.endswith((".py", ".txt", ".md", ".json")):
                continue
            if archive.is_executable_file(p) and (_is_elf(p) or _has_shebang(p)):
                found.append(p)
            elif "." not in fn and p.is_file() and _is_elf(p):
                p.chmod(0o755)  # zips often lose the "executable" permission
                found.append(p)
    return found


def _has_shebang(p: Path) -> bool:
    try:
        with open(p, "rb") as fh:
            return fh.read(2) == b"#!"
    except OSError:
        return False


def pick_main_executable(root: Path, slug: str, candidates: list[Path]) -> Optional[Path]:
    def score(p: Path) -> tuple:
        stem = slugify(p.stem)
        s = 0
        if stem == slug:
            s += 50
        elif stem and (stem in slug or slug.split("-")[0] == stem or slug in stem):
            s += 25
        if p.parent.name == "bin":
            s += 10
        if _is_elf(p):
            s += 5
        if re.search(r"(uninstall|update|crash|helper|sandbox|install|setup)", p.name, re.I):
            s -= 30
        depth = len(p.relative_to(root).parts)
        return (s - depth * 2, -len(p.name))
    if not candidates:
        return None
    return max(candidates, key=score)


def _find_icon(root: Path, slug: str) -> Optional[Path]:
    best, best_score = None, -1
    for p in list(root.rglob("*.png"))[:2000] + list(root.rglob("*.svg"))[:2000]:
        n = p.stem.lower()
        s = 0
        if slugify(p.stem) == slug:
            s += 20
        if "icon" in n or "logo" in n:
            s += 10
        if p.suffix == ".svg":
            s += 3
        for size in ("512", "256", "128"):
            if size in str(p):
                s += int(size) // 128
                break
        if s > best_score:
            best, best_score = p, s
    return best if best_score >= 10 else None


INSTALL_SCRIPTS = ("install.sh", "install", "setup.sh", "installer.sh", "install.run")


def _read_desktop(path: Path) -> dict:
    cp = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        cp.read(path, encoding="utf-8")
        return dict(cp["Desktop Entry"])
    except (KeyError, configparser.Error, UnicodeDecodeError):
        return {}


def _desktop_hints(root: Path, slug: str) -> tuple[Optional[str], Optional[Path], Optional[Path]]:
    """Use a .desktop file shipped inside the archive: (name, executable, icon)."""
    for desk in sorted(root.rglob("*.desktop"))[:20]:
        entry = _read_desktop(desk)
        if entry.get("type", "Application") != "Application" or not entry.get("exec"):
            continue
        try:
            prog = shlex.split(entry["exec"])[0]
        except (ValueError, IndexError):
            continue
        exe = None
        for cand in (desk.parent / prog, root / prog, *root.rglob(Path(prog).name)):
            try:
                if cand.is_file() and archive.is_executable_file(cand) and \
                        cand.resolve().is_relative_to(root.resolve()):
                    exe = cand
                    break
            except (OSError, ValueError):
                continue
        icon = None
        icon_name = entry.get("icon", "")
        if icon_name:
            if "/" in icon_name:
                c = root / icon_name.lstrip("/")
                icon = c if c.is_file() else None
            if icon is None:
                for ext in (".svg", ".png", ".xpm"):
                    hits = sorted(root.rglob(Path(icon_name).name + ext), key=lambda p: -p.stat().st_size)
                    if hits:
                        icon = hits[0]
                        break
        if exe:
            return entry.get("name"), exe, icon
    return None, None, None


def _install_archive(path: Path, rec: dict, log: LogCb, progress) -> None:
    paths.apps_dir().mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".interstellar-", dir=paths.apps_dir()))
    try:
        log("Extracting…")
        archive.extract(path, staging, progress)
        root = archive.single_root(staging)
        exes = find_executables(root)
        elves = [e for e in exes if _is_elf(e)]

        # A tarball that just wraps an AppImage: install the AppImage itself.
        inner = sorted(p for p in root.rglob("*") if p.name.lower().endswith(".appimage")
                       and p.is_file() and not p.is_symlink())
        if inner and not elves:
            log(f"Found {inner[0].name} inside the archive")
            _install_appimage(inner[0], rec, log, progress)
            return

        name, desk_exe, desk_icon = _desktop_hints(root, rec["slug"])
        scripts = [root / s for s in INSTALL_SCRIPTS if (root / s).is_file()]
        is_source = any((root / m).exists() for m in SOURCE_MARKERS)
        if scripts and not elves and not desk_exe:
            keep = paths.download_dir() / f"{rec['slug']}-installer"
            shutil.rmtree(keep, ignore_errors=True)
            keep.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(root), str(keep))
            raise NeedsScript(keep / scripts[0].name)
        if is_source and not elves and not desk_exe:
            raise InstallError(
                "This archive contains source code, not a ready-to-run app, so it can't be "
                "installed automatically. Use “Download Only” and follow the project's build "
                "instructions (usually in README).")
        dest = paths.apps_dir() / rec["slug"]
        if dest.exists():
            log(f"Replacing previous version in {dest}")
            shutil.rmtree(dest)
        rel_exe = desk_exe.relative_to(root) if desk_exe else None
        rel_icon = desk_icon.relative_to(root) if desk_icon else None
        shutil.move(str(root), str(dest))
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    log(f"Installed files to {dest}")
    rec["files"].append(str(dest))
    if name and rec["name"] == guess_app_name(path.name):
        rec["name"] = name
    main = dest / rel_exe if rel_exe else pick_main_executable(dest, rec["slug"], find_executables(dest))
    if main is None:
        log("No program to launch was found inside; the files are available in the folder above.")
        return
    log(f"Main program: {main.relative_to(dest)}")
    icon_src = dest / rel_icon if rel_icon else _find_icon(dest, rec["slug"])
    icon = _install_icon(icon_src, rec["slug"]) if icon_src else None
    if icon:
        rec["files"].append(icon)
    terminal = not _looks_graphical(main)
    args = []
    if (main.parent / "chrome-sandbox").exists() and _userns_restricted():
        args.append("--no-sandbox")
        log("Electron app on a system that restricts its sandbox: launching with --no-sandbox")
    desktop = write_desktop_entry(rec["slug"], rec["name"], main, icon, terminal=terminal, args=args)
    link = _link_bin(rec["slug"], main, log, args)
    rec["files"] += [str(desktop)] + ([str(link)] if link else [])
    rec["exec"] = str(main)
    rec["desktop_id"] = desktop.name
    rec["terminal"] = terminal


def _looks_graphical(exe: Path) -> bool:
    """Heuristic: does the binary link to a GUI toolkit?"""
    if not _is_elf(exe):
        return True
    try:
        data = exe.read_bytes()[: 32 * 1024 * 1024]
    except OSError:
        return True
    return any(k in data for k in (b"libgtk", b"libQt", b"libX11", b"libwayland-client",
                                   b"libSDL", b"libGL", b"electron", b"libEGL"))


def _desktop_from_list(files: list[str]) -> Optional[str]:
    for f in files:
        if f.startswith("/usr/share/applications/") and f.endswith(".desktop"):
            return os.path.basename(f)
    return None


def _install_deb(path: Path, rec: dict, log: LogCb, progress) -> None:
    pkg = None
    if shutil.which("dpkg-deb"):
        pkg = subprocess.run(["dpkg-deb", "-f", str(path), "Package"], capture_output=True,
                             text=True).stdout.strip() or None
    if shutil.which("apt-get"):
        run(privileged(["env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "install", "-y",
                        "-o", "DPkg::Lock::Timeout=120", str(path)]), log)
    elif shutil.which("dpkg"):
        run(privileged(["dpkg", "-i", str(path)]), log)
    else:
        raise InstallError(".deb packages need a Debian/Ubuntu based system. "
                           "Look for an AppImage or tar.gz download instead.")
    rec["package"] = pkg
    if pkg and shutil.which("dpkg"):
        files = subprocess.run(["dpkg", "-L", pkg], capture_output=True, text=True).stdout.split()
        rec["desktop_id"] = _desktop_from_list(files)


def _install_rpm(path: Path, rec: dict, log: LogCb, progress) -> None:
    pkg = None
    if shutil.which("rpm"):
        pkg = subprocess.run(["rpm", "-qp", "--qf", "%{NAME}", str(path)], capture_output=True,
                             text=True).stdout.strip() or None
    if shutil.which("dnf"):
        run(privileged(["dnf", "install", "-y", str(path)]), log)
    elif shutil.which("zypper"):
        run(privileged(["zypper", "--non-interactive", "install", "--allow-unsigned-rpm",
                        str(path)]), log)
    elif shutil.which("rpm"):
        run(privileged(["rpm", "-i", str(path)]), log)
    else:
        raise InstallError(".rpm packages need Fedora/openSUSE/RHEL. "
                           "Look for an AppImage or tar.gz download instead.")
    rec["package"] = pkg
    if pkg:
        files = subprocess.run(["rpm", "-ql", pkg], capture_output=True, text=True).stdout.split()
        rec["desktop_id"] = _desktop_from_list(files)


def _install_pacman(path: Path, rec: dict, log: LogCb, progress) -> None:
    if not shutil.which("pacman"):
        raise InstallError("This package is for Arch Linux (pacman).")
    out = subprocess.run(["pacman", "-Qip", str(path)], capture_output=True, text=True).stdout
    m = re.search(r"^Name\s*:\s*(\S+)", out, re.M)
    run(privileged(["pacman", "-U", "--noconfirm", str(path)]), log)
    rec["package"] = m.group(1) if m else None


def _flatpak_apps() -> set[str]:
    out = subprocess.run(["flatpak", "list", "--app", "--columns=application"],
                         capture_output=True, text=True).stdout
    return set(out.split())


def _install_flatpak(path: Path, rec: dict, log: LogCb, progress) -> None:
    if not shutil.which("flatpak"):
        raise InstallError("Flatpak is not installed (e.g. 'sudo apt install flatpak').")
    before = _flatpak_apps()
    flag = "--from" if path.name.lower().endswith(".flatpakref") else "--bundle"
    run(["flatpak", "install", "--user", "-y", "--noninteractive", flag, str(path)], log)
    new = sorted(_flatpak_apps() - before)
    rec["package"] = new[0] if new else None
    if rec["package"]:
        rec["desktop_id"] = rec["package"] + ".desktop"


def _install_snap(path: Path, rec: dict, log: LogCb, progress) -> None:
    if not shutil.which("snap"):
        raise InstallError("Snap is not installed on this system.")
    run(privileged(["snap", "install", "--dangerous", str(path)]), log)
    rec["package"] = path.name.split("_")[0]


# --------------------------------------------------------------------------- scripts

TERMINALS = (
    ("x-terminal-emulator", ["-e"]), ("gnome-terminal", ["--"]), ("konsole", ["-e"]),
    ("xfce4-terminal", ["-x"]), ("kgx", ["--"]), ("ptyxis", ["--"]), ("kitty", []),
    ("alacritty", ["-e"]), ("foot", []), ("tilix", ["-e"]), ("xterm", ["-e"]),
)


def find_terminal() -> Optional[list[str]]:
    for prog, flag in TERMINALS:
        if shutil.which(prog):
            return [prog] + flag
    return None


def run_script_in_terminal(path: Path) -> None:
    """Installer scripts are often interactive, so run them in a visible terminal."""
    path.chmod(path.stat().st_mode | 0o700)
    term = find_terminal()
    shell_cmd = (f"cd {shlex.quote(str(path.parent))} && "
                 f"{'bash ' if path.suffix == '.sh' else ''}{shlex.quote(str(path))}; "
                 "echo; read -r -p 'Finished. Press Enter to close…' _")
    if term is None:
        raise InstallError("No terminal program found to run the installer script in.")
    subprocess.Popen(term + ["bash", "-c", shell_cmd], start_new_session=True)


# --------------------------------------------------------------------------- uninstall / launch


def uninstall(rec: dict, log: LogCb) -> None:
    kind, pkg = rec.get("kind"), rec.get("package")
    if kind == "deb" and pkg:
        if shutil.which("apt-get"):
            run(privileged(["apt-get", "remove", "-y", pkg]), log)
        else:
            run(privileged(["dpkg", "-r", pkg]), log)
    elif kind == "rpm" and pkg:
        if shutil.which("dnf"):
            run(privileged(["dnf", "remove", "-y", pkg]), log)
        elif shutil.which("zypper"):
            run(privileged(["zypper", "--non-interactive", "remove", pkg]), log)
        else:
            run(privileged(["rpm", "-e", pkg]), log)
    elif kind == "pacman" and pkg:
        run(privileged(["pacman", "-R", "--noconfirm", pkg]), log)
    elif kind == "flatpak" and pkg:
        run(["flatpak", "uninstall", "--user", "-y", "--noninteractive", pkg], log)
    elif kind == "snap" and pkg:
        run(privileged(["snap", "remove", pkg]), log)
    elif kind == "source":
        from interstellar import builder
        cmd = builder.uninstall_commands(rec)
        if cmd and shutil.which(cmd[0], path=builder.build_env()["PATH"]):
            log("$ " + " ".join(cmd))
            subprocess.run(cmd, env=builder.build_env(), stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, check=False)
    dir_roots = [r.resolve() for r in (paths.apps_dir(), paths.appimage_dir())]
    for f in rec.get("files", []):
        p = Path(f)
        if not (p.exists() or p.is_symlink()):
            continue
        if not _managed(p):
            log(f"Skipping {p} (outside Interstellar's folders)")
            continue
        if p.is_dir() and not p.is_symlink():
            if not any(r in p.resolve().parents for r in dir_roots):
                log(f"Skipping folder {p}")
                continue
            shutil.rmtree(p)
        else:
            p.unlink()
        log(f"Removed {p}")
    _refresh_desktop_db()
    save_registry([r for r in load_registry() if r.get("id") != rec.get("id")])
    log(f"✔ {rec.get('name')} uninstalled")


def launch(rec: dict) -> None:
    exe = rec.get("exec")
    desktop_id = rec.get("desktop_id")
    if desktop_id and shutil.which("gtk-launch"):
        subprocess.Popen(["gtk-launch", desktop_id], start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return
    if rec.get("kind") == "flatpak" and rec.get("package"):
        subprocess.Popen(["flatpak", "run", rec["package"]], start_new_session=True)
        return
    if exe and Path(exe).exists():
        if rec.get("terminal"):
            term = find_terminal()
            if term:
                subprocess.Popen(term + [exe], start_new_session=True)
                return
        subprocess.Popen([exe], cwd=str(Path(exe).parent), start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return
    raise InstallError("Nothing to launch for this app")
