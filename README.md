# Interstellar

**Open archives and install Linux apps from GitHub or any website, with a simple graphical interface.**

Interstellar is a small GTK app for Linux that takes the pain out of "download a tarball, extract it,
figure out which binary to run, make a menu shortcut". Paste a link, click **Install**, done.

## Features

| Tab | What it does |
| --- | --- |
| **Archives** | Open `.tar.gz`, `.gz.tar`, `.tgz`, `.tar.xz`, `.tar.bz2`, `.tar.zst`, `.zip` (and plain `.gz`/`.xz`/`.bz2`). Browse the contents, **Extract Here**, **Extract To…**, or **Install as App**. Drag & drop supported. |
| **GitHub** | **Search by name** ("obsidian", "neovim") or paste any GitHub link. Interstellar shows the project, **recommends the right file for your CPU and distro** (★), checks its **SHA-256 checksum**, and installs it in one click. Projects with no Linux download are **built from source automatically**. |
| **Website** | Paste a direct download link *or* a download page – Interstellar scans the page for installable files (AppImage, .deb, .rpm, tarballs, …) and ranks them. |
| **Installed** | Everything you installed with Interstellar: **Open**, show files, **Update** or **Uninstall** cleanly. |
| **Update Apps** | Checks your GitHub apps for new releases (automatically, too) and updates them one by one or all at once. |
| **Settings** | **Update Interstellar** itself, toggle automatic checks and the right-click menu option, or **Uninstall Interstellar**. |

### It runs the commands for you

- **Build from source:** Rust (cargo), Go, CMake, Meson, configure/make, Makefile, Python (pipx)
  and Node (npm) projects are built and installed into `~/.local`. Missing build tools – and
  missing libraries the build asks for – are installed for you after one password prompt.
- **System packages:** `.deb`/`.rpm` installs wait for a busy package manager instead of failing,
  and if there's no graphical password prompt, Interstellar opens a terminal with the exact
  `sudo` command.
- **Things that usually break:** AppImages run even without FUSE, Electron apps work on Ubuntu
  24.04+'s sandbox restrictions, programs extracted from .zip files get their run permission back,
  and `~/.local/bin` is added to your PATH (zsh and bash) so installed commands just work.
- **Menus refresh instantly** on GNOME, KDE, Xfce and Cinnamon – no need to log out.

### Right-click "Install with Interstellar"

After installing, right-click any `.tar.gz`, `.zip`, AppImage, `.deb` or `.rpm` in your file manager
and choose **Install with Interstellar**. Supported natively in GNOME Files (Nautilus*), Nemo,
Caja, Dolphin and Thunar, and in the **Open With** list of every other file manager.

\* GNOME Files needs the `nautilus-python` extension package (`sudo apt install python3-nautilus`
on Ubuntu/Debian, `sudo dnf install nautilus-python` on Fedora). Without it the option is under
**Scripts → Install with Interstellar** and **Open With**. Restart the file manager after installing
(`nautilus -q`).

### Supported app formats

| Format | How it's installed |
| --- | --- |
| **AppImage** | Copied to `~/Applications`, made executable, icon + name read from the AppImage, menu entry created |
| **.tar.gz / .zip apps** | Extracted to `~/.local/opt/<app>`, main program detected, menu entry + `~/.local/bin` command created |
| **.deb** | Installed with `apt` (dependencies resolved) – asks for your password via polkit |
| **.rpm** | Installed with `dnf` / `zypper` / `rpm` – asks for your password via polkit |
| **Flatpak** (`.flatpakref`, `.flatpak`) | `flatpak install --user` |
| **Snap**, **Arch** `.pkg.tar.zst` | `snap install` / `pacman -U` |
| **.sh / .run installers** | Run in a terminal window after a confirmation |

Everything except system packages installs **per user, no root required**.

## Install

```bash
git clone https://github.com/yeeboein/interstellar.git
```

```bash
cd interstellar && ./install.sh
```

Then launch **Interstellar** from your app menu, or run `interstellar`.
Use `sudo ./install.sh --system` to install for all users.

**Updating:** open **Settings → Update Interstellar** (Interstellar also tells you when an update is out).

**Uninstalling:** open **Settings → Uninstall Interstellar…** – you can choose to also remove every
app you installed with it. Or run `./uninstall.sh` from the source folder.

**Requirements:** Python 3.9+ with GTK 3 bindings. The installer offers to add them if missing:

- Debian / Ubuntu / Mint: `sudo apt install python3-gi gir1.2-gtk-3.0`
- Fedora: `sudo dnf install python3-gobject gtk3`
- Arch: `sudo pacman -S python-gobject gtk3`

Optional: `zstd` (for `.tar.zst`), `libfuse2` (for older AppImages), `flatpak`.

You can also run it straight from the source folder without installing: `./bin/interstellar`.

## Command line

```bash
interstellar ~/Downloads/something.gz.tar        # open an archive
interstellar https://github.com/owner/repo       # jump to its releases
interstellar https://example.com/download        # scan a download page
interstellar --install ~/Downloads/app.tar.gz    # install straight away
interstellar --updates                           # open the Update Apps page
```

After installing, Interstellar also shows up in your file manager's **Open With** menu for archives,
AppImages, `.deb` and `.rpm` files.

## Tips

- **GitHub limits:** GitHub allows 60 anonymous lookups per hour. When that runs out Interstellar
  switches to GitHub's public pages automatically; for searching, add a free token (no
  permissions needed) in **Settings → GitHub token**.
- Files are downloaded to `~/.cache/interstellar/downloads` for installs, or `~/Downloads` for
  "Download Only".

## Safety

- Archives are extracted with path-traversal protection (no `../` or absolute paths, no device files,
  no links pointing outside the destination).
- Uninstall only ever deletes files inside Interstellar's own folders.
- Downloads from GitHub are checked against published SHA-256 checksums when available.
- Installer scripts and source builds never run without asking you first. Only install software
  from sources you trust.

## Development

```bash
python3 -m unittest discover -s . -p 'test_*.py' -t . -v
```

## License

MIT © Yeeboein and https://yeeboein.com
