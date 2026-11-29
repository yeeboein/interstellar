"""Checking installed apps for newer GitHub releases."""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from typing import Optional

from interstellar import installer, net, paths


@dataclass
class Update:
    record_id: str
    name: str
    current: str
    latest: str
    asset: net.Asset
    source: str


def version_key(tag: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", tag or "")[:6])


def is_newer(latest: str, current: str) -> bool:
    if not latest or latest == current:
        return False
    a, b = version_key(latest), version_key(current)
    if a and b:
        return a > b
    return True  # tags without numbers (e.g. "stable"): different means new


def pick_asset(assets: list[net.Asset], rec: dict) -> Optional[net.Asset]:
    """Prefer the same kind of file the app was installed from (AppImage stays AppImage)."""
    usable = [a for a in assets if a.score > 0]
    old_kind = installer.kind_from_name(rec.get("file", ""))
    same = [a for a in usable if installer.kind_from_name(a.name) == old_kind]
    pool = same or usable
    return pool[0] if pool else None


def check_record(rec: dict) -> Optional[Update]:
    repo = net.parse_github(rec.get("source") or "")
    if not repo or "github.com" not in (rec.get("source") or ""):
        return None
    releases = net.github_releases(*repo, limit=10)
    built = rec.get("kind") == "source"
    latest = next((r for r in releases if not r.prerelease and (r.assets or built)
                   and r.tag != "HEAD"), None)
    if latest is None or not is_newer(latest.tag, rec.get("version", "")):
        return None
    if not latest.loaded:
        net.load_release_assets(*repo, latest)
    asset = None if built else pick_asset(latest.assets, rec)
    if asset is None and built and latest.source_url:
        asset = net.Asset(f"Source code ({latest.tag}).tar.gz", latest.source_url, 0, -10, "Tar archive")
    if asset is None:
        return None
    return Update(rec["id"], rec.get("name", ""), rec.get("version", ""), latest.tag, asset,
                  rec["source"])


def updatable(records: list[dict]) -> list[dict]:
    return [r for r in records if "github.com" in (r.get("source") or "")]


def check_all(records: list[dict], log=lambda _m: None) -> list[Update]:
    found = []
    for rec in updatable(records):
        try:
            upd = check_record(rec)
        except net.NetError as e:
            log(f"Could not check {rec.get('name')}: {e}")
            if "rate limit" in str(e):
                break
            continue
        if upd:
            found.append(upd)
    _save_state({"last_check": time.time()})
    return found


# ------------------------------------------------------------------ small persistent settings


def _state_file():
    return paths.app_data_dir() / "state.json"


def load_state() -> dict:
    try:
        data = json.loads(_state_file().read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_state(update: dict) -> None:
    state = load_state()
    state.update(update)
    f = _state_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    f.touch(mode=0o600, exist_ok=True)
    f.chmod(0o600)  # may contain a GitHub token
    f.write_text(json.dumps(state, indent=2))


def save_state(**kw) -> None:
    _save_state(kw)


def due(key: str, hours: float) -> bool:
    return time.time() - float(load_state().get(key, 0) or 0) > hours * 3600
