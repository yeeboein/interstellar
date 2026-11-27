# Interstellar

**Open archives and install Linux apps from GitHub or any website, with a simple graphical interface.**

Interstellar is a small GTK app for Linux that takes the pain out of "download a tarball, extract it,
figure out which binary to run, make a menu shortcut". Paste a link, click **Install**, done.

## Features

| Tab | What it does |
| --- | --- |
| **Archives** | Open `.tar.gz`, `.gz.tar`, `.tgz`, `.tar.xz`, `.tar.bz2`, `.tar.zst`, `.zip` (and plain `.gz`/`.xz`/`.bz2`). Browse the contents, **Extract Here**, **Extract To…**, or **Install as App**. Drag & drop supported. |
| **GitHub** | Paste `owner/repo` or any `github.com` link. Interstellar lists the releases and **automatically recommends the right file for your CPU and distro** (★), skipping Windows/macOS builds and checksum files. |
| **Website** | Paste a direct download link *or* a download page – Interstellar scans the page for installable files (AppImage, .deb, .rpm, tarballs, …) and ranks them. |
| **Installed** | Everything you installed with Interstellar: **Open**, show files, **Update** or **Uninstall** cleanly. |
| **Update Apps** | Checks your GitHub apps for new releases (automatically, too) and updates them one by one or all at once. |
| **Settings** | **Update Interstellar** itself, toggle automatic checks and the right-click menu option, or **Uninstall Interstellar**. |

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

- **GitHub rate limits:** GitHub allows 60 anonymous API requests per hour. If you hit the limit, set a
  token: `export GITHUB_TOKEN=ghp_…` before starting Interstellar.
- **Source-code-only projects** can't be installed automatically; Interstellar tells you and offers
  "Download Only" instead.
- Files are downloaded to `~/.cache/interstellar/downloads` for installs, or `~/Downloads` for
  "Download Only".

## Safety

- Archives are extracted with path-traversal protection (no `../` or absolute paths, no device files,
  no links pointing outside the destination).
- Uninstall only ever deletes files inside Interstellar's own folders.
- Installer scripts are never run without asking you first. Only install software from sources you trust.

## Development

```bash
python3 -m unittest discover -s . -p 'test_*.py' -t . -v
```

## License

MIT © Yeeboein and https://yeeboein.com
