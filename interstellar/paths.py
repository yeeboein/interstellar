"""XDG-aware locations used by Interstellar (all per-user, no root needed)."""

import os
from pathlib import Path


def _xdg(var: str, default: str) -> Path:
    value = os.environ.get(var)
    return Path(value) if value and os.path.isabs(value) else Path.home() / default


def data_home() -> Path:
    return _xdg("XDG_DATA_HOME", ".local/share")


def cache_home() -> Path:
    return _xdg("XDG_CACHE_HOME", ".cache")


def app_data_dir() -> Path:
    return data_home() / "interstellar"


def registry_file() -> Path:
    return app_data_dir() / "installed.json"


def download_dir() -> Path:
    return cache_home() / "interstellar" / "downloads"


def apps_dir() -> Path:
    """Where extracted tarball apps live."""
    return Path.home() / ".local" / "opt"


def appimage_dir() -> Path:
    return Path.home() / "Applications"


def bin_dir() -> Path:
    return Path.home() / ".local" / "bin"


def desktop_dir() -> Path:
    return data_home() / "applications"


def icon_dir() -> Path:
    return data_home() / "icons" / "hicolor" / "256x256" / "apps"


def user_downloads() -> Path:
    for candidate in ("Downloads", "downloads"):
        p = Path.home() / candidate
        if p.is_dir():
            return p
    return Path.home()
