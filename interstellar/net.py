"""Networking: downloads with progress, GitHub releases, and link discovery on web pages."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import threading
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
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


class RateLimited(NetError):
    pass


class ChecksumMismatch(NetError):
    pass


def _request(url: str, accept: Optional[str] = None) -> urllib.request.Request:
    headers = {"User-Agent": USER_AGENT}
    if accept:
        headers["Accept"] = accept
    host = urllib.parse.urlparse(url).hostname or ""
    token = github_token()
    if token and host == "api.github.com":
        headers["Authorization"] = f"Bearer {token}"
    return urllib.request.Request(url, headers=headers)


def github_token() -> str:
    """Token from the environment, or the one saved in Settings."""
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        return token.strip()
    try:
        from interstellar import paths
        data = json.loads((paths.app_data_dir() / "state.json").read_text())
        return str(data.get("github_token") or "").strip()
    except (OSError, ValueError, AttributeError):
        return ""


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
        if e.code in (403, 429):
            raise RateLimited("GitHub's hourly limit for anonymous lookups was reached. "
                              "Add a free GitHub token in Settings to lift it.") from e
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
    if re.search(r"(^|[-_.])(src|source|sources)([-_.]|$)", n):
        score -= 30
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
    digest: str = ""  # "sha256:<hex>" when GitHub provides one


@dataclass
class Release:
    tag: str
    name: str
    prerelease: bool
    published: str
    assets: list[Asset] = field(default_factory=list)
    source_url: str = ""
    loaded: bool = True  # False: assets still need fetching (web fallback)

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
TAG_RE = re.compile(r"github\.com/[^/]+/[^/]+/releases/tag/([^/?#]+)")
ASSET_RE = re.compile(r"github\.com/[^/]+/[^/]+/releases/download/[^/]+/[^/?#]+")


def parse_github(text: str) -> Optional[tuple[str, str]]:
    text = text.strip().rstrip("/")
    m = GITHUB_RE.match(text) or SHORT_RE.match(text)
    if not m:
        return None
    return m.group(1), m.group(2)


def github_tag_in(text: str) -> Optional[str]:
    m = TAG_RE.search(text)
    return urllib.parse.unquote(m.group(1)) if m else None


def is_github_asset_url(text: str) -> bool:
    return bool(ASSET_RE.search(text))


def _source_url(owner: str, repo: str, ref: str) -> str:
    # codeload is not subject to the API rate limit
    return f"https://codeload.github.com/{owner}/{repo}/tar.gz/{urllib.parse.quote(ref)}"


def github_releases(owner: str, repo: str, limit: int = 15) -> list[Release]:
    """Releases via the API, falling back to github.com's public pages when rate limited."""
    try:
        return _releases_api(owner, repo, limit)
    except NetError as api_error:
        if "Not found" in str(api_error):
            raise
        try:
            return _releases_web(owner, repo, limit)
        except NetError:
            raise api_error


def _releases_api(owner: str, repo: str, limit: int) -> list[Release]:
    data = fetch_json(f"https://api.github.com/repos/{owner}/{repo}/releases?per_page={limit}")
    releases = []
    for r in data:
        if r.get("draft"):
            continue
        assets = [Asset(a["name"], a["browser_download_url"], a.get("size", 0),
                        digest=a.get("digest") or "") for a in r.get("assets", [])]
        tag = r.get("tag_name", "")
        releases.append(Release(tag, r.get("name") or "", bool(r.get("prerelease")),
                                (r.get("published_at") or "")[:10], rank_assets(assets),
                                _source_url(owner, repo, tag)))
    if not releases:
        releases.append(Release("HEAD", "Latest source code (no releases published)", False, "",
                                [], _source_url(owner, repo, "HEAD")))
    return releases


ATOM = "{http://www.w3.org/2005/Atom}"


