"""Building and installing projects that only publish source code.

Every build installs into ~/.local (no root), is staged with DESTDIR where the build system
supports it, and records exactly which files it added so it can be uninstalled cleanly.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from interstellar import archive, installer, net, paths

LogCb = Callable[[str], None]

try:
    import tomllib
except ImportError:  # Python < 3.11
    tomllib = None


@dataclass
class Recipe:
    key: str
    label: str
    tools: list[str]
    commands: list[list[str]] = field(default_factory=list)  # shown to the user
    staged: bool = False  # True: install step uses DESTDIR staging


def prefix() -> Path:
    return Path.home() / ".local"


def _toml(path: Path) -> dict:
    if tomllib is None or not path.is_file():
        return {}
    try:
        return tomllib.loads(path.read_text(errors="replace"))
    except (tomllib.TOMLDecodeError, OSError):
        return {}


def detect(src: Path) -> Optional[Recipe]:
    """Work out how to build the project in *src*."""
    jobs = str(os.cpu_count() or 2)
    p = str(prefix())
    has = lambda name: (src / name).exists()  # noqa: E731
    if has("Cargo.toml") and _toml(src / "Cargo.toml").get("package"):
        cmd = ["cargo", "install", "--path", ".", "--root", p]
        if has("Cargo.lock"):
            cmd.insert(2, "--locked")
        return Recipe("cargo", "Rust project (cargo)", ["cargo"], [cmd])
    if has("go.mod"):
        return Recipe("go", "Go project", ["go"], [["go", "install", "./..."]])
    if has("meson.build"):
        return Recipe("meson", "Meson project", ["meson", "ninja", "cc", "pkg-config"], [
            ["meson", "setup", "_build", f"--prefix={p}", "--buildtype=release"],
            ["ninja", "-C", "_build"], ["ninja", "-C", "_build", "install"]], staged=True)
    if has("CMakeLists.txt"):
        return Recipe("cmake", "CMake project", ["cmake", "make", "cc", "pkg-config"], [
            ["cmake", "-S", ".", "-B", "_build", "-DCMAKE_BUILD_TYPE=Release",
             f"-DCMAKE_INSTALL_PREFIX={p}"],
            ["cmake", "--build", "_build", "-j", jobs], ["cmake", "--install", "_build"]], staged=True)
    if has("configure") or has("configure.ac") or has("autogen.sh"):
        steps = []
        tools = ["make", "cc", "pkg-config"]
        if not has("configure"):
            steps.append(["sh", "autogen.sh"] if has("autogen.sh") else ["autoreconf", "-fi"])
            tools.append("autoreconf")
        steps += [["sh", "./configure", f"--prefix={p}"], ["make", "-j", jobs], ["make", "install"]]
        return Recipe("autotools", "C/C++ project (configure & make)", tools, steps, staged=True)
    if has("pyproject.toml") or has("setup.py"):
        return Recipe("python", "Python app (pipx)", ["pipx"], [["pipx", "install", "--force", "."]])
    if has("package.json"):
        try:
            pkg = json.loads((src / "package.json").read_text())
        except (OSError, ValueError):
            pkg = {}
        if pkg.get("bin"):
            return Recipe("npm", "Node.js app (npm)", ["npm"], [
                ["npm", "install"], ["npm", "pack"], ["npm", "install", "-g", "--prefix", p, "<package>.tgz"]])
    if has("Makefile") or has("makefile") or has("GNUmakefile"):
        return Recipe("make", "Makefile project", ["make", "cc"], [
            ["make", "-j", jobs], ["make", "install", f"PREFIX={p}"]], staged=True)
    return None


def inspect(src_archive: Path) -> tuple[Optional[Recipe], list[str]]:
    """Peek into a source tarball: (recipe, missing build tools)."""
    with tempfile.TemporaryDirectory(dir=paths.cache_home()) as tmp:
        archive.extract(src_archive, Path(tmp))
        recipe = detect(archive.single_root(Path(tmp)))
    return recipe, (missing_tools(recipe) if recipe else [])


# --------------------------------------------------------------------------- toolchains

TOOL_PACKAGES = {
    "debian": {"cargo": ["cargo"], "go": ["golang-go"], "cmake": ["cmake"], "make": ["make"],
               "cc": ["build-essential"], "meson": ["meson"], "ninja": ["ninja-build"],
               "pipx": ["pipx"], "npm": ["npm"], "autoreconf": ["autoconf", "automake", "libtool"],
               "pkg-config": ["pkg-config"]},
    "fedora": {"cargo": ["cargo"], "go": ["golang"], "cmake": ["cmake"], "make": ["make"],
               "cc": ["gcc", "gcc-c++"], "meson": ["meson"], "ninja": ["ninja-build"],
               "pipx": ["pipx"], "npm": ["npm"], "autoreconf": ["autoconf", "automake", "libtool"],
               "pkg-config": ["pkgconf-pkg-config"]},
    "arch": {"cargo": ["rust"], "go": ["go"], "cmake": ["cmake"], "make": ["make"],
             "cc": ["base-devel"], "meson": ["meson"], "ninja": ["ninja"], "pipx": ["python-pipx"],
             "npm": ["npm"], "autoreconf": ["autoconf", "automake", "libtool"],
             "pkg-config": ["pkgconf"]},
    "suse": {"cargo": ["cargo"], "go": ["go"], "cmake": ["cmake"], "make": ["make"],
             "cc": ["gcc", "gcc-c++"], "meson": ["meson"], "ninja": ["ninja"],
             "pipx": ["python3-pipx"], "npm": ["npm-default"],
             "autoreconf": ["autoconf", "automake", "libtool"], "pkg-config": ["pkgconf-pkg-config"]},
}
TOOL_BINARIES = {"cc": ["cc", "gcc", "clang"], "autoreconf": ["autoreconf"]}


def build_env() -> dict:
    env = dict(os.environ)
    home = Path.home()
    extra = [str(prefix() / "bin"), str(home / ".cargo" / "bin"), str(home / "go" / "bin"),
             "/usr/local/go/bin"]
    env["PATH"] = os.pathsep.join(extra + [env.get("PATH", "/usr/bin:/bin")])
    env["GOBIN"] = str(prefix() / "bin")
    env["PKG_CONFIG_PATH"] = os.pathsep.join(
        [str(prefix() / "lib" / "pkgconfig"), str(prefix() / "share" / "pkgconfig"),
         env.get("PKG_CONFIG_PATH", "")]).strip(os.pathsep)
    env.setdefault("CARGO_TERM_COLOR", "never")
    return env


def _which(tool: str) -> bool:
    path = build_env()["PATH"]
    return any(shutil.which(b, path=path) for b in TOOL_BINARIES.get(tool, [tool]))


def missing_tools(recipe: Recipe) -> list[str]:
    return [t for t in recipe.tools if not _which(t)]


def packages_for(tools: list[str], family: Optional[str] = None) -> list[str]:
    table = TOOL_PACKAGES.get(family or net.distro_family(), {})
    out: list[str] = []
    for t in tools:
        for pkg in table.get(t, []):
            if pkg not in out:
                out.append(pkg)
    return out


def install_packages(pkgs: list[str], log: LogCb) -> None:
    """Install system packages with the distro's package manager (asks for the password)."""
    if not pkgs:
        return
    if shutil.which("apt-get"):
        cmd = ["env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "install", "-y",
               "-o", "DPkg::Lock::Timeout=120"] + pkgs
    elif shutil.which("dnf"):
        cmd = ["dnf", "install", "-y"] + pkgs
    elif shutil.which("pacman"):
        cmd = ["pacman", "-S", "--needed", "--noconfirm"] + pkgs
    elif shutil.which("zypper"):
        cmd = ["zypper", "--non-interactive", "install"] + pkgs
    else:
        raise installer.InstallError("Couldn't find your package manager. Please install: "
                                     + " ".join(pkgs))
    log(f"Installing {', '.join(pkgs)} (you may be asked for your password)…")
    installer.run(installer.privileged(cmd), log)


