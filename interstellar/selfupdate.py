"""Updating and uninstalling Interstellar itself."""

from __future__ import annotations

import os
import re
import shutil
import sys
import subprocess
import tempfile
from pathlib import Path
from typing import Callable, Optional

from interstellar import __version__, archive, installer, integration, net

REPO = ("yeeboein", "interstellar")
BRANCH = "main"
LogCb = Callable[[str], None]


class SelfUpdateError(Exception):
    pass


def package_dir() -> Path:
    return Path(__file__).resolve().parent


def install_root() -> Optional[Path]:
    """<prefix>/lib/interstellar when installed with install.sh, else None."""
    lib = package_dir().parent
    return lib if (lib / "interstellar-launcher").exists() else None


def source_checkout() -> Optional[Path]:
    repo = package_dir().parent
    return repo if (repo / ".git").exists() and (repo / "install.sh").exists() else None


def prefix() -> Optional[Path]:
    root = install_root()
    return root.parent.parent if root else None


def is_system_install() -> bool:
    root = install_root()
    return bool(root) and not os.access(root, os.W_OK)


def installed_commit() -> str:
    root = install_root() or source_checkout()
    if root is None:
        return ""
    f = root / ".commit"
    if f.is_file():
        return f.read_text().strip()
    if (root / ".git").exists() and shutil.which("git"):
        out = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True,
                             text=True)
        return out.stdout.strip()
    return ""


def latest_commit() -> dict:
    data = net.fetch_json(f"https://api.github.com/repos/{REPO[0]}/{REPO[1]}/commits/{BRANCH}")
    commit = data.get("commit", {})
    return {"sha": data.get("sha", ""),
            "message": (commit.get("message") or "").splitlines()[0] if commit else "",
            "date": (commit.get("committer", {}) or {}).get("date", "")[:10]}


def check() -> Optional[dict]:
    """Return info about a newer version, or None if up to date."""
    latest = latest_commit()
    current = installed_commit()
    if not latest["sha"] or latest["sha"] == current:
        return None
    if not current:
        # Unknown local version (e.g. installed from a zip): compare version numbers instead.
        try:
            remote_init = net.fetch_text(
                f"https://raw.githubusercontent.com/{REPO[0]}/{REPO[1]}/{latest['sha']}/interstellar/__init__.py")[1]
        except net.NetError:
            return latest
        m = re.search(r'__version__\s*=\s*"([^"]+)"', remote_init)
        if m and m.group(1) == __version__:
            return None
    return latest


def apply(log: LogCb, sha: Optional[str] = None) -> str:
    """Download the newest Interstellar and replace the installed copy. Returns the new sha."""
    checkout = source_checkout()
    if checkout and not install_root():
        log("Running from a git checkout: pulling the latest changes")
        installer.run(["git", "-C", str(checkout), "pull", "--ff-only"], log)
        return installed_commit()
    root = install_root()
    if root is None:
        raise SelfUpdateError("Interstellar wasn't installed with install.sh, so it can't update "
                              "itself. Download the latest version from GitHub instead.")
    if is_system_install():
        raise SelfUpdateError("Interstellar is installed for all users. Update it with:\n"
                              "git pull && sudo ./install.sh --system")
    sha = sha or latest_commit()["sha"]
    url = f"https://codeload.github.com/{REPO[0]}/{REPO[1]}/tar.gz/{sha}"
    with tempfile.TemporaryDirectory() as tmp:
        tmpd = Path(tmp)
        log(f"Downloading Interstellar ({sha[:7]})…")
        tarball = net.download(url, tmpd / "dl", filename="interstellar.tar.gz")
        src = archive.single_root(archive.extract(tarball, tmpd / "src"))
        if not (src / "interstellar" / "__init__.py").is_file():
            raise SelfUpdateError("The downloaded update doesn't look like Interstellar")
        new_pkg, old_pkg = root / "interstellar.new", root / "interstellar.old"
        shutil.rmtree(new_pkg, ignore_errors=True)
        shutil.rmtree(old_pkg, ignore_errors=True)
        shutil.copytree(src / "interstellar", new_pkg,
                        ignore=shutil.ignore_patterns("__pycache__"))
        os.replace(root / "interstellar", old_pkg)
        os.replace(new_pkg, root / "interstellar")
        shutil.rmtree(old_pkg, ignore_errors=True)
        for name, target in (("bin/interstellar", "interstellar-launcher"),
                             ("uninstall.sh", "uninstall.sh")):
            if (src / name).is_file():
                shutil.copyfile(src / name, root / target)
                (root / target).chmod(0o755)
        if (src / "data").is_dir():
            shutil.rmtree(root / "data", ignore_errors=True)
            shutil.copytree(src / "data", root / "data")
            _install_desktop_files(root / "data", prefix(), log)
    (root / ".commit").write_text(sha + "\n")
    integration.install(launcher_path(), log)
    log("✔ Interstellar updated – restart it to use the new version")
    return sha


def _install_desktop_files(data: Path, pfx: Optional[Path], log: LogCb) -> None:
    if pfx is None:
        return
    apps = pfx / "share" / "applications"
    apps.mkdir(parents=True, exist_ok=True)
    if (data / "interstellar.desktop").is_file():
        shutil.copyfile(data / "interstellar.desktop", apps / "io.github.yeeboein.interstellar.desktop")
    integration.install_icons(data, pfx / "share" / "icons" / "hicolor")


def launcher_path() -> str:
    root = install_root()
    if root:
        pfx_bin = prefix() / "bin" / "interstellar"
        return str(pfx_bin if pfx_bin.exists() else root / "interstellar-launcher")
    return str(package_dir().parent / "bin" / "interstellar")


def restart() -> None:
    launcher = launcher_path()
    os.execv(sys.executable, [sys.executable, launcher])


def uninstall_self(log: LogCb, remove_apps: bool) -> None:
    """Remove Interstellar (and optionally every app it installed)."""
    if remove_apps:
        for rec in installer.load_registry():
            try:
                installer.uninstall(rec, log)
            except installer.InstallError as e:
                log(f"Could not remove {rec.get('name')}: {e}")
    integration.remove(log)
    root = install_root()
    if root is None:
        log("Interstellar is running from its source folder; removed menu integrations. "
            "Delete the folder to remove it completely.")
        return
    script = root / "uninstall.sh"
    cmd = ["bash", str(script)]
    if is_system_install():
        cmd = installer.privileged(cmd + ["--system"])
    if not script.is_file():
        raise SelfUpdateError("uninstall.sh is missing; remove ~/.local/lib/interstellar manually")
    # Copy the script out first: it deletes the folder it lives in.
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "uninstall.sh"
        shutil.copyfile(script, copy)
        cmd[cmd.index(str(script))] = str(copy)
        env_prefix = str(prefix())
        installer.run(cmd + ["--prefix", env_prefix], log)
    log("✔ Interstellar has been uninstalled")