def parse_releases_atom(xml_text: str) -> list[tuple[str, str, str]]:
    """[(tag, title, date)] from github.com/<o>/<r>/releases.atom."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as e:
        raise NetError("GitHub returned an unexpected page") from e
    out = []
    for entry in root.findall(f"{ATOM}entry"):
        link = entry.find(f"{ATOM}link")
        href = link.get("href", "") if link is not None else ""
        tag = github_tag_in(href)
        if not tag:
            continue
        out.append((tag, (entry.findtext(f"{ATOM}title") or "").strip(),
                    (entry.findtext(f"{ATOM}updated") or "")[:10]))
    return out


_SIZE_RE = re.compile(r">\s*([\d.]+)\s*(bytes|Bytes|KB|MB|GB)\s*<")


def parse_expanded_assets(owner: str, repo: str, html: str) -> list[Asset]:
    """Assets from github.com/<o>/<r>/releases/expanded_assets/<tag>."""
    prefix = f"/{owner}/{repo}/releases/download/".lower()
    assets, seen = [], set()
    for m in re.finditer(r'href="([^"]+)"', html):
        href = m.group(1).replace("&amp;", "&")
        path = urllib.parse.urlparse(href).path
        if not path.lower().startswith(prefix) or path in seen:
            continue
        seen.add(path)
        size = 0
        sm = _SIZE_RE.search(html, m.end(), m.end() + 3000)
        if sm:
            mult = {"bytes": 1, "Bytes": 1, "KB": 1024, "MB": 1024 ** 2, "GB": 1024 ** 3}[sm.group(2)]
            size = int(float(sm.group(1)) * mult)
        name = urllib.parse.unquote(path.rsplit("/", 1)[-1])
        assets.append(Asset(name, urllib.parse.urljoin("https://github.com/", path), size))
    return assets


def load_release_assets(owner: str, repo: str, release: Release) -> Release:
    """Fill in the assets of a release found through the web fallback."""
    if release.loaded:
        return release
    _, html = fetch_text(f"https://github.com/{owner}/{repo}/releases/expanded_assets/"
                         f"{urllib.parse.quote(release.tag)}")
    release.assets = rank_assets(parse_expanded_assets(owner, repo, html))
    release.loaded = True
    return release


def _releases_web(owner: str, repo: str, limit: int) -> list[Release]:
    _, xml_text = fetch_text(f"https://github.com/{owner}/{repo}/releases.atom")
    entries = parse_releases_atom(xml_text)[:limit]
    releases = [Release(tag, title, bool(re.search(r"(alpha|beta|rc\d*|pre|nightly|dev)", tag, re.I)),
                        date, [], _source_url(owner, repo, tag), loaded=False)
                for tag, title, date in entries]
    for rel in releases[:3]:
        try:
            load_release_assets(owner, repo, rel)
        except NetError:
            pass
    if not releases:
        releases.append(Release("HEAD", "Latest source code (no releases published)", False, "",
                                [], _source_url(owner, repo, "HEAD")))
    return releases


def repo_info(owner: str, repo: str) -> dict:
    """Description, stars, etc. Returns {} when GitHub can't tell us (e.g. rate limited)."""
    try:
        d = fetch_json(f"https://api.github.com/repos/{owner}/{repo}")
    except RateLimited:
        return {}
    lic = (d.get("license") or {}).get("spdx_id") or ""
    return {"full_name": d.get("full_name", f"{owner}/{repo}"),
            "description": d.get("description") or "", "stars": d.get("stargazers_count", 0),
            "language": d.get("language") or "", "license": "" if lic == "NOASSERTION" else lic,
            "homepage": d.get("homepage") or "", "archived": bool(d.get("archived"))}


def search_repos(query: str, limit: int = 15) -> list[dict]:
    q = urllib.parse.quote(f"{query} in:name,description,topics")
    data = fetch_json(f"https://api.github.com/search/repositories?q={q}&sort=stars&order=desc"
                      f"&per_page={limit}")
    return [{"owner": i["owner"]["login"], "repo": i["name"], "full_name": i["full_name"],
             "description": i.get("description") or "", "stars": i.get("stargazers_count", 0),
             "language": i.get("language") or "", "archived": bool(i.get("archived"))}
            for i in data.get("items", [])]


def human_count(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1000:
        return f"{n / 1000:.1f}k".replace(".0k", "k")
    return str(n)


# --------------------------------------------------------------------------- checksums

_HEX64 = re.compile(r"\b([a-fA-F0-9]{64})\b")


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def find_expected_sha256(asset: Asset, all_assets: list[Asset]) -> Optional[str]:
    """Look for the asset's SHA-256 in GitHub's digest or a published checksum file."""
    if asset.digest.lower().startswith("sha256:"):
        return asset.digest.split(":", 1)[1].lower()
    own = [a for a in all_assets if a.name.lower() in (
        f"{asset.name.lower()}.sha256", f"{asset.name.lower()}.sha256sum",
        f"{asset.name.lower()}.sha256.txt")]
    shared = [a for a in all_assets if a is not asset and re.search(
        r"(sha256|checksum|sha2)", a.name, re.I) and not a.name.lower().endswith((".sig", ".asc", ".pem", ".minisig"))]
    for cand in own + shared:
        try:
            _, text = fetch_text(cand.url, limit=1024 * 1024)
        except NetError:
            continue
        if cand in own:
            m = _HEX64.search(text)
            if m:
                return m.group(1).lower()
        for line in text.splitlines():
            m = _HEX64.search(line)
            if m and Path(line[m.end():].strip().lstrip("*").strip()).name == asset.name:
                return m.group(1).lower()
    return None


def verify_download(path: Path, asset: Asset, all_assets: list[Asset]) -> Optional[str]:
    """Return the verified hash, None if nothing to check against; raise on mismatch."""
    expected = find_expected_sha256(asset, all_assets)
    if not expected:
        return None
    actual = sha256_of(path)
    if actual != expected:
        path.unlink(missing_ok=True)
        raise ChecksumMismatch(f"{asset.name} doesn't match its published checksum, so it was "
                               "deleted. The download may be corrupted or tampered with – try "
                               "again later.")
    return actual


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
