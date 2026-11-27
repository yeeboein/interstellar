"""Main Interstellar window (GTK 3)."""

from __future__ import annotations

import threading
import traceback
from pathlib import Path
from typing import Callable, Optional

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

from interstellar import APP_NAME, __author__, __version__, archive, installer, net, paths  # noqa: E402

CSS = b"""
.hero-title { font-size: 20px; font-weight: bold; }
.hero-sub { opacity: 0.7; }
.app-row-title { font-weight: bold; }
.big-icon { opacity: 0.55; }
.log-view { font-family: monospace; font-size: 11px; }
.star { color: #e5a50a; }
"""

KIND_ICONS = {
    "AppImage": "application-x-executable", "Debian package": "package-x-generic",
    "RPM package": "package-x-generic", "Flatpak": "package-x-generic", "Snap": "package-x-generic",
    "Tar archive": "package-x-generic", "Zip archive": "package-x-generic",
    "Installer script": "text-x-script", "File": "text-x-generic",
}


def _once(fn: Callable, arg) -> bool:
    fn(arg)
    return False  # never let GLib repeat the callback


def in_background(work: Callable, done: Callable = None, error: Callable = None) -> None:
    """Run *work* in a thread; call *done(result)* or *error(exc)* on the GTK main loop."""

    def runner():
        try:
            result = work()
        except BaseException as exc:  # noqa: BLE001 - reported to the user
            if not isinstance(exc, (net.NetError, installer.InstallError, archive.ArchiveError,
                                    net.Cancelled)):
                traceback.print_exc()
            if error:
                GLib.idle_add(_once, error, exc)
            return
        if done:
            GLib.idle_add(_once, done, result)

    threading.Thread(target=runner, daemon=True).start()


def _label(text: str, css: Optional[str] = None, xalign: float = 0.0, wrap: bool = False) -> Gtk.Label:
    lbl = Gtk.Label(label=text, xalign=xalign)
    lbl.set_line_wrap(wrap)
    if css:
        lbl.get_style_context().add_class(css)
    return lbl


def _icon_button(icon: str, label: str, css: Optional[str] = None) -> Gtk.Button:
    btn = Gtk.Button()
    box = Gtk.Box(spacing=6)
    box.pack_start(Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.BUTTON), False, False, 0)
    box.pack_start(Gtk.Label(label=label), False, False, 0)
    btn.add(box)
    if css:
        btn.get_style_context().add_class(css)
    return btn


# =========================================================================== asset list


class AssetPanel(Gtk.Box):
    """A list of downloadable files with Install / Download buttons."""

    def __init__(self, window: "MainWindow"):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.win = window
        self.assets: list[net.Asset] = []
        self.meta: dict = {}
        # columns: star, icon, name, kind, size, index
        self.store = Gtk.ListStore(str, str, str, str, str, int)
        self.view = Gtk.TreeView(model=self.store)
        self.view.set_headers_visible(True)
        self.view.connect("row-activated", lambda *_: self._install())

        star = Gtk.CellRendererText()
        col = Gtk.TreeViewColumn("", star, text=0)
        col.set_min_width(28)
        self.view.append_column(col)

        col = Gtk.TreeViewColumn("File")
        icon_r = Gtk.CellRendererPixbuf()
        name_r = Gtk.CellRendererText(ellipsize=Pango.EllipsizeMode.MIDDLE)
        col.pack_start(icon_r, False)
        col.pack_start(name_r, True)
        col.add_attribute(icon_r, "icon-name", 1)
        col.add_attribute(name_r, "text", 2)
        col.set_expand(True)
        self.view.append_column(col)
        self.view.append_column(Gtk.TreeViewColumn("Type", Gtk.CellRendererText(), text=3))
        self.view.append_column(Gtk.TreeViewColumn("Size", Gtk.CellRendererText(xalign=1), text=4))

        scroller = Gtk.ScrolledWindow()
        scroller.set_vexpand(True)
        scroller.set_shadow_type(Gtk.ShadowType.IN)
        scroller.add(self.view)
        self.pack_start(scroller, True, True, 0)

        self.hint = _label("", "hero-sub", wrap=True)
        bar = Gtk.Box(spacing=8)
        bar.pack_start(self.hint, True, True, 0)
        self.download_btn = _icon_button("document-save-symbolic", "Download Only")
        self.download_btn.connect("clicked", lambda *_: self._download())
        self.install_btn = _icon_button("system-software-install-symbolic", "Install",
                                        "suggested-action")
        self.install_btn.connect("clicked", lambda *_: self._install())
        bar.pack_end(self.install_btn, False, False, 0)
        bar.pack_end(self.download_btn, False, False, 0)
        self.pack_start(bar, False, False, 0)
        self.view.get_selection().connect("changed", lambda *_: self._update_buttons())
        self._update_buttons()

    def set_assets(self, assets: list[net.Asset], meta: dict) -> None:
        self.assets, self.meta = assets, meta
        self.store.clear()
        for i, a in enumerate(assets):
            self.store.append(["★" if a.recommended else "", KIND_ICONS.get(a.kind, "text-x-generic"),
                               a.name, a.kind, archive.human_size(a.size) if a.size else "", i])
        if assets:
            self.view.get_selection().select_path(Gtk.TreePath.new_first())
        rec = next((a for a in assets if a.recommended), None)
        if rec:
            self.hint.set_text(f"★ {rec.name} looks like the best match for your computer.")
        elif assets:
            self.hint.set_text("No obvious match for your system – pick a file.")
        else:
            self.hint.set_text("")
        self._update_buttons()

    def selected(self) -> Optional[net.Asset]:
        model, it = self.view.get_selection().get_selected()
        return self.assets[model[it][5]] if it else None

    def _update_buttons(self) -> None:
        ok = self.selected() is not None and not self.win.busy
        self.install_btn.set_sensitive(ok)
        self.download_btn.set_sensitive(ok)

    def _install(self) -> None:
        a = self.selected()
        if a and not self.win.busy:
            self.win.download_and_install(a, self.meta)

    def _download(self) -> None:
        a = self.selected()
        if a and not self.win.busy:
            self.win.download_only(a)


