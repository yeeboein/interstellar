"""Networking: downloads with progress, GitHub releases, and link discovery on web pages."""

from __future__ import annotations

import json
import os
import platform
import re
import threading
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Callable, Optional

from interstellar import __version__

USER_AGENT = f"Interstellar/{__version__} (+Linux app installer)"
TIMEOUT = 30


class NetError(Exception):
    pass


class Cancelled(Exception):
    pass


def _request(url: str, accept: Optional[str] = None) -> urllib.request.Request:
    headers = {"User-Agent": USER_AGENT}
    if accept:
        headers["Accept"] = accept
    host = urllib.parse.urlparse(url).hostname or ""
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token and host == "api.github.com":
        headers["Authorization"] = f"Bearer {token}"
    return urllib.request.Request(url, headers=headers)


def normalize_url(text: str) -> str:
    text = text.strip()
    if not text:
        raise NetError("Please enter a URL")
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", text):
        text = "https://" + text
    parsed = urllib.parse.urlparse(text)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise NetError(f"Not a web address: {text}")
    return text


def _filename_from_headers(headers, url: str) -> str:
    cd = headers.get("Content-Disposition", "") if headers else ""
    m = re.search(r"filename\*=(?:UTF-8'')?([^;]+)", cd, re.I) or re.search(
        r'filename="?([^";]+)"?', cd, re.I)
    if m:
        name = urllib.parse.unquote(m.group(1).strip())
    else:
        name = urllib.parse.unquote(Path(urllib.parse.urlparse(url).path).name)
    name = os.path.basename(name.replace("\\", "/")).strip() or "download"
    return re.sub(r"[\x00-\x1f]", "", name)[:200] or "download"