# --------------------------------------------------------------------------- missing libraries

_MISSING_PATTERNS = [
    re.compile(r"Package '([\w.+-]+)', required by .+, not found"),
    re.compile(r"No package '([\w.+-]+)' found"),
    re.compile(r"Package ([\w.+-]+) was not found in the pkg-config search path"),
    re.compile(r'Dependency "?([\w.+-]+)"? not found'),
    re.compile(r"Run-time dependency ([\w.+-]+) found: NO"),
    re.compile(r"Could not find a package configuration file provided by \"?([\w.+-]+)\"?"),
    re.compile(r"Could NOT find ([\w.+-]+)"),
]


class BuildFailed(installer.InstallError):
    def __init__(self, message: str, missing: Optional[list[str]] = None, src: Optional[Path] = None):
        super().__init__(message)
        self.missing = missing or []
        self.src = src


def missing_libraries(output: str) -> list[str]:
    found: list[str] = []
    for pat in _MISSING_PATTERNS:
        for m in pat.finditer(output):
            name = m.group(1)
            if name not in found:
                found.append(name)
    return found[:12]


def dev_packages_for(libs: list[str]) -> list[str]:
    """Best-effort guesses of the distro packages that provide pkg-config modules."""
    family = net.distro_family()
    out: list[str] = []
    for lib in libs:
        base = lib.lower()
        if family == "fedora" or (family == "suse" and shutil.which("zypper")):
            out.append(f"pkgconfig({lib})")
            continue
        if family == "arch":
            out.append(re.sub(r"[-.]?\d+(\.\d+)*$", "", base))
            continue
        if family == "debian" and shutil.which("apt-cache"):
            stem = re.sub(r"[-.]?\d+(\.\d+)*$", "", base)
            for cand in (f"lib{base}-dev", f"{base}-dev", f"lib{stem}-dev", f"{stem}-dev",
                         f"lib{base.removeprefix('lib')}-dev"):
                r = installer.subprocess.run(["apt-cache", "show", cand], capture_output=True)
                if r.returncode == 0:
                    out.append(cand)
                    break
    return list(dict.fromkeys(out))


