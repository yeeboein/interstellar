"""Desktop integration: 'Install with Interstellar' in file-manager right-click menus.

Covers GNOME Files/Nautilus (python extension + Scripts menu), Nemo, Caja, Dolphin (KDE 5 & 6),
Thunar, and – for every other file manager – an "Install with Interstellar" entry in "Open With".
Everything is per-user and removed again by ``remove()``.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Callable

from interstellar import paths

LogCb = Callable[[str], None]
LABEL = "Install with Interstellar"
TAG = "interstellar-install"

MIME_TYPES = [
    "application/x-compressed-tar", "application/x-tar", "application/gzip", "application/x-gzip",
    "application/x-xz-compressed-tar", "application/x-bzip-compressed-tar",
    "application/x-bzip2-compressed-tar", "application/x-zstd-compressed-tar", "application/zip",
    "application/vnd.appimage", "application/x-iso9660-appimage",
    "application/vnd.debian.binary-package", "application/x-deb", "application/x-rpm",
    "application/x-redhat-package-manager", "application/vnd.flatpak.ref",
    "application/vnd.flatpak", "application/vnd.snap", "application/x-shellscript",
]
EXTENSIONS = ["tar.gz", "tgz", "gz", "tar.xz", "txz", "xz", "tar.bz2", "tbz2", "bz2", "tar.zst",
              "zst", "tar", "zip", "AppImage", "appimage", "deb", "rpm", "flatpakref", "flatpak",
              "snap", "run"]


def _home() -> Path:
    return Path.home()


def _config() -> Path:
    v = os.environ.get("XDG_CONFIG_HOME")
    return Path(v) if v and os.path.isabs(v) else _home() / ".config"


def _targets() -> dict[str, Path]:
    d = paths.data_home()
    return {
        "openwith": paths.desktop_dir() / "io.github.yeeboein.interstellar.install.desktop",
        "nautilus_ext": d / "nautilus-python" / "extensions" / "interstellar_install.py",
        "nautilus_script": d / "nautilus" / "scripts" / LABEL,
        "nemo": d / "nemo" / "actions" / "interstellar-install.nemo_action",
        "caja": d / "file-manager" / "actions" / "interstellar-install.desktop",
        "dolphin6": d / "kio" / "servicemenus" / "interstellar-install.desktop",
        "dolphin5": d / "kservices5" / "ServiceMenus" / "interstellar-install.desktop",
    }


def _q(path: str) -> str:
    """Quote for Exec= lines."""
    return '"' + path.replace("\\", "\\\\").replace('"', '\\"').replace("$", "\\$").replace("`", "\\`") + '"'


NAUTILUS_EXT = '''# Adds "Install with Interstellar" to the GNOME Files (Nautilus) right-click menu.
import subprocess

import gi

for _v in ("4.1", "4.0", "3.0"):
    try:
        gi.require_version("Nautilus", _v)
        break
    except ValueError:
        continue
from gi.repository import GObject, Nautilus  # noqa: E402

LAUNCHER = @LAUNCHER@
SUFFIXES = @SUFFIXES@


class InterstellarInstallMenu(GObject.GObject, Nautilus.MenuProvider):
    def get_file_items(self, *args):
        files = args[-1]
        if len(files) != 1:
            return []
        f = files[0]
        if f.get_uri_scheme() != "file" or f.is_directory():
            return []
        if not f.get_name().lower().endswith(SUFFIXES):
            return []
        item = Nautilus.MenuItem(name="Interstellar::Install", label="Install with Interstellar",
                                 tip="Install this app with Interstellar")
        item.connect("activate", self._run, f.get_location().get_path())
        return [item]

    def _run(self, _item, path):
        subprocess.Popen(["/usr/bin/python3", LAUNCHER, "--install", path], start_new_session=True)
'''


def _write(path: Path, text: str, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(mode)


def install(launcher: str, log: LogCb = lambda _m: None) -> None:
    t = _targets()
    exec_line = f"{_q(launcher)} --install %f"
    mimes = ";".join(MIME_TYPES) + ";"

    _write(t["openwith"], "\n".join([
        "[Desktop Entry]", "Type=Application", f"Name={LABEL}",
        "Comment=Install this app with Interstellar", f"Exec={exec_line}", "Icon=interstellar",
        "Terminal=false", "NoDisplay=true", f"MimeType={mimes}", "X-Interstellar=true", ""]))

    suffixes = tuple("." + e.lower() for e in EXTENSIONS)
    _write(t["nautilus_ext"], NAUTILUS_EXT.replace("@LAUNCHER@", repr(launcher))
           .replace("@SUFFIXES@", repr(suffixes)))
    _write(t["nautilus_script"], "#!/bin/sh\n# Nautilus Scripts menu entry\n"
           f'for f in "$@"; do exec {_shq(launcher)} --install "$f"; done\n', 0o755)

    _write(t["nemo"], "\n".join([
        "[Nemo Action]", f"Name={LABEL}", "Comment=Install this app with Interstellar",
        f"Exec={_q(launcher)} --install %F", "Icon-Name=interstellar", "Selection=s",
        "Extensions=" + ";".join(EXTENSIONS) + ";", "Quote=double", ""]))

    _write(t["caja"], "\n".join([
        "[Desktop Entry]", "Type=Action", f"Name={LABEL}", "Icon=interstellar", "Profiles=main;",
        "", "[X-Action-Profile main]", f"Exec={_q(launcher)} --install %f", f"MimeTypes={mimes}",
        "SelectionCount==1", ""]))

    service = "\n".join([
        "[Desktop Entry]", "Type=Service", "X-KDE-ServiceTypes=KonqPopupMenu/Plugin",
        f"MimeType={mimes}", "Actions=interstellarInstall;", "X-KDE-Priority=TopLevel", "",
        "[Desktop Action interstellarInstall]", f"Name={LABEL}", "Icon=interstellar",
        f"Exec={exec_line}", ""])
    _write(t["dolphin6"], service, 0o755)  # KDE 6 requires service menus to be executable
    _write(t["dolphin5"], service, 0o755)

    _thunar_add(launcher)
    _refresh()
    log("Added “Install with Interstellar” to file manager right-click menus")


def _shq(s: str) -> str:
    return "'" + s.replace("'", "'\\''") + "'"


def _thunar_file() -> Path:
    return _config() / "Thunar" / "uca.xml"


def _thunar_add(launcher: str) -> None:
    f = _thunar_file()
    if not f.parent.is_dir():
        return  # Thunar never ran for this user
    try:
        tree = ET.parse(f) if f.exists() else ET.ElementTree(ET.Element("actions"))
    except ET.ParseError:
        return  # don't touch a file we can't understand
    root = tree.getroot()
    for action in root.findall("action"):
        if (action.findtext("unique-id") or "") == TAG:
            root.remove(action)
    a = ET.SubElement(root, "action")
    for key, val in (("icon", "interstellar"), ("name", LABEL), ("submenu", ""),
                     ("unique-id", TAG), ("command", f"{_shq(launcher)} --install %f"),
                     ("description", "Install this app with Interstellar"), ("range", "1"),
                     ("patterns", ";".join("*." + e for e in EXTENSIONS))):
        ET.SubElement(a, key).text = val
    ET.SubElement(a, "other-files")
    ET.SubElement(a, "text-files")
    if f.exists():
        shutil.copyfile(f, f.with_suffix(".xml.interstellar-backup"))
    tree.write(f, encoding="UTF-8", xml_declaration=True)


def _thunar_remove() -> None:
    f = _thunar_file()
    if not f.is_file():
        return
    try:
        tree = ET.parse(f)
    except ET.ParseError:
        return
    root, changed = tree.getroot(), False
    for action in root.findall("action"):
        if (action.findtext("unique-id") or "") == TAG:
            root.remove(action)
            changed = True
    if changed:
        tree.write(f, encoding="UTF-8", xml_declaration=True)


def remove(log: LogCb = lambda _m: None) -> None:
    for p in _targets().values():
        if p.exists() or p.is_symlink():
            p.unlink()
    _thunar_remove()
    _refresh()
    log("Removed file manager integrations")


def is_installed() -> bool:
    return _targets()["openwith"].exists()


def _refresh() -> None:
    if shutil.which("update-desktop-database"):
        subprocess.run(["update-desktop-database", str(paths.desktop_dir())],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)


def install_icons(data_dir: Path, hicolor: Path) -> None:
    """Copy the app icon (SVG + PNG sizes) into an icon theme folder."""
    svg = data_dir / "interstellar.svg"
    if svg.is_file():
        (hicolor / "scalable" / "apps").mkdir(parents=True, exist_ok=True)
        shutil.copyfile(svg, hicolor / "scalable" / "apps" / "interstellar.svg")
    icons = data_dir / "icons"
    if icons.is_dir():
        for png in icons.glob("*/interstellar.png"):
            size = png.parent.name
            (hicolor / size / "apps").mkdir(parents=True, exist_ok=True)
            shutil.copyfile(png, hicolor / size / "apps" / "interstellar.png")
    if shutil.which("gtk-update-icon-cache"):
        subprocess.run(["gtk-update-icon-cache", "-q", "-t", str(hicolor)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