def download(url: str, dest_dir: Path, progress: Optional[Callable[[int, int], None]] = None,
             cancel: Optional[threading.Event] = None, filename: Optional[str] = None) -> Path:
    """Download *url* into *dest_dir*. progress(done_bytes, total_bytes_or_0)."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    try:
        resp = urllib.request.urlopen(_request(url), timeout=TIMEOUT)
    except urllib.error.HTTPError as e:
        raise NetError(f"Server answered {e.code} {e.reason} for {url}") from e
    except (urllib.error.URLError, OSError) as e:
        raise NetError(f"Could not reach {url}: {getattr(e, 'reason', e)}") from e
    with resp:
        name = filename or _filename_from_headers(resp.headers, resp.geturl())
        target = dest_dir / name
        part = target.with_name(target.name + ".part")
        total = int(resp.headers.get("Content-Length") or 0)
        done = 0
        try:
            with open(part, "wb") as fh:
                while True:
                    if cancel is not None and cancel.is_set():
                        raise Cancelled()
                    chunk = resp.read(256 * 1024)
                    if not chunk:
                        break
                    fh.write(chunk)
                    done += len(chunk)
                    if progress:
                        progress(done, total)
        except BaseException:
            part.unlink(missing_ok=True)
            raise
    if total and done < total:
        part.unlink(missing_ok=True)
        raise NetError("Download was interrupted")
    os.replace(part, target)
    return target


def head_info(url: str) -> tuple[str, str, int, str]:
    """Return (final_url, content_type, size, filename) without downloading the body."""
    req = _request(url)
    try:
        resp = urllib.request.urlopen(req, timeout=TIMEOUT)
    except urllib.error.HTTPError as e:
        raise NetError(f"Server answered {e.code} {e.reason}") from e
    except (urllib.error.URLError, OSError) as e:
        raise NetError(f"Could not reach {url}: {getattr(e, 'reason', e)}") from e
    with resp:
        ctype = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        size = int(resp.headers.get("Content-Length") or 0)
        final = resp.geturl()
        return final, ctype, size, _filename_from_headers(resp.headers, final)


def fetch_text(url: str, limit: int = 5 * 1024 * 1024) -> tuple[str, str]:
    """GET a page; returns (final_url, text)."""
    try:
        with urllib.request.urlopen(_request(url), timeout=TIMEOUT) as resp:
            raw = resp.read(limit)
            charset = resp.headers.get_content_charset() or "utf-8"
            return resp.geturl(), raw.decode(charset, errors="replace")
    except urllib.error.HTTPError as e:
        raise NetError(f"Server answered {e.code} {e.reason}") from e
    except (urllib.error.URLError, OSError) as e:
        raise NetError(f"Could not reach {url}: {getattr(e, 'reason', e)}") from e


def fetch_json(url: str):
    try:
        with urllib.request.urlopen(_request(url, "application/vnd.github+json"),
                                    timeout=TIMEOUT) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise NetError("Not found (is the repository name right, and is it public?)") from e
        if e.code == 403:
            raise NetError("GitHub rate limit reached. Try again later or set GITHUB_TOKEN.") from e
        raise NetError(f"GitHub answered {e.code} {e.reason}") from e
    except (urllib.error.URLError, OSError) as e:
        raise NetError(f"Could not reach GitHub: {getattr(e, 'reason', e)}") from e


# --------------------------------------------------------------------------- assets


INSTALLABLE_EXT = (
    ".appimage", ".deb", ".rpm", ".flatpakref", ".flatpak", ".snap",
    ".tar.gz", ".tgz", ".tar.xz", ".txz", ".tar.bz2", ".tbz2", ".tar.zst", ".zip", ".gz.tar",
    ".run", ".sh", ".bin", ".pkg.tar.zst",
)
JUNK_PATTERNS = re.compile(
    r"(\.(sha\d*|sha256sum|md5|asc|sig|sum|txt|json|yml|yaml|blockmap|sbom|pem|minisig|zsync)$)"
    r"|sha256sums|checksums", re.I)
FOREIGN_OS = re.compile(
    r"(\.(exe|msi|msix|dmg|pkg|apk|ipa|nupkg)$)|windows|win32|win64|[-_.]win[-_.]|darwin|macos|"
    r"[-_.]mac[-_.]|osx|android|[-_.]ios[-_.]|freebsd|openbsd|netbsd|solaris|illumos", re.I)

ARCH_ALIASES = {
    "x86_64": ("x86_64", "amd64", "x64", "x86-64", "linux64"),
    "aarch64": ("aarch64", "arm64", "armv8"),
    "armv7l": ("armv7", "armhf", "arm32", "armv7l"),
    "i686": ("i386", "i686", "x86", "386", "linux32"),
}


def machine_arch() -> str:
    m = platform.machine().lower()
    return {"amd64": "x86_64", "arm64": "aarch64"}.get(m, m)


def distro_family() -> str:
    """'debian', 'fedora', 'suse', 'arch' or 'other' based on /etc/os-release."""
    try:
        text = Path("/etc/os-release").read_text().lower()
    except OSError:
        return "other"
    ids = " ".join(re.findall(r'^(?:id|id_like)="?([^"\n]+)', text, re.M))
    for fam, keys in (("debian", ("debian", "ubuntu")), ("fedora", ("fedora", "rhel", "centos")),
                      ("suse", ("suse",)), ("arch", ("arch",))):
        if any(k in ids for k in keys):
            return fam
    return "other"


def asset_kind(name: str) -> str:
    n = name.lower()
    if n.endswith(".appimage"):
        return "AppImage"
    if n.endswith(".deb"):
        return "Debian package"
    if n.endswith(".rpm"):
        return "RPM package"
    if n.endswith((".flatpakref", ".flatpak")):
        return "Flatpak"
    if n.endswith(".snap"):
        return "Snap"
    if n.endswith((".run", ".sh", ".bin")):
        return "Installer script"
    if n.endswith(".zip"):
        return "Zip archive"
    if n.endswith((".tar.gz", ".tgz", ".gz.tar", ".tar.xz", ".txz", ".tar.bz2", ".tbz2",
                   ".tar.zst", ".tar")):
        return "Tar archive"
    return "File"


def score_asset(name: str, arch: Optional[str] = None, family: Optional[str] = None) -> int:
    """Higher is better; negative means 'probably not for this computer'."""
    arch = arch or machine_arch()
    family = family or distro_family()
    n = name.lower()
    if JUNK_PATTERNS.search(n):
        return -100
    if FOREIGN_OS.search(n):
        return -50
    kind = asset_kind(name)
    if kind == "File":
        return -20
    score = 0
    mine = ARCH_ALIASES.get(arch, (arch,))
    others = [a for k, v in ARCH_ALIASES.items() if k != arch for a in v]
    if any(a in n for a in mine):
        score += 30
    elif any(re.search(rf"(^|[-_.]){re.escape(a)}([-_.]|$)", n) for a in others):
        score -= 40
    if "linux" in n:
        score += 10
    if "musl" in n:
        score -= 3
    if "debug" in n or "dbg" in n or "symbols" in n:
        score -= 15
    prefs = {
        "debian": {"Debian package": 25, "AppImage": 20, "Flatpak": 12, "Tar archive": 10,
                   "Zip archive": 5, "Snap": 4, "RPM package": -30, "Installer script": 0},
        "fedora": {"RPM package": 25, "AppImage": 20, "Flatpak": 12, "Tar archive": 10,
                   "Zip archive": 5, "Snap": 4, "Debian package": -30, "Installer script": 0},
        "suse": {"RPM package": 22, "AppImage": 20, "Flatpak": 12, "Tar archive": 10,
                 "Zip archive": 5, "Snap": 4, "Debian package": -30, "Installer script": 0},
    }.get(family, {"AppImage": 25, "Flatpak": 15, "Tar archive": 12, "Zip archive": 5,
                   "Snap": 4, "Installer script": 0, "Debian package": -20, "RPM package": -20})
    score += prefs.get(kind, 0)
    if n.endswith(".pkg.tar.zst"):
        score += 25 if family == "arch" else -30
    return score


@dataclass
class Asset:
    name: str
    url: str
    size: int = 0
    score: int = 0
    kind: str = "File"
    recommended: bool = False


@dataclass
class Release:
    tag: str
    name: str
    prerelease: bool
    published: str
    assets: list[Asset] = field(default_factory=list)
    source_url: str = ""

    @property
    def label(self) -> str:
        title = self.name if self.name and self.name != self.tag else ""
        extra = " (pre-release)" if self.prerelease else ""
        return f"{self.tag}{' – ' + title if title else ''}{extra}"


def rank_assets(assets: list[Asset]) -> list[Asset]:
    for a in assets:
        a.score = score_asset(a.name)
        a.kind = asset_kind(a.name)
        a.recommended = False
    assets.sort(key=lambda a: (-a.score, a.name.lower()))
    if assets and assets[0].score > 0:
        assets[0].recommended = True
    return assets


GITHUB_RE = re.compile(
    r"^(?:https?://)?(?:www\.)?github\.com/([A-Za-z0-9-]+)/([A-Za-z0-9._-]+?)(?:\.git)?(?:[/?#].*)?$")
SHORT_RE = re.compile(r"^([A-Za-z0-9-]+)/([A-Za-z0-9._-]+)$")


def parse_github(text: str) -> Optional[tuple[str, str]]:
    text = text.strip().rstrip("/")
    m = GITHUB_RE.match(text) or SHORT_RE.match(text)
    if not m:
        return None
    return m.group(1), m.group(2)


def github_releases(owner: str, repo: str, limit: int = 15) -> list[Release]:
    data = fetch_json(f"https://api.github.com/repos/{owner}/{repo}/releases?per_page={limit}")
    releases = []
    for r in data:
        if r.get("draft"):
            continue
        assets = [Asset(a["name"], a["browser_download_url"], a.get("size", 0))
                  for a in r.get("assets", [])]
        rel = Release(r.get("tag_name", ""), r.get("name") or "", bool(r.get("prerelease")),
                      (r.get("published_at") or "")[:10], rank_assets(assets),
                      r.get("tarball_url") or "")
        releases.append(rel)
    if not releases:
        # No formal releases: fall back to the default branch snapshot.
        info = fetch_json(f"https://api.github.com/repos/{owner}/{repo}")
        branch = info.get("default_branch", "main")
        releases.append(Release(branch, "Latest source code (no releases published)", False, "",
                                [], f"https://api.github.com/repos/{owner}/{repo}/tarball/{branch}"))
    return releases


# --------------------------------------------------------------------------- web pages


class _LinkParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links: list[tuple[str, str]] = []
        self._href: Optional[str] = None
        self._text: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            href = dict(attrs).get("href")
            if href:
                self._href, self._text = href, []

    def handle_data(self, data):
        if self._href is not None:
            self._text.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self._href is not None:
            self.links.append((self._href, " ".join("".join(self._text).split())))
            self._href = None


def looks_installable(url: str) -> bool:
    path = urllib.parse.unquote(urllib.parse.urlparse(url).path).lower()
    return path.endswith(INSTALLABLE_EXT) or "/releases/download/" in path


def find_download_links(page_url: str, html: str) -> list[Asset]:
    parser = _LinkParser()
    try:
        parser.feed(html)
    except Exception:  # malformed HTML: keep what we have
        pass
    seen, assets = set(), []
    for href, _text in parser.links:
        url = urllib.parse.urljoin(page_url, href)
        if not url.startswith(("http://", "https://")) or url in seen:
            continue
        if not looks_installable(url):
            continue
        seen.add(url)
        name = urllib.parse.unquote(Path(urllib.parse.urlparse(url).path).name) or url
        assets.append(Asset(name, url))
    return rank_assets(assets)