# --------------------------------------------------------------------------- building


def _run(cmd: list[str], src: Path, log: LogCb, env: dict, cancel=None) -> str:
    log("$ " + " ".join(cmd))
    proc = installer.subprocess.Popen(cmd, cwd=src, env=env, stdout=installer.subprocess.PIPE,
                                      stderr=installer.subprocess.STDOUT,
                                      stdin=installer.subprocess.DEVNULL, text=True, errors="replace")
    lines = []
    assert proc.stdout is not None
    with proc.stdout:
        for line in proc.stdout:
            line = line.rstrip()
            lines.append(line)
            if line:
                log(line)
            if cancel is not None and cancel.is_set():
                proc.kill()
                proc.wait()
                raise net.Cancelled()
    out = "\n".join(lines)
    if proc.wait() != 0:
        libs = missing_libraries(out)
        hint = (" Missing libraries: " + ", ".join(libs) + ".") if libs else ""
        raise BuildFailed(f"The build failed at “{' '.join(cmd[:3])}”.{hint}", libs, src)
    return out


def _copy_stage(stage: Path, log: LogCb) -> list[str]:
    """Move files from a DESTDIR stage into ~/.local; returns the installed paths."""
    root = stage / str(prefix()).lstrip("/")
    if not root.is_dir():
        raise BuildFailed("The project's install step didn't install anything into ~/.local "
                          "(it may only support installing system-wide).")
    copied = []
    for dirpath, _dirs, files in os.walk(root):
        for fn in files:
            s = Path(dirpath) / fn
            rel = s.relative_to(root)
            d = prefix() / rel
            d.parent.mkdir(parents=True, exist_ok=True)
            if d.exists() or d.is_symlink():
                d.unlink()
            if s.is_symlink():
                d.symlink_to(os.readlink(s))
            else:
                shutil.copy2(s, d)
            copied.append(str(d))
    log(f"Installed {len(copied)} files into {prefix()}")
    return copied


def _bin_snapshot() -> set[str]:
    b = prefix() / "bin"
    return {str(p) for p in b.iterdir()} if b.is_dir() else set()