# =========================================================================== main window


class MainWindow(Gtk.ApplicationWindow):
    def __init__(self, app: Gtk.Application):
        super().__init__(application=app, title=APP_NAME)
        self.set_default_size(900, 640)
        self.set_icon_name("interstellar")
        self.busy = False
        self.cancel_event: Optional[threading.Event] = None
        self.current_archive: Optional[Path] = None

        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), provider,
                                                 Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        header = Gtk.HeaderBar(show_close_button=True)
        switcher = Gtk.StackSwitcher(stack=self.stack)
        header.set_custom_title(switcher)
        menu_btn = Gtk.MenuButton()
        menu_btn.add(Gtk.Image.new_from_icon_name("open-menu-symbolic", Gtk.IconSize.BUTTON))
        menu = Gtk.Menu()
        for text, cb in (("Open Downloads Folder", lambda *_: self._open_folder(paths.user_downloads())),
                         ("Open Apps Folder", lambda *_: self._open_folder(paths.apps_dir())),
                         ("About Interstellar", lambda *_: self._about())):
            item = Gtk.MenuItem(label=text)
            item.connect("activate", cb)
            menu.append(item)
        menu.show_all()
        menu_btn.set_popup(menu)
        header.pack_end(menu_btn)
        self.set_titlebar(header)

        self.stack.add_titled(self._build_archive_page(), "archive", "Archives")
        self.stack.add_titled(self._build_github_page(), "github", "GitHub")
        self.stack.add_titled(self._build_web_page(), "web", "Website")
        self.stack.add_titled(self._build_installed_page(), "installed", "Installed")
        self.stack.connect("notify::visible-child-name", self._on_page_changed)

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        outer.pack_start(self.stack, True, True, 0)
        outer.pack_start(self._build_status_area(), False, False, 0)
        self.add(outer)

        # Drag & drop anywhere: archives open, other files install.
        self.drag_dest_set(Gtk.DestDefaults.ALL, [], Gdk.DragAction.COPY)
        self.drag_dest_add_uri_targets()
        self.connect("drag-data-received", self._on_drop)

    # ------------------------------------------------------------------ pages

    def _page(self) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_border_width(18)
        return box

    def _hero(self, icon: str, title: str, subtitle: str) -> Gtk.Box:
        box = Gtk.Box(spacing=14)
        img = Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.DIALOG)
        box.pack_start(img, False, False, 0)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        text.pack_start(_label(title, "hero-title"), False, False, 0)
        text.pack_start(_label(subtitle, "hero-sub", wrap=True), False, False, 0)
        box.pack_start(text, True, True, 0)
        return box

    def _build_archive_page(self) -> Gtk.Widget:
        page = self._page()
        self.archive_stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)

        empty = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, valign=Gtk.Align.CENTER)
        img = Gtk.Image.new_from_icon_name("package-x-generic", Gtk.IconSize.DIALOG)
        img.set_pixel_size(128)
        img.get_style_context().add_class("big-icon")
        empty.pack_start(img, False, False, 0)
        empty.pack_start(_label("Open an archive", "hero-title", 0.5), False, False, 0)
        empty.pack_start(_label(".tar.gz  .gz.tar  .tgz  .tar.xz  .tar.bz2  .tar.zst  .zip\n"
                                "Click Open or drag a file onto this window.", "hero-sub", 0.5),
                         False, False, 0)
        open_btn = _icon_button("document-open-symbolic", "Open Archive…", "suggested-action")
        open_btn.set_halign(Gtk.Align.CENTER)
        open_btn.connect("clicked", lambda *_: self._choose_archive())
        empty.pack_start(open_btn, False, False, 6)
        self.archive_stack.add_named(empty, "empty")

        loaded = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        top = Gtk.Box(spacing=12)
        top.pack_start(Gtk.Image.new_from_icon_name("package-x-generic", Gtk.IconSize.DIALOG),
                       False, False, 0)
        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, valign=Gtk.Align.CENTER)
        self.archive_title = _label("", "hero-title")
        self.archive_title.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        self.archive_sub = _label("", "hero-sub")
        info.pack_start(self.archive_title, False, False, 0)
        info.pack_start(self.archive_sub, False, False, 0)
        top.pack_start(info, True, True, 0)
        other = Gtk.Button.new_from_icon_name("document-open-symbolic", Gtk.IconSize.BUTTON)
        other.set_tooltip_text("Open another archive")
        other.set_valign(Gtk.Align.CENTER)
        other.connect("clicked", lambda *_: self._choose_archive())
        top.pack_end(other, False, False, 0)
        loaded.pack_start(top, False, False, 0)

        # columns: icon, name, size
        self.tree_store = Gtk.TreeStore(str, str, str)
        tree = Gtk.TreeView(model=self.tree_store)
        col = Gtk.TreeViewColumn("Name")
        ir, tr = Gtk.CellRendererPixbuf(), Gtk.CellRendererText()
        col.pack_start(ir, False)
        col.pack_start(tr, True)
        col.add_attribute(ir, "icon-name", 0)
        col.add_attribute(tr, "text", 1)
        col.set_expand(True)
        tree.append_column(col)
        tree.append_column(Gtk.TreeViewColumn("Size", Gtk.CellRendererText(xalign=1), text=2))
        self.archive_tree = tree
        sc = Gtk.ScrolledWindow(vexpand=True)
        sc.set_shadow_type(Gtk.ShadowType.IN)
        sc.add(tree)
        loaded.pack_start(sc, True, True, 0)

        bar = Gtk.Box(spacing=8)
        self.extract_here_btn = _icon_button("folder-symbolic", "Extract Here")
        self.extract_here_btn.connect("clicked", lambda *_: self._extract(None))
        self.extract_to_btn = _icon_button("folder-open-symbolic", "Extract To…")
        self.extract_to_btn.connect("clicked", lambda *_: self._extract_to())
        self.install_archive_btn = _icon_button("system-software-install-symbolic",
                                                "Install as App", "suggested-action")
        self.install_archive_btn.set_tooltip_text(
            "Copy the program into ~/.local/opt and add it to your app menu")
        self.install_archive_btn.connect("clicked", lambda *_: self._install_local(self.current_archive))
        bar.pack_start(self.extract_here_btn, False, False, 0)
        bar.pack_start(self.extract_to_btn, False, False, 0)
        bar.pack_end(self.install_archive_btn, False, False, 0)
        loaded.pack_start(bar, False, False, 0)
        self.archive_stack.add_named(loaded, "loaded")

        page.pack_start(self.archive_stack, True, True, 0)
        return page

    def _build_github_page(self) -> Gtk.Widget:
        page = self._page()
        page.pack_start(self._hero("system-software-install", "Install from GitHub",
                                   "Paste a repository (owner/name or its link). Interstellar "
                                   "finds the latest release and picks the right file for your "
                                   "computer."), False, False, 0)
        row = Gtk.Box(spacing=8)
        self.gh_entry = Gtk.Entry(placeholder_text="e.g. obsidianmd/obsidian-releases  or  https://github.com/owner/repo")
        self.gh_entry.set_icon_from_icon_name(Gtk.EntryIconPosition.PRIMARY, "system-search-symbolic")
        self.gh_entry.connect("activate", lambda *_: self.github_search())
        self.gh_btn = Gtk.Button(label="Find Releases")
        self.gh_btn.get_style_context().add_class("suggested-action")
        self.gh_btn.connect("clicked", lambda *_: self.github_search())
        row.pack_start(self.gh_entry, True, True, 0)
        row.pack_start(self.gh_btn, False, False, 0)
        page.pack_start(row, False, False, 0)

        rel_row = Gtk.Box(spacing=8)
        rel_row.pack_start(_label("Release:"), False, False, 0)
        self.gh_releases = Gtk.ComboBoxText()
        self.gh_releases.connect("changed", self._on_release_changed)
        rel_row.pack_start(self.gh_releases, True, True, 0)
        self.gh_rel_row = rel_row
        page.pack_start(rel_row, False, False, 0)
        self.gh_panel = AssetPanel(self)
        page.pack_start(self.gh_panel, True, True, 0)
        self.gh_data: list[net.Release] = []
        self.gh_repo: tuple[str, str] = ("", "")
        return page

    def _build_web_page(self) -> Gtk.Widget:
        page = self._page()
        page.pack_start(self._hero("web-browser", "Install from any website",
                                   "Paste a direct download link, or the address of a download "
                                   "page – Interstellar lists the installable files it finds."),
                        False, False, 0)
        row = Gtk.Box(spacing=8)
        self.web_entry = Gtk.Entry(placeholder_text="https://example.com/download")
        self.web_entry.set_icon_from_icon_name(Gtk.EntryIconPosition.PRIMARY, "web-browser-symbolic")
        self.web_entry.connect("activate", lambda *_: self.web_search())
        self.web_btn = Gtk.Button(label="Find Downloads")
        self.web_btn.get_style_context().add_class("suggested-action")
        self.web_btn.connect("clicked", lambda *_: self.web_search())
        row.pack_start(self.web_entry, True, True, 0)
        row.pack_start(self.web_btn, False, False, 0)
        page.pack_start(row, False, False, 0)
        self.web_panel = AssetPanel(self)
        page.pack_start(self.web_panel, True, True, 0)
        return page

    def _build_installed_page(self) -> Gtk.Widget:
        page = self._page()
        page.pack_start(self._hero("view-list", "Installed apps",
                                   "Apps installed with Interstellar. Launch or remove them here."),
                        False, False, 0)
        self.installed_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        placeholder = _label("Nothing installed yet.", "hero-sub", 0.5)
        placeholder.show()
        self.installed_list.set_placeholder(placeholder)
        sc = Gtk.ScrolledWindow(vexpand=True)
        sc.set_shadow_type(Gtk.ShadowType.IN)
        sc.add(self.installed_list)
        page.pack_start(sc, True, True, 0)
        return page

    def _build_status_area(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.set_border_width(10)
        row = Gtk.Box(spacing=10)
        self.spinner = Gtk.Spinner()
        self.status = _label("Ready", "hero-sub")
        self.status.set_ellipsize(Pango.EllipsizeMode.END)
        self.cancel_btn = Gtk.Button(label="Cancel")
        self.cancel_btn.connect("clicked", lambda *_: self.cancel_event and self.cancel_event.set())
        self.cancel_btn.set_no_show_all(True)
        row.pack_start(self.spinner, False, False, 0)
        row.pack_start(self.status, True, True, 0)
        row.pack_end(self.cancel_btn, False, False, 0)
        box.pack_start(row, False, False, 0)
        self.progress = Gtk.ProgressBar()
        self.progress.set_no_show_all(True)
        box.pack_start(self.progress, False, False, 0)

        self.log_buffer = Gtk.TextBuffer()
        view = Gtk.TextView(buffer=self.log_buffer, editable=False, cursor_visible=False,
                            wrap_mode=Gtk.WrapMode.WORD_CHAR)
        view.get_style_context().add_class("log-view")
        self.log_view = view
        sc = Gtk.ScrolledWindow()
        sc.set_min_content_height(130)
        sc.add(view)
        self.log_expander = Gtk.Expander(label="Details")
        self.log_expander.add(sc)
        box.pack_start(self.log_expander, False, False, 0)
        frame = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        frame.pack_start(Gtk.Separator(), False, False, 0)
        frame.pack_start(box, False, False, 0)
        return frame

    # ------------------------------------------------------------------ status helpers

    def log(self, text: str) -> bool:
        end = self.log_buffer.get_end_iter()
        self.log_buffer.insert(end, text + "\n")
        mark = self.log_buffer.create_mark(None, self.log_buffer.get_end_iter(), False)
        self.log_view.scroll_mark_onscreen(mark)
        return False

    def bg_log(self, text: str) -> None:
        GLib.idle_add(self.log, text)

    def set_busy(self, busy: bool, message: str = "", cancellable: bool = False) -> None:
        self.busy = busy
        if busy:
            self.spinner.start()
            self.cancel_event = threading.Event() if cancellable else None
            self.cancel_btn.set_visible(cancellable)
        else:
            self.spinner.stop()
            self.cancel_btn.hide()
            self.progress.hide()
            self.cancel_event = None
        if message:
            self.status.set_text(message)
        for w in (self.gh_btn, self.web_btn, self.extract_here_btn, self.extract_to_btn,
                  self.install_archive_btn):
            w.set_sensitive(not busy)
        self.gh_panel._update_buttons()
        self.web_panel._update_buttons()

    def set_progress(self, fraction: Optional[float], text: str = "") -> bool:
        self.progress.show()
        if fraction is None:
            self.progress.pulse()
        else:
            self.progress.set_fraction(max(0.0, min(1.0, fraction)))
        self.progress.set_text(text)
        self.progress.set_show_text(bool(text))
        return False

    def fail(self, exc: BaseException, title: str = "Something went wrong") -> bool:
        if isinstance(exc, net.Cancelled):
            self.set_busy(False, "Cancelled")
            self.log("Cancelled.")
            return False
        self.set_busy(False, f"{title}: {exc}")
        self.log(f"✖ {exc}")
        dlg = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.ERROR,
                                buttons=Gtk.ButtonsType.CLOSE, text=title)
        dlg.format_secondary_text(str(exc) or exc.__class__.__name__)
        dlg.run()
        dlg.destroy()
        return False

    def ask(self, title: str, text: str, ok: str = "Continue", destructive: bool = False) -> bool:
        dlg = Gtk.MessageDialog(transient_for=self, modal=True,
                                message_type=Gtk.MessageType.QUESTION, text=title)
        dlg.format_secondary_text(text)
        dlg.add_button("Cancel", Gtk.ResponseType.CANCEL)
        btn = dlg.add_button(ok, Gtk.ResponseType.OK)
        btn.get_style_context().add_class("destructive-action" if destructive else "suggested-action")
        resp = dlg.run()
        dlg.destroy()
        return resp == Gtk.ResponseType.OK

    def _open_folder(self, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        try:
            Gio.AppInfo.launch_default_for_uri(folder.as_uri(), None)
        except GLib.Error as e:
            self.log(f"Could not open folder: {e.message}")

    def _about(self) -> None:
        dlg = Gtk.AboutDialog(transient_for=self, modal=True)
        dlg.set_program_name(APP_NAME)
        dlg.set_version(__version__)
        dlg.set_comments("Open archives and install Linux apps from GitHub or any website.")
        dlg.set_authors([__author__])
        dlg.set_copyright(f"© {__author__}")
        dlg.set_license_type(Gtk.License.MIT_X11)
        dlg.set_logo_icon_name("interstellar")
        dlg.set_website("https://github.com/yeeboein/interstellar")
        dlg.run()
        dlg.destroy()

    # ------------------------------------------------------------------ archive page

    def _choose_archive(self) -> None:
        chooser = Gtk.FileChooserNative(title="Open Archive", transient_for=self,
                                        action=Gtk.FileChooserAction.OPEN, accept_label="Open")
        flt = Gtk.FileFilter()
        flt.set_name("Archives")
        for suffix in archive.ARCHIVE_SUFFIXES:
            flt.add_pattern("*" + suffix)
            flt.add_pattern("*" + suffix.upper())
        chooser.add_filter(flt)
        everything = Gtk.FileFilter()
        everything.set_name("All files")
        everything.add_pattern("*")
        chooser.add_filter(everything)
        if chooser.run() == Gtk.ResponseType.ACCEPT:
            self.open_path(Path(chooser.get_filename()))
        chooser.destroy()

    def open_path(self, path: Path) -> None:
        """Open a local file: archives are browsed, installable files are installed."""
        path = Path(path)
        kind = installer.kind_of(path) if path.is_file() else "unknown"
        if kind in ("appimage", "deb", "rpm", "pacman", "flatpak", "snap", "script", "binary"):
            self.stack.set_visible_child_name("archive")
            self._install_local(path)
            return
        self.stack.set_visible_child_name("archive")
        self.set_busy(True, f"Reading {path.name}…")
        in_background(lambda: archive.list_entries(path),
                      lambda entries: self._show_archive(path, entries),
                      lambda e: self.fail(e, "Could not open archive"))

    def _show_archive(self, path: Path, entries: list[archive.Entry]) -> bool:
        self.current_archive = path
        self.tree_store.clear()
        nodes: dict[str, Gtk.TreeIter] = {}
        total = 0

        def parent_for(parts: tuple[str, ...]):
            if not parts:
                return None
            key = "/".join(parts)
            if key not in nodes:
                nodes[key] = self.tree_store.append(parent_for(parts[:-1]),
                                                    ["folder", parts[-1], ""])
            return nodes[key]

        for e in sorted(entries, key=lambda e: e.name):
            parts = tuple(p for p in e.name.split("/") if p and p != ".")
            if not parts:
                continue
            if e.is_dir:
                parent_for(parts)
                continue
            total += e.size
            icon = ("emblem-symbolic-link" if e.is_link else
                    "application-x-executable" if e.executable else "text-x-generic")
            self.tree_store.append(parent_for(parts[:-1]),
                                   [icon, parts[-1], archive.human_size(e.size) if e.size else ""])
        files = sum(1 for e in entries if not e.is_dir)
        self.archive_title.set_text(path.name)
        self.archive_sub.set_text(f"{files} files · {archive.human_size(total)} unpacked · "
                                  f"{archive.human_size(path.stat().st_size)} on disk")
        if len(nodes) <= 1:
            self.archive_tree.expand_all()
        else:
            self.archive_tree.expand_row(Gtk.TreePath.new_first(), False)
        self.archive_stack.set_visible_child_name("loaded")
        self.set_busy(False, f"Opened {path.name}")
        return False

    def _extract_to(self) -> None:
        chooser = Gtk.FileChooserNative(title="Extract To", transient_for=self,
                                        action=Gtk.FileChooserAction.SELECT_FOLDER,
                                        accept_label="Extract Here")
        if chooser.run() == Gtk.ResponseType.ACCEPT:
            base = Path(chooser.get_filename())
            self._extract(base / archive.default_extract_dir(self.current_archive).name)
        chooser.destroy()

    def _extract(self, dest: Optional[Path]) -> None:
        src = self.current_archive
        if not src:
            return
        dest = dest or archive.default_extract_dir(src)
        self.set_busy(True, f"Extracting to {dest}…")
        self.set_progress(0)

        def progress(frac, name):
            GLib.idle_add(self.set_progress, frac, name)

        def done(_):
            self.set_busy(False, f"Extracted to {dest}")
            self.log(f"✔ Extracted {src.name} → {dest}")
            self._open_folder(dest)
            return False

        in_background(lambda: archive.extract(src, dest, progress), done,
                      lambda e: self.fail(e, "Extraction failed"))

    # ------------------------------------------------------------------ install flows

    def _install_local(self, path: Optional[Path], meta: Optional[dict] = None) -> None:
        if path is None or self.busy:
            return
        meta = meta or {}
        kind = installer.kind_of(path)
        if kind == "script":
            if self.ask("Run installer script?",
                        f"{path.name} is a script that can change anything your user account can. "
                        "Only run it if you trust where it came from.\n\nIt will open in a "
                        "terminal window.", "Run Script", destructive=True):
                try:
                    installer.run_script_in_terminal(path)
                    self.log(f"Started {path.name} in a terminal")
                except (installer.InstallError, OSError) as e:
                    self.fail(e, "Could not run script")
            return
        if kind == "unknown":
            self.fail(installer.InstallError(f"{path.name} isn't an app format Interstellar "
                                             "knows how to install."), "Can't install this file")
            return
        name = meta.get("name") or installer.guess_app_name(path.name)
        self.log_expander.set_expanded(True)
        self.set_busy(True, f"Installing {name}…")
        self.set_progress(None)

        def progress(frac, text):
            GLib.idle_add(self.set_progress, frac, text)

        in_background(lambda: installer.install(path, self.bg_log, name=name,
                                                source=meta.get("source", str(path)),
                                                version=meta.get("version", ""), progress=progress),
                      self._installed_ok, lambda e: self.fail(e, "Installation failed"))

    def _installed_ok(self, rec: dict) -> bool:
        self.set_busy(False, f"{rec['name']} is installed")
        self.refresh_installed()
        can_launch = bool(rec.get("exec") or rec.get("desktop_id"))
        dlg = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.INFO,
                                text=f"{rec['name']} is installed")
        dlg.format_secondary_text("You can find it in your applications menu and on the "
                                  "Installed tab." if can_launch else
                                  "You can manage it on the Installed tab.")
        dlg.add_button("Close", Gtk.ResponseType.CLOSE)
        if can_launch:
            dlg.add_button("Launch", Gtk.ResponseType.OK).get_style_context().add_class("suggested-action")
        if dlg.run() == Gtk.ResponseType.OK:
            self._launch(rec)
        dlg.destroy()
        return False

    def _download(self, asset: net.Asset, dest_dir: Path, then: Callable[[Path], None]) -> None:
        self.set_busy(True, f"Downloading {asset.name}…", cancellable=True)
        self.set_progress(0)
        cancel = self.cancel_event
        self.log(f"Downloading {asset.url}")

        def progress(done, total):
            if total:
                GLib.idle_add(self.set_progress, done / total,
                              f"{archive.human_size(done)} of {archive.human_size(total)}")
            else:
                GLib.idle_add(self.set_progress, None, archive.human_size(done))

        def finished(path: Path):
            self.set_busy(False, f"Downloaded {path.name}")
            self.log(f"Saved {path}")
            then(path)
            return False

        name = asset.name if "/" not in asset.name and asset.name.strip() else None
        in_background(lambda: net.download(asset.url, dest_dir, progress, cancel, filename=name),
                      finished, lambda e: self.fail(e, "Download failed"))

    def download_and_install(self, asset: net.Asset, meta: dict) -> None:
        if asset.kind == "Tar archive" and asset.name.startswith("Source code"):
            self.fail(installer.InstallError(
                "This project publishes only source code, which has to be built before it can "
                "be installed. Use “Download Only” to get it."), "Can't install source code")
            return
        meta = dict(meta)
        self._download(asset, paths.download_dir(), lambda p: self._install_local(p, meta))

    def download_only(self, asset: net.Asset) -> None:
        def after(path: Path):
            if archive.is_archive_name(path.name) and installer.kind_of(path) == "archive":
                if self.ask("Download finished", f"Saved {path.name} to {path.parent}.\n\n"
                            "Open the archive now?", "Open Archive"):
                    self.open_path(path)
            else:
                self._open_folder(path.parent)

        self._download(asset, paths.user_downloads(), after)

    # ------------------------------------------------------------------ github / web

    def github_search(self, text: Optional[str] = None) -> None:
        if text is not None:
            self.gh_entry.set_text(text)
        text = self.gh_entry.get_text()
        repo = net.parse_github(text)
        if not repo:
            self.fail(net.NetError("Enter a repository like “owner/name” or a github.com link."),
                      "Not a GitHub repository")
            return
        self.stack.set_visible_child_name("github")
        self.set_busy(True, f"Looking up {repo[0]}/{repo[1]} on GitHub…")
        self.gh_repo = repo
        in_background(lambda: net.github_releases(*repo), self._show_releases,
                      lambda e: self.fail(e, "Could not get releases"))

    def _show_releases(self, releases: list[net.Release]) -> bool:
        self.gh_data = releases
        self.gh_releases.remove_all()
        for r in releases:
            self.gh_releases.append_text(r.label + (f"   ·   {r.published}" if r.published else ""))
        # Prefer the newest stable release that actually ships files.
        best = next((i for i, r in enumerate(releases) if not r.prerelease and r.assets), 0)
        self.gh_releases.set_active(best)
        self.set_busy(False, f"Found {len(releases)} release(s) for {'/'.join(self.gh_repo)}")
        return False

    def _on_release_changed(self, combo: Gtk.ComboBoxText) -> None:
        i = combo.get_active()
        if i < 0 or i >= len(self.gh_data):
            return
        rel = self.gh_data[i]
        assets = list(rel.assets)
        if rel.source_url:
            assets.append(net.Asset(f"Source code ({rel.tag}).tar.gz", rel.source_url, 0, -10,
                                    "Tar archive"))
        owner, repo = self.gh_repo
        name = net.re.sub(r"[-_.]?(releases?|desktop|app)$", "", repo, flags=net.re.I) or owner
        meta = {"name": name.replace("-", " ").replace("_", " ").title(),
                "source": f"https://github.com/{owner}/{repo}", "version": rel.tag}
        self.gh_panel.set_assets(assets, meta)
        if not rel.assets:
            self.gh_panel.hint.set_text("This release has no ready-made downloads, only source code.")

    def web_search(self, text: Optional[str] = None) -> None:
        if text is not None:
            self.web_entry.set_text(text)
        raw = self.web_entry.get_text()
        if net.parse_github(raw) and "github.com" in raw and "/releases/download/" not in raw:
            self.github_search(raw)
            return
        try:
            url = net.normalize_url(raw)
        except net.NetError as e:
            self.fail(e, "Invalid address")
            return
        self.stack.set_visible_child_name("web")
        self.set_busy(True, f"Checking {url}…")

        def work():
            final, ctype, size, filename = net.head_info(url)
            if ctype in ("text/html", "application/xhtml+xml") and not net.looks_installable(final):
                page_url, html = net.fetch_text(final)
                return net.find_download_links(page_url, html), page_url
            return net.rank_assets([net.Asset(filename, final, size)]), final

        def done(result):
            assets, page = result
            host = net.urllib.parse.urlparse(page).hostname or page
            self.web_panel.set_assets(assets, {"source": page})
            if not assets:
                self.web_panel.hint.set_text("No downloadable app files were found on that page. "
                                             "Try pasting the download link itself.")
            self.set_busy(False, f"Found {len(assets)} file(s) on {host}")
            return False

        in_background(work, done, lambda e: self.fail(e, "Could not load that address"))

    # ------------------------------------------------------------------ installed page

    def _on_page_changed(self, *_):
        if self.stack.get_visible_child_name() == "installed":
            self.refresh_installed()

    def refresh_installed(self) -> None:
        for child in self.installed_list.get_children():
            self.installed_list.remove(child)
        records = sorted(installer.load_registry(), key=lambda r: r.get("name", "").lower())
        for rec in records:
            self.installed_list.add(self._installed_row(rec))
        self.installed_list.show_all()

    def _installed_row(self, rec: dict) -> Gtk.Widget:
        row = Gtk.ListBoxRow()
        box = Gtk.Box(spacing=12)
        box.set_border_width(10)
        icon_path = next((f for f in rec.get("files", []) if "/icons/" in f and Path(f).exists()), None)
        if icon_path:
            try:
                from gi.repository import GdkPixbuf
                pb = GdkPixbuf.Pixbuf.new_from_file_at_size(icon_path, 40, 40)
                img = Gtk.Image.new_from_pixbuf(pb)
            except GLib.Error:
                img = Gtk.Image.new_from_icon_name("application-x-executable", Gtk.IconSize.DIALOG)
        else:
            img = Gtk.Image.new_from_icon_name("application-x-executable", Gtk.IconSize.DIALOG)
        img.set_pixel_size(40)
        box.pack_start(img, False, False, 0)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, valign=Gtk.Align.CENTER)
        text.pack_start(_label(rec.get("name", "?"), "app-row-title"), False, False, 0)
        bits = [rec.get("kind", "").upper()]
        if rec.get("version"):
            bits.append(rec["version"])
        bits.append(f"installed {rec.get('installed_at', '')}")
        sub = _label(" · ".join(bits), "hero-sub")
        text.pack_start(sub, False, False, 0)
        if rec.get("source"):
            src = _label(rec["source"], "hero-sub")
            src.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
            text.pack_start(src, False, False, 0)
        box.pack_start(text, True, True, 0)

        if rec.get("exec") or rec.get("desktop_id"):
            launch = Gtk.Button(label="Open", valign=Gtk.Align.CENTER)
            launch.connect("clicked", lambda *_: self._launch(rec))
            box.pack_start(launch, False, False, 0)
        folder = next((Path(f) for f in rec.get("files", [])
                       if Path(f).is_dir() or f.endswith(".AppImage")), None)
        if folder:
            fbtn = Gtk.Button.new_from_icon_name("folder-symbolic", Gtk.IconSize.BUTTON)
            fbtn.set_valign(Gtk.Align.CENTER)
            fbtn.set_tooltip_text("Show files")
            fbtn.connect("clicked", lambda *_: self._open_folder(folder if folder.is_dir() else folder.parent))
            box.pack_start(fbtn, False, False, 0)
        rm = Gtk.Button(label="Uninstall", valign=Gtk.Align.CENTER)
        rm.get_style_context().add_class("destructive-action")
        rm.connect("clicked", lambda *_: self._uninstall(rec))
        box.pack_start(rm, False, False, 0)
        row.add(box)
        return row

    def _launch(self, rec: dict) -> None:
        try:
            installer.launch(rec)
            self.status.set_text(f"Launched {rec.get('name')}")
        except (installer.InstallError, OSError) as e:
            self.fail(e, "Could not launch app")

    def _uninstall(self, rec: dict) -> None:
        if self.busy or not self.ask(f"Uninstall {rec.get('name')}?",
                                     "The app and the shortcuts Interstellar created for it "
                                     "will be removed.", "Uninstall", destructive=True):
            return
        self.log_expander.set_expanded(True)
        self.set_busy(True, f"Uninstalling {rec.get('name')}…")

        def done(_):
            self.set_busy(False, f"{rec.get('name')} was uninstalled")
            self.refresh_installed()
            return False

        def failed(exc):
            self.fail(exc, "Uninstall failed")
            self.refresh_installed()

        in_background(lambda: installer.uninstall(rec, self.bg_log), done, failed)

    # ------------------------------------------------------------------ drag and drop

    def _on_drop(self, _widget, _ctx, _x, _y, data, _info, _time):
        uris = data.get_uris() or []
        if not uris:
            text = data.get_text()
            uris = [text.strip()] if text else []
        for uri in uris[:1]:
            self.open_target(uri)

    def open_target(self, target: str) -> None:
        """Open a file path, file:// URI, GitHub repo or web URL."""
        if target.startswith("file://"):
            self.open_path(Path(Gio.File.new_for_uri(target).get_path()))
        elif target.startswith(("http://", "https://")) or net.parse_github(target) and not Path(target).exists():
            if net.parse_github(target) and "/releases/download/" not in target:
                self.github_search(target)
            else:
                self.web_search(target)
        else:
            self.open_path(Path(target).expanduser())