def build_and_install(src_archive: Path, name: str, source: str, version: str, log: LogCb,
                      cancel=None) -> dict:
    """Extract a source tarball, build it, install into ~/.local and register it."""
    slug = installer.slugify(name)
    work = paths.cache_home() / "interstellar" / "build" / slug
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    log("Unpacking source code…")
    archive.extract(src_archive, work)
    src = archive.single_root(work)
    recipe = detect(src)
    if recipe is None:
        raise installer.InstallError(
            "Interstellar couldn't work out how to build this project automatically. "
            f"The source code is in {src} – see its README for build instructions.")
    log(f"Detected: {recipe.label}")
    env = build_env()
    before_bins = _bin_snapshot()
    rec = {"id": uuid.uuid4().hex, "name": name, "slug": slug, "kind": "source",
           "build": recipe.key, "source": source, "version": version, "file": src_archive.name,
           "installed_at": time.strftime("%Y-%m-%d %H:%M"), "files": [], "exec": None,
           "desktop_id": None, "package": None}

    if recipe.key == "npm":
        _run(["npm", "install"], src, log, env, cancel)
        out = _run(["npm", "pack"], src, log, env, cancel)
        tgz = next((src / ln.strip() for ln in reversed(out.splitlines()) if ln.strip().endswith(".tgz")), None)
        if not tgz or not tgz.exists():
            raise BuildFailed("npm pack didn't produce a package")
        _run(["npm", "install", "-g", "--prefix", str(prefix()), str(tgz)], src, log, env, cancel)
        rec["package"] = json.loads((src / "package.json").read_text()).get("name")
    elif recipe.key == "python":
        out = _run(recipe.commands[0], src, log, env, cancel)
        m = re.search(r"installed package ([\w.\-]+)", out)
        meta = _toml(src / "pyproject.toml").get("project", {})
        rec["package"] = (m.group(1) if m else None) or meta.get("name")
    elif recipe.key == "cargo":
        _run(recipe.commands[0], src, log, env, cancel)
        rec["package"] = _toml(src / "Cargo.toml").get("package", {}).get("name")
    elif recipe.key == "go":
        _run(recipe.commands[0], src, log, env, cancel)
    else:  # staged builds: meson, cmake, autotools, make
        stage = Path(tempfile.mkdtemp(prefix="stage-", dir=work))
        staged_env = dict(env, DESTDIR=str(stage))
        *build_steps, install_step = recipe.commands
        for step in build_steps:
            _run(step, src, log, env, cancel)
        if recipe.key in ("autotools", "make"):
            install_step = install_step + [f"DESTDIR={stage}"]
        _run(install_step, src, log, staged_env, cancel)
        rec["files"] = _copy_stage(stage, log)

    new_bins = sorted(_bin_snapshot() - before_bins)
    if recipe.key in ("go",):
        rec["files"] += new_bins
    all_bins = new_bins or [f for f in rec["files"] if "/bin/" in f]
    main = installer.pick_main_executable(prefix(), slug, [Path(b) for b in all_bins]) if all_bins else None
    has_desktop = any(f.endswith(".desktop") and "/applications/" in f for f in rec["files"])
    if main:
        rec["exec"] = str(main)
        log(f"Program installed: {main}")
        if not has_desktop:
            terminal = not installer._looks_graphical(Path(os.path.realpath(main)))
            desktop = installer.write_desktop_entry(slug, name, main, None, terminal=terminal)
            rec["files"].append(str(desktop))
            rec["desktop_id"] = desktop.name
            rec["terminal"] = terminal
    if has_desktop:
        rec["desktop_id"] = next(Path(f).name for f in rec["files"]
                                 if f.endswith(".desktop") and "/applications/" in f)
        installer._refresh_desktop_db()
    installer.ensure_path(log)
    shutil.rmtree(work, ignore_errors=True)
    log(f"✔ {name} was built and installed")
    return installer._add_record(rec)


def uninstall_commands(rec: dict) -> Optional[list[str]]:
    pkg, p = rec.get("package"), str(prefix())
    if not pkg:
        return None
    return {"cargo": ["cargo", "uninstall", "--root", p, pkg],
            "python": ["pipx", "uninstall", pkg],
            "npm": ["npm", "uninstall", "-g", "--prefix", p, pkg]}.get(rec.get("build", ""))
