"""Main Interstellar window (GTK 3)."""

from __future__ import annotations

import threading
import time
import traceback
from pathlib import Path
from typing import Callable, Optional

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk, Pango  # noqa: E402

from interstellar import (APP_NAME, __author__, __version__, archive, builder,  # noqa: E402
                          installer, integration, net, paths, selfupdate, updates)
from interstellar.ui.style import CSS  # noqa: E402

KNOWN_ERRORS = (net.NetError, installer.InstallError, archive.ArchiveError, net.Cancelled,
                selfupdate.SelfUpdateError)


# =========================================================================== helpers


def _once(fn: Callable, arg) -> bool:
    fn(arg)
    return False  # never let GLib repeat the callback


def in_background(work: Callable, done: Callable = None, error: Callable = None) -> None:
    """Run *work* in a thread; call *done(result)* or *error(exc)* on the GTK main loop."""

    def runner():
        try:
            result = work()
        except BaseException as exc:  # noqa: BLE001 - reported to the user
            if not isinstance(exc, KNOWN_ERRORS):
                traceback.print_exc()
            if error:
                GLib.idle_add(_once, error, exc)
            return
        if done:
            GLib.idle_add(_once, done, result)

    threading.Thread(target=runner, daemon=True).start()


def icon(*names: str) -> str:
    theme = Gtk.IconTheme.get_default()
    for n in names:
        if theme.has_icon(n):
            return n
    return names[-1]


def label(text: str = "", *css: str, xalign: float = 0.0, wrap: bool = False,
          ellipsize: bool = False) -> Gtk.Label:
    lbl = Gtk.Label(label=text, xalign=xalign)
    lbl.set_line_wrap(wrap)
    if wrap:
        lbl.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
    if ellipsize:
        lbl.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
    for c in css:
        lbl.get_style_context().add_class(c)
    return lbl


def button(text: str, icon_name: Optional[str] = None, *css: str) -> Gtk.Button:
    btn = Gtk.Button()
    box = Gtk.Box(spacing=7, halign=Gtk.Align.CENTER)
    if icon_name:
        box.pack_start(Gtk.Image.new_from_icon_name(icon_name, Gtk.IconSize.BUTTON), False, False, 0)
    btn.text_label = Gtk.Label(label=text)
    box.pack_start(btn.text_label, False, False, 0)
    btn.add(box)
    for c in css:
        btn.get_style_context().add_class(c)
    return btn


def css_box(orientation=Gtk.Orientation.VERTICAL, spacing=0, *css: str, **kw) -> Gtk.Box:
    box = Gtk.Box(orientation=orientation, spacing=spacing, **kw)
    for c in css:
        box.get_style_context().add_class(c)
    return box


def pill(text: str, kind: str = "") -> Gtk.Label:
    lbl = label(text, "pill", *([kind] if kind else []))
    lbl.set_valign(Gtk.Align.CENTER)
    return lbl


def _logo_file() -> Optional[Path]:
    cand = Path(__file__).resolve().parent.parent.parent / "data" / "interstellar.svg"
    return cand if cand.is_file() else None


def logo_pixbuf(size: int) -> Optional[GdkPixbuf.Pixbuf]:
    f = _logo_file()
    if f:
        try:
            return GdkPixbuf.Pixbuf.new_from_file_at_size(str(f), size, size)
        except GLib.Error:
            pass
    try:
        return Gtk.IconTheme.get_default().load_icon("interstellar", size, 0)
    except GLib.Error:
        return None


def logo_image(size: int) -> Gtk.Image:
    pb = logo_pixbuf(size)
    if pb:
        return Gtk.Image.new_from_pixbuf(pb)
    img = Gtk.Image.new_from_icon_name("application-x-executable", Gtk.IconSize.DIALOG)
    img.set_pixel_size(size)
    return img


def app_icon_image(rec: dict, size: int = 40) -> Gtk.Image:
    icon_path = next((f for f in rec.get("files", []) if "/icons/" in f and Path(f).exists()), None)
    if icon_path:
        try:
            return Gtk.Image.new_from_pixbuf(
                GdkPixbuf.Pixbuf.new_from_file_at_size(icon_path, size, size))
        except GLib.Error:
            pass
    img = Gtk.Image.new_from_icon_name(icon("application-x-executable"), Gtk.IconSize.DIALOG)
    img.set_pixel_size(size)
    return img


KIND_ICONS = {
    "AppImage": ("application-x-executable-symbolic", "application-x-executable"),
    "Installer script": ("utilities-terminal-symbolic", "text-x-script"),
    "File": ("text-x-generic-symbolic", "text-x-generic"),
}
PACKAGE_ICON = ("package-x-generic-symbolic", "package-x-generic")


def kind_badge(kind: str, size: int = 22) -> Gtk.Widget:
    box = css_box(Gtk.Orientation.VERTICAL, 0, "kind-badge", valign=Gtk.Align.CENTER)
    img = Gtk.Image.new_from_icon_name(icon(*KIND_ICONS.get(kind, PACKAGE_ICON)),
                                       Gtk.IconSize.LARGE_TOOLBAR)
    img.set_pixel_size(size)
    box.pack_start(img, False, False, 0)
    return box


def scrolled(child: Gtk.Widget, card: bool = False) -> Gtk.ScrolledWindow:
    sc = Gtk.ScrolledWindow(vexpand=True)
    sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    if card:
        sc.get_style_context().add_class("card-scroll")
    sc.add(child)
    return sc


def ago(ts: float) -> str:
    if not ts:
        return "never"
    mins = int((time.time() - ts) / 60)
    if mins < 1:
        return "just now"
    if mins < 60:
        return f"{mins} min ago"
    if mins < 60 * 24:
        return f"{mins // 60} h ago"
    return f"{mins // (60 * 24)} days ago"


def plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


# =========================================================================== asset list


class AssetRow(Gtk.ListBoxRow):
    def __init__(self, asset: net.Asset):
        super().__init__()
        self.asset = asset
        box = Gtk.Box(spacing=14)
        box.set_border_width(12)
        box.pack_start(kind_badge(asset.kind), False, False, 0)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, valign=Gtk.Align.CENTER)
        text.pack_start(label(asset.name, "row-title", ellipsize=True), False, False, 0)
        sub = asset.kind + (f"  ·  {archive.human_size(asset.size)}" if asset.size else "")
        text.pack_start(label(sub, "row-sub"), False, False, 0)
        box.pack_start(text, True, True, 0)
        if asset.recommended:
            box.pack_end(pill("★ Best match", "best"), False, False, 0)
        elif asset.score < 0 and not asset.name.startswith("Source code"):
            box.pack_end(pill("Other system", "warn"), False, False, 0)
            self.get_style_context().add_class("other-system")
        self.add(box)


class AssetPanel(Gtk.Box):
    """A list of downloadable files with Install / Download buttons."""

    def __init__(self, window: "MainWindow"):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.win = window
        self.meta: dict = {}
        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.list.get_style_context().add_class("cards")
        self.list.connect("row-activated", lambda *_: self._install())
        self.list.connect("row-selected", lambda *_: self.update_buttons())
        self.placeholder = label("", "dim", xalign=0.5, wrap=True)
        self.placeholder.set_justify(Gtk.Justification.CENTER)
        self.placeholder.set_margin_top(40)
        self.placeholder.show()
        self.list.set_placeholder(self.placeholder)
        self.pack_start(scrolled(self.list), True, True, 0)

        bar = Gtk.Box(spacing=10)
        self.hint = label("", "dim", wrap=True)
        bar.pack_start(self.hint, True, True, 0)
        self.download_btn = button("Download Only", icon("folder-download-symbolic", "document-save-symbolic"))
        self.download_btn.connect("clicked", lambda *_: self._download())
        self.install_btn = button("Install", icon("system-software-install-symbolic", "list-add-symbolic"), "primary")
        self.install_btn.connect("clicked", lambda *_: self._install())
        bar.pack_end(self.install_btn, False, False, 0)
        bar.pack_end(self.download_btn, False, False, 0)
        self.pack_start(bar, False, False, 0)
        self.update_buttons()

    def set_placeholder(self, text: str) -> None:
        self.placeholder.set_text(text)

    def set_assets(self, assets: list[net.Asset], meta: dict) -> None:
        self.meta = meta
        for child in self.list.get_children():
            self.list.remove(child)
        for a in assets:
            self.list.add(AssetRow(a))
        self.list.show_all()
        first = self.list.get_row_at_index(0)
        if first:
            self.list.select_row(first)
        rec = next((a for a in assets if a.recommended), None)
        if rec:
            self.hint.set_text(f"★ {rec.name} is the best match for your computer.")
        elif assets:
            self.hint.set_text("No obvious match for your system – pick a file.")
        else:
            self.hint.set_text("")
        self.update_buttons()

    def selected(self) -> Optional[net.Asset]:
        row = self.list.get_selected_row()
        return row.asset if row else None

    def update_buttons(self) -> None:
        a = self.selected()
        ok = a is not None and not self.win.busy
        self.install_btn.set_sensitive(ok)
        self.download_btn.set_sensitive(ok)
        self.install_btn.text_label.set_text(
            "Build & Install" if a is not None and a.name.startswith("Source code") else "Install")

    def _install(self) -> None:
        a = self.selected()
        if a and not self.win.busy:
            self.win.download_and_install(a, self.meta)

    def _download(self) -> None:
        a = self.selected()
        if a and not self.win.busy:
            self.win.download_only(a)


# =========================================================================== main window

PAGES = [
    # id, title, icons, sidebar section heading
    ("open", "Open File", ("document-open-symbolic",), "INSTALL"),
    ("github", "GitHub", ("system-software-install-symbolic", "emblem-downloads-symbolic"), None),
    ("web", "Website", ("web-browser-symbolic", "network-workgroup-symbolic"), None),
    ("installed", "Installed", ("view-app-grid-symbolic", "view-grid-symbolic", "view-list-symbolic"), "LIBRARY"),
    ("updates", "Update Apps", ("software-update-available-symbolic", "view-refresh-symbolic"), None),
    ("settings", "Settings", ("emblem-system-symbolic", "preferences-system-symbolic"), "INTERSTELLAR"),
]
SUBTITLES = {
    "open": "Install apps and open archives", "github": "Install from GitHub releases",
    "web": "Install from any website", "installed": "Your apps", "updates": "Keep your apps fresh",
    "settings": "Update or uninstall Interstellar",
}


class MainWindow(Gtk.ApplicationWindow):
    def __init__(self, app: Gtk.Application):
        super().__init__(application=app, title=APP_NAME)
        self.set_default_size(1060, 720)
        self.set_icon_name("interstellar")
        pb = logo_pixbuf(128)
        if pb:
            self.set_icon(pb)
        self.get_style_context().add_class("interstellar")
        self.busy = False
        self.cancel_event: Optional[threading.Event] = None
        self.current_archive: Optional[Path] = None
        self.available_updates: list[updates.Update] = []
        self.self_update_info: Optional[dict] = None
        self._toast_timer = 0
        self._toast_cb: Optional[Callable] = None

        Gtk.Settings.get_default().set_property("gtk-application-prefer-dark-theme", True)
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), provider,
                                                 Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        self.header = Gtk.HeaderBar(show_close_button=True)
        self.header.set_title(APP_NAME)
        menu_btn = Gtk.MenuButton()
        menu_btn.add(Gtk.Image.new_from_icon_name("open-menu-symbolic", Gtk.IconSize.BUTTON))
        menu = Gtk.Menu()
        for text, cb in (("Update Apps…", lambda *_: self.show_page("updates")),
                         ("Update Interstellar…", lambda *_: (self.show_page("settings"), self.check_self_update())),
                         ("Settings", lambda *_: self.show_page("settings")),
                         (None, None),
                         ("Open Downloads Folder", lambda *_: self.open_folder(paths.user_downloads())),
                         ("Open Apps Folder", lambda *_: self.open_folder(paths.apps_dir())),
                         (None, None),
                         ("About Interstellar", lambda *_: self.about())):
            item = Gtk.SeparatorMenuItem() if text is None else Gtk.MenuItem(label=text)
            if cb:
                item.connect("activate", cb)
            menu.append(item)
        menu.show_all()
        menu_btn.set_popup(menu)
        self.header.pack_end(menu_btn)
        self.set_titlebar(self.header)

        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE,
                               transition_duration=160)
        builders = {"open": self._build_open_page, "github": self._build_github_page,
                    "web": self._build_web_page, "installed": self._build_installed_page,
                    "updates": self._build_updates_page, "settings": self._build_settings_page}
        for pid, *_ in PAGES:
            self.stack.add_named(builders[pid](), pid)

        main = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        main.pack_start(self.stack, True, True, 0)
        main.pack_start(self._build_log(), False, False, 0)
        main.pack_start(self._build_statusbar(), False, False, 0)
        body = Gtk.Box()
        body.pack_start(self._build_sidebar(), False, False, 0)
        body.pack_start(main, True, True, 0)
        overlay = Gtk.Overlay()
        overlay.add(body)
        overlay.add_overlay(self._build_toast())
        self.add(overlay)

        self.drag_dest_set(Gtk.DestDefaults.ALL, [], Gdk.DragAction.COPY)
        self.drag_dest_add_uri_targets()
        self.connect("drag-data-received", self._on_drop)
        self.connect("drag-motion", self._on_drag_motion)
        self.connect("drag-leave", lambda *_: self.dropzone.get_style_context().remove_class("drag-over"))
        self.show_page("open")

    # ================================================================== layout pieces

    def _build_sidebar(self) -> Gtk.Widget:
        side = css_box(Gtk.Orientation.VERTICAL, 0, "sidebar")
        side.set_size_request(236, -1)
        brand = Gtk.Box(spacing=12)
        brand.set_margin_top(22)
        brand.set_margin_bottom(10)
        brand.set_margin_start(22)
        brand.pack_start(logo_image(46), False, False, 0)
        names = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER)
        names.pack_start(label(APP_NAME, "brand-name"), False, False, 0)
        names.pack_start(label(f"by {__author__}", "brand-by"), False, False, 0)
        brand.pack_start(names, False, False, 0)
        side.pack_start(brand, False, False, 0)

        self.nav_rows: dict[str, Gtk.ListBoxRow] = {}
        self.nav_lists: list[Gtk.ListBox] = []
        current: Optional[Gtk.ListBox] = None
        for pid, title, icons, section in PAGES:
            if section:
                side.pack_start(label(section, "section"), False, False, 0)
                current = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
                current.connect("row-activated", lambda _l, row: self.show_page(row.page_id))
                self.nav_lists.append(current)
                side.pack_start(current, False, False, 0)
            row = Gtk.ListBoxRow()
            row.page_id = pid
            box = Gtk.Box(spacing=12)
            box.pack_start(Gtk.Image.new_from_icon_name(icon(*icons), Gtk.IconSize.MENU), False, False, 0)
            box.pack_start(label(title), True, True, 0)
            if pid == "updates":
                self.update_badge = label("0", "badge", xalign=0.5)
                self.update_badge.set_valign(Gtk.Align.CENTER)
                self.update_badge.set_no_show_all(True)
                box.pack_end(self.update_badge, False, False, 0)
            row.add(box)
            current.add(row)
            self.nav_rows[pid] = row

        side.pack_start(Gtk.Box(), True, True, 0)
        foot = label(f"Version {__version__}", "sidebar-footer")
        foot.set_margin_start(26)
        foot.set_margin_bottom(16)
        side.pack_start(foot, False, False, 0)
        return side

    def _page(self, title: str, subtitle: str, icon_names: tuple[str, ...]) -> Gtk.Box:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        page.set_border_width(24)
        hero = css_box(Gtk.Orientation.HORIZONTAL, 18, "hero")
        img = Gtk.Image.new_from_icon_name(icon(*icon_names), Gtk.IconSize.DIALOG)
        img.set_pixel_size(40)
        hero.pack_start(img, False, False, 0)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, valign=Gtk.Align.CENTER)
        text.pack_start(label(title, "hero-title"), False, False, 0)
        text.pack_start(label(subtitle, "hero-sub", wrap=True), False, False, 0)
        hero.pack_start(text, True, True, 0)
        page.pack_start(hero, False, False, 0)
        return page

    def _build_log(self) -> Gtk.Widget:
        self.log_buffer = Gtk.TextBuffer()
        self.log_view = Gtk.TextView(buffer=self.log_buffer, editable=False, cursor_visible=False,
                                     wrap_mode=Gtk.WrapMode.WORD_CHAR)
        self.log_view.get_style_context().add_class("log-view")
        self.log_view.set_border_width(10)
        sc = Gtk.ScrolledWindow()
        sc.set_min_content_height(150)
        sc.add(self.log_view)
        box = css_box(Gtk.Orientation.VERTICAL, 0, "log-box")
        box.pack_start(sc, True, True, 0)
        self.log_revealer = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.SLIDE_UP)
        self.log_revealer.add(box)
        return self.log_revealer

    def _build_statusbar(self) -> Gtk.Widget:
        bar = css_box(Gtk.Orientation.HORIZONTAL, 12, "statusbar")
        self.spinner = Gtk.Spinner()
        self.status = label("Ready")
        self.status.set_ellipsize(Pango.EllipsizeMode.END)
        self.progress = Gtk.ProgressBar(valign=Gtk.Align.CENTER, show_text=True)
        self.progress.set_size_request(260, -1)
        self.progress.set_no_show_all(True)
        self.cancel_btn = button("Cancel")
        self.cancel_btn.connect("clicked", lambda *_: self.cancel_event and self.cancel_event.set())
        self.cancel_btn.set_no_show_all(True)
        self.log_toggle = Gtk.ToggleButton()
        self.log_toggle.add(Gtk.Label(label="Details"))
        self.log_toggle.connect("toggled", lambda b: self.log_revealer.set_reveal_child(b.get_active()))
        bar.pack_start(self.spinner, False, False, 0)
        bar.pack_start(self.status, True, True, 0)
        bar.pack_end(self.log_toggle, False, False, 0)
        bar.pack_end(self.cancel_btn, False, False, 0)
        bar.pack_end(self.progress, False, False, 0)
        return bar

    def _build_toast(self) -> Gtk.Widget:
        self.toast_revealer = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN,
                                           halign=Gtk.Align.CENTER, valign=Gtk.Align.START)
        self.toast_revealer.set_margin_top(14)
        self.toast_revealer.set_margin_start(236)  # centre over the content, not the sidebar
        box = css_box(Gtk.Orientation.HORIZONTAL, 12, "toast")
        self.toast_label = label("")
        self.toast_action = button("", None, "primary")
        self.toast_action.set_no_show_all(True)
        self.toast_action.connect("clicked", self._on_toast_action)
        close = Gtk.Button.new_from_icon_name("window-close-symbolic", Gtk.IconSize.MENU)
        close.get_style_context().add_class("flat-icon")
        close.connect("clicked", lambda *_: self.toast_revealer.set_reveal_child(False))
        box.pack_start(self.toast_label, False, False, 0)
        box.pack_start(self.toast_action, False, False, 0)
        box.pack_start(close, False, False, 0)
        self.toast_revealer.add(box)
        return self.toast_revealer

    # ================================================================== pages

    def _build_open_page(self) -> Gtk.Widget:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.set_border_width(24)
        self.open_stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE,
                                    transition_duration=200)

        zone_event = Gtk.EventBox()
        zone_event.connect("button-release-event", lambda *_: self.choose_file())
        zone = css_box(Gtk.Orientation.VERTICAL, 14, "dropzone")
        self.dropzone = zone
        inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, valign=Gtk.Align.CENTER,
                        halign=Gtk.Align.CENTER, vexpand=True)
        inner.pack_start(logo_image(120), False, False, 0)
        inner.pack_start(label("Drop an app or archive here", "drop-title", xalign=0.5), False, False, 0)
        sub = label("Install apps from .tar.gz, AppImage, .deb or .rpm files – or open\n"
                    "any archive to look inside and extract it.", "dim", xalign=0.5)
        sub.set_justify(Gtk.Justification.CENTER)
        inner.pack_start(sub, False, False, 0)
        pills = Gtk.Box(spacing=6, halign=Gtk.Align.CENTER)
        for p in (".tar.gz", ".gz.tar", ".tar.xz", ".zip", "AppImage", ".deb", ".rpm", "Flatpak"):
            pills.pack_start(pill(p), False, False, 0)
        inner.pack_start(pills, False, False, 4)
        browse = button("Choose File…", "document-open-symbolic", "primary")
        browse.set_halign(Gtk.Align.CENTER)
        browse.connect("clicked", lambda *_: self.choose_file())
        inner.pack_start(browse, False, False, 8)
        inner.pack_start(label("Tip: right-click a file in your file manager and choose "
                               "“Install with Interstellar”.", "faint", xalign=0.5), False, False, 0)
        zone.pack_start(inner, True, True, 0)
        zone_event.add(zone)
        self.open_stack.add_named(zone_event, "empty")

        loaded = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        head = css_box(Gtk.Orientation.HORIZONTAL, 16, "card")
        head.pack_start(kind_badge("Tar archive", 34), False, False, 0)
        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, valign=Gtk.Align.CENTER)
        self.archive_title = label("", "big-title", ellipsize=True)
        self.archive_sub = label("", "dim")
        info.pack_start(self.archive_title, False, False, 0)
        info.pack_start(self.archive_sub, False, False, 0)
        head.pack_start(info, True, True, 0)
        close = Gtk.Button.new_from_icon_name("window-close-symbolic", Gtk.IconSize.BUTTON)
        close.get_style_context().add_class("flat-icon")
        close.set_valign(Gtk.Align.START)
        close.set_tooltip_text("Close this archive")
        close.connect("clicked", lambda *_: self.open_stack.set_visible_child_name("empty"))
        head.pack_end(close, False, False, 0)
        loaded.pack_start(head, False, False, 0)

        actions = Gtk.Box(spacing=10)
        self.install_archive_btn = button("Install as App", icon("system-software-install-symbolic", "list-add-symbolic"), "primary")
        self.install_archive_btn.set_tooltip_text("Install the program inside and add it to your app menu")
        self.install_archive_btn.connect("clicked", lambda *_: self.install_local(self.current_archive))
        self.extract_here_btn = button("Extract Here", "folder-symbolic")
        self.extract_here_btn.connect("clicked", lambda *_: self.extract(None))
        self.extract_to_btn = button("Extract To…", "folder-open-symbolic")
        self.extract_to_btn.connect("clicked", lambda *_: self.extract_to())
        for w in (self.install_archive_btn, self.extract_here_btn, self.extract_to_btn):
            actions.pack_start(w, False, False, 0)
        loaded.pack_start(actions, False, False, 0)

        self.tree_store = Gtk.TreeStore(str, str, str)
        tree = Gtk.TreeView(model=self.tree_store)
        col = Gtk.TreeViewColumn("Contents")
        ir, tr = Gtk.CellRendererPixbuf(), Gtk.CellRendererText()
        tr.set_padding(4, 5)
        col.pack_start(ir, False)
        col.pack_start(tr, True)
        col.add_attribute(ir, "icon-name", 0)
        col.add_attribute(tr, "text", 1)
        col.set_expand(True)
        tree.append_column(col)
        size_r = Gtk.CellRendererText(xalign=1)
        size_r.set_padding(12, 5)
        tree.append_column(Gtk.TreeViewColumn("Size", size_r, text=2))
        self.archive_tree = tree
        loaded.pack_start(scrolled(tree, card=True), True, True, 0)
        self.open_stack.add_named(loaded, "loaded")
        page.pack_start(self.open_stack, True, True, 0)
        return page

    POPULAR = [("Obsidian", "obsidianmd/obsidian-releases"), ("LocalSend", "localsend/localsend"),
               ("Neovim", "neovim/neovim"), ("Zed", "zed-industries/zed"),
               ("Heroic Games", "Heroic-Games-Launcher/HeroicGamesLauncher"),
               ("Joplin", "laurent22/joplin"), ("LazyGit", "jesseduffield/lazygit"),
               ("ripgrep", "BurntSushi/ripgrep"), ("bat", "sharkdp/bat"),
               ("Bitwarden", "bitwarden/clients"), ("Ollama", "ollama/ollama"),
               ("Kdenlive", "KDE/kdenlive")]

    def _build_github_page(self) -> Gtk.Widget:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        page.set_border_width(24)
        hero = css_box(Gtk.Orientation.VERTICAL, 12, "hero")
        top = Gtk.Box(spacing=14)
        img = Gtk.Image.new_from_icon_name(icon("system-software-install-symbolic", "emblem-downloads-symbolic"),
                                           Gtk.IconSize.DIALOG)
        img.set_pixel_size(34)
        top.pack_start(img, False, False, 0)
        titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        titles.pack_start(label("Install from GitHub", "hero-title"), False, False, 0)
        titles.pack_start(label("Search for an app by name, or paste any GitHub link – Interstellar "
                                "picks the right file and installs it.", "hero-sub", wrap=True), False, False, 0)
        top.pack_start(titles, True, True, 0)
        hero.pack_start(top, False, False, 0)
        row = Gtk.Box(spacing=10)
        self.gh_entry = Gtk.Entry(placeholder_text="Search apps (e.g. obsidian)  or paste a GitHub link",
                                  hexpand=True)
        self.gh_entry.get_style_context().add_class("hero-entry")
        self.gh_entry.set_icon_from_icon_name(Gtk.EntryIconPosition.PRIMARY, "system-search-symbolic")
        self.gh_entry.connect("activate", lambda *_: self.github_search())
        self.gh_btn = button("Search", "system-search-symbolic", "light")
        self.gh_btn.connect("clicked", lambda *_: self.github_search())
        row.pack_start(self.gh_entry, True, True, 0)
        row.pack_start(self.gh_btn, False, False, 0)
        hero.pack_start(row, False, False, 0)
        page.pack_start(hero, False, False, 0)

        self.gh_stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE,
                                  transition_duration=160)
        # home: popular apps
        home = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        home.pack_start(label("Popular apps", "card-title"), False, False, 0)
        flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=6,
                           column_spacing=8, row_spacing=8, homogeneous=True)
        for title, repo in self.POPULAR:
            chip = button(title, None, "chip")
            chip.set_tooltip_text(repo)
            chip.connect("clicked", lambda _b, r=repo: self.github_search(r))
            flow.add(chip)
        home.pack_start(flow, False, False, 0)
        tips = label("Tips:  paste a release link (…/releases/tag/v1.2) to get that exact version  ·  "
                     "paste a download link to install that file  ·  projects without a Linux "
                     "download can be built from source automatically.", "faint", wrap=True)
        tips.set_margin_top(10)
        home.pack_start(tips, False, False, 0)
        self.gh_stack.add_named(scrolled(home), "home")

        # search results
        results = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.gh_results_title = label("", "dim")
        results.pack_start(self.gh_results_title, False, False, 0)
        self.gh_results = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.gh_results.get_style_context().add_class("cards")
        self.gh_results.connect("row-activated", lambda _l, row: self.open_repo(*row.repo))
        results.pack_start(scrolled(self.gh_results), True, True, 0)
        self.gh_stack.add_named(results, "results")

        # one repository
        repo_view = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        card = css_box(Gtk.Orientation.HORIZONTAL, 16, "card", "repo-card")
        self.gh_back = Gtk.Button.new_from_icon_name("go-previous-symbolic", Gtk.IconSize.BUTTON)
        self.gh_back.get_style_context().add_class("flat-icon")
        self.gh_back.set_valign(Gtk.Align.START)
        self.gh_back.set_tooltip_text("Back to search results")
        self.gh_back.connect("clicked", lambda *_: self.gh_stack.set_visible_child_name("results"))
        self.gh_back.set_no_show_all(True)
        card.pack_start(self.gh_back, False, False, 0)
        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, valign=Gtk.Align.CENTER)
        self.gh_title = label("", "big-title", ellipsize=True)
        self.gh_desc = label("", "dim", wrap=True)
        self.gh_meta = label("", "faint")
        for w in (self.gh_title, self.gh_desc, self.gh_meta):
            info.pack_start(w, False, False, 0)
        card.pack_start(info, True, True, 0)
        act = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, valign=Gtk.Align.CENTER)
        self.gh_install_btn = button("Install", icon("system-software-install-symbolic", "list-add-symbolic"),
                                     "primary", "big-install")
        self.gh_install_btn.connect("clicked", lambda *_: self._gh_main_action())
        self.gh_install_note = label("", "faint", xalign=0.5)
        self.gh_install_note.set_max_width_chars(34)
        self.gh_install_note.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        act.pack_start(self.gh_install_btn, False, False, 0)
        act.pack_start(self.gh_install_note, False, False, 0)
        card.pack_end(act, False, False, 0)
        repo_view.pack_start(card, False, False, 0)

        self.gh_rel_row = Gtk.Box(spacing=10)
        self.gh_rel_row.pack_start(label("Version", "dim"), False, False, 0)
        self.gh_releases = Gtk.ComboBoxText(hexpand=True)
        self.gh_releases.connect("changed", self._on_release_changed)
        self.gh_rel_row.pack_start(self.gh_releases, True, True, 0)
        repo_view.pack_start(self.gh_rel_row, False, False, 0)
        repo_view.pack_start(label("All downloads", "card-title"), False, False, 0)
        self.gh_panel = AssetPanel(self)
        self.gh_panel.set_placeholder("This version has no downloadable files.")
        repo_view.pack_start(self.gh_panel, True, True, 0)
        self.gh_stack.add_named(repo_view, "repo")
        page.pack_start(self.gh_stack, True, True, 0)

        self.gh_data: list[net.Release] = []
        self.gh_repo: tuple[str, str] = ("", "")
        self.gh_action: Optional[Callable] = None
        return page

    def _build_web_page(self) -> Gtk.Widget:
        page = self._page("Install from any website",
                          "Paste a download link or a download page – Interstellar lists the "
                          "installable files it finds.",
                          ("web-browser-symbolic", "network-workgroup-symbolic"))
        row = Gtk.Box(spacing=10)
        self.web_entry = Gtk.Entry(placeholder_text="https://example.com/download", hexpand=True)
        self.web_entry.set_icon_from_icon_name(Gtk.EntryIconPosition.PRIMARY,
                                               icon("web-browser-symbolic", "network-workgroup-symbolic"))
        self.web_entry.connect("activate", lambda *_: self.web_search())
        self.web_btn = button("Find Downloads", "system-search-symbolic", "primary")
        self.web_btn.connect("clicked", lambda *_: self.web_search())
        row.pack_start(self.web_entry, True, True, 0)
        row.pack_start(self.web_btn, False, False, 0)
        page.pack_start(row, False, False, 0)
        self.web_panel = AssetPanel(self)
        self.web_panel.set_placeholder("Paste a link above to find downloads.")
        page.pack_start(self.web_panel, True, True, 0)
        return page

    def _build_installed_page(self) -> Gtk.Widget:
        page = self._page("Installed apps", "Everything you installed with Interstellar.",
                          ("view-app-grid-symbolic", "view-grid-symbolic", "view-list-symbolic"))
        self.installed_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.installed_list.get_style_context().add_class("cards")
        ph = label("Nothing installed yet.\nApps you install will show up here.", "dim", xalign=0.5)
        ph.set_justify(Gtk.Justification.CENTER)
        ph.set_margin_top(40)
        ph.show()
        self.installed_list.set_placeholder(ph)
        page.pack_start(scrolled(self.installed_list), True, True, 0)
        return page

    def _build_updates_page(self) -> Gtk.Widget:
        page = self._page("Update apps", "Check your apps from GitHub for new releases and update "
                          "them in one click.",
                          ("software-update-available-symbolic", "view-refresh-symbolic"))
        bar = Gtk.Box(spacing=10)
        self.updates_info = label("", "dim")
        bar.pack_start(self.updates_info, True, True, 0)
        self.check_updates_btn = button("Check for Updates", "view-refresh-symbolic")
        self.check_updates_btn.connect("clicked", lambda *_: self.check_app_updates())
        self.update_all_btn = button("Update All", icon("software-update-available-symbolic", "go-down-symbolic"), "primary")
        self.update_all_btn.connect("clicked", lambda *_: self.apply_updates(list(self.available_updates)))
        bar.pack_end(self.update_all_btn, False, False, 0)
        bar.pack_end(self.check_updates_btn, False, False, 0)
        page.pack_start(bar, False, False, 0)
        self.updates_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.updates_list.get_style_context().add_class("cards")
        self.updates_placeholder = label("", "dim", xalign=0.5, wrap=True)
        self.updates_placeholder.set_justify(Gtk.Justification.CENTER)
        self.updates_placeholder.set_margin_top(40)
        self.updates_placeholder.show()
        self.updates_list.set_placeholder(self.updates_placeholder)
        page.pack_start(scrolled(self.updates_list), True, True, 0)
        return page

    def _settings_row(self, title: str, sub: str, widget: Gtk.Widget) -> Gtk.Widget:
        row = Gtk.Box(spacing=14)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, valign=Gtk.Align.CENTER)
        text.pack_start(label(title, "row-title"), False, False, 0)
        text.pack_start(label(sub, "row-sub", wrap=True), False, False, 0)
        row.pack_start(text, True, True, 0)
        widget.set_valign(Gtk.Align.CENTER)
        row.pack_end(widget, False, False, 0)
        return row

    def _switch(self, key: str, default: bool) -> Gtk.Switch:
        sw = Gtk.Switch(active=bool(updates.load_state().get(key, default)))
        sw.connect("notify::active", lambda s, _p: updates.save_state(**{key: s.get_active()}))
        return sw

    def _build_settings_page(self) -> Gtk.Widget:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        page.set_border_width(24)

        card = css_box(Gtk.Orientation.VERTICAL, 16, "card")
        top = Gtk.Box(spacing=18)
        top.pack_start(logo_image(76), False, False, 0)
        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, valign=Gtk.Align.CENTER)
        info.pack_start(label(APP_NAME, "big-title"), False, False, 0)
        commit = selfupdate.installed_commit()
        info.pack_start(label(f"Version {__version__}" + (f"  ·  build {commit[:7]}" if commit else "")
                              + f"  ·  by {__author__}", "dim"), False, False, 0)
        where = selfupdate.install_root() or selfupdate.package_dir().parent
        info.pack_start(label(f"Installed in {where}", "faint", ellipsize=True), False, False, 0)
        top.pack_start(info, True, True, 0)
        card.pack_start(top, False, False, 0)
        upd_row = Gtk.Box(spacing=10)
        self.self_update_status = label("Check whether a newer Interstellar is available.", "dim", wrap=True)
        upd_row.pack_start(self.self_update_status, True, True, 0)
        self.self_check_btn = button("Check for Updates", "view-refresh-symbolic")
        self.self_check_btn.connect("clicked", lambda *_: self.check_self_update())
        self.self_update_btn = button("Update Interstellar", icon("software-update-available-symbolic", "go-down-symbolic"), "primary")
        self.self_update_btn.connect("clicked", lambda *_: self.apply_self_update())
        self.self_update_btn.set_no_show_all(True)
        upd_row.pack_end(self.self_update_btn, False, False, 0)
        upd_row.pack_end(self.self_check_btn, False, False, 0)
        card.pack_start(upd_row, False, False, 0)
        page.pack_start(card, False, False, 0)

        prefs = css_box(Gtk.Orientation.VERTICAL, 18, "card")
        prefs.pack_start(label("Preferences", "card-title"), False, False, 0)
        prefs.pack_start(self._settings_row(
            "Check for app updates automatically",
            "Look for new releases of your GitHub apps when Interstellar starts.",
            self._switch("auto_check_apps", True)), False, False, 0)
        prefs.pack_start(self._settings_row(
            "Check for Interstellar updates automatically",
            "Get notified when a new version of Interstellar is out.",
            self._switch("auto_check_self", True)), False, False, 0)
        tok_box = Gtk.Box(spacing=8)
        self.token_entry = Gtk.Entry(visibility=False, width_chars=28,
                                     placeholder_text="Paste token (optional)")
        if net.github_token():
            self.token_entry.set_text(net.github_token())
        save_tok = button("Save")
        save_tok.connect("clicked", lambda *_: self._save_token())
        tok_box.pack_start(self.token_entry, False, False, 0)
        tok_box.pack_start(save_tok, False, False, 0)
        prefs.pack_start(self._settings_row(
            "GitHub token",
            "Optional. Lifts GitHub's limit of 60 lookups per hour. Create one for free on GitHub "
            "under Settings → Developer settings → Personal access tokens – it needs no permissions.",
            tok_box), False, False, 0)
        fm = Gtk.Switch(active=integration.is_installed())
        fm.connect("notify::active", self._on_integration_toggled)
        prefs.pack_start(self._settings_row(
            "“Install with Interstellar” in right-click menus",
            "Adds the option to GNOME Files, Nemo, Caja, Dolphin, Thunar and “Open With” menus.",
            fm), False, False, 0)
        page.pack_start(prefs, False, False, 0)

        danger = css_box(Gtk.Orientation.VERTICAL, 12, "card", "danger-card")
        rm = button("Uninstall Interstellar…", "user-trash-symbolic", "danger")
        rm.connect("clicked", lambda *_: self.uninstall_self())
        danger.pack_start(self._settings_row(
            "Uninstall Interstellar",
            "Remove Interstellar from this computer. You choose whether to keep the apps you "
            "installed with it.", rm), False, False, 0)
        page.pack_start(danger, False, False, 0)
        return scrolled(page)

    # ================================================================== navigation

    def show_page(self, pid: str) -> None:
        self.stack.set_visible_child_name(pid)
        row = self.nav_rows[pid]
        for lst in self.nav_lists:
            if row.get_parent() is lst:
                lst.select_row(row)
            else:
                lst.unselect_all()
        self.header.set_title(next(t for p, t, *_ in PAGES if p == pid))
        self.header.set_subtitle(SUBTITLES.get(pid, ""))
        if pid == "installed":
            self.refresh_installed()
        elif pid == "updates":
            self.refresh_updates()

    def after_show(self) -> None:
        """Startup chores, run once the window is visible."""
        state = updates.load_state()
        if selfupdate.install_root() and not integration.is_installed() \
                and not state.get("integration_off"):
            try:
                integration.install(selfupdate.launcher_path())
            except OSError as e:
                self.log(f"Could not add right-click menu entries: {e}")
        if state.get("auto_check_apps", True) and updates.updatable(installer.load_registry()) \
                and updates.due("last_check", 12):
            GLib.timeout_add_seconds(2, lambda: (self.check_app_updates(quiet=True), False)[1])
        if state.get("auto_check_self", True) and selfupdate.install_root() \
                and updates.due("last_self_check", 24):
            GLib.timeout_add_seconds(4, lambda: (self.check_self_update(quiet=True), False)[1])

    # ================================================================== status helpers

    def log(self, text: str) -> bool:
        self.log_buffer.insert(self.log_buffer.get_end_iter(), text + "\n")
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
                  self.install_archive_btn, self.check_updates_btn, self.update_all_btn,
                  self.self_check_btn, self.self_update_btn):
            w.set_sensitive(not busy)
        if not busy:
            self.update_all_btn.set_sensitive(bool(self.available_updates))
        self.gh_panel.update_buttons()
        self.web_panel.update_buttons()
        self.gh_install_btn.set_sensitive(not busy and self.gh_action is not None)

    def set_progress(self, fraction: Optional[float], text: str = "") -> bool:
        self.progress.show()
        if fraction is None:
            self.progress.pulse()
        else:
            self.progress.set_fraction(max(0.0, min(1.0, fraction)))
        self.progress.set_text(text or "")
        return False

    def _pulse_while_busy(self) -> None:
        def pulse():
            if self.busy and self.progress.get_visible() and self.progress.get_fraction() in (0, 1):
                self.progress.pulse()
            return self.busy
        GLib.timeout_add(150, pulse)

    def toast(self, text: str, action: Optional[str] = None, cb: Optional[Callable] = None,
              seconds: int = 6) -> None:
        self.toast_label.set_text(text)
        self._toast_cb = cb
        if action and cb:
            self.toast_action.text_label.set_text(action)
            self.toast_action.get_child().show_all()
            self.toast_action.show()
        else:
            self.toast_action.hide()
        self.toast_revealer.set_reveal_child(True)
        if self._toast_timer:
            GLib.source_remove(self._toast_timer)

        def hide():
            self._toast_timer = 0
            self.toast_revealer.set_reveal_child(False)
            return False

        self._toast_timer = GLib.timeout_add_seconds(seconds, hide)

    def _on_toast_action(self, *_):
        self.toast_revealer.set_reveal_child(False)
        if self._toast_cb:
            self._toast_cb()

    def fail(self, exc: BaseException, title: str = "Something went wrong") -> bool:
        if isinstance(exc, net.Cancelled):
            self.set_busy(False, "Cancelled")
            self.log("Cancelled.")
            return False
        if isinstance(exc, installer.NeedsScript):
            self.set_busy(False, "This app has its own installer")
            if self.ask("This app comes with its own installer",
                        f"The archive contains {exc.script.name}, which needs to run to finish the "
                        "installation. It will open in a terminal window.\n\nOnly run it if you "
                        "trust where the file came from.", "Run Installer"):
                try:
                    installer.run_script_in_terminal(exc.script)
                except (installer.InstallError, OSError) as e:
                    self.fail(e, "Could not run the installer")
            return False
        if isinstance(exc, installer.NeedsTerminal):
            self.set_busy(False, "Waiting for the terminal")
            if self.ask("Your password is needed", str(exc) + "\n\nCommand: sudo "
                        + " ".join(exc.cmd), "Open Terminal"):
                try:
                    installer.run_admin_in_terminal(exc.cmd)
                    self.toast("Finish the installation in the terminal window")
                except installer.InstallError as e:
                    self.fail(e, "Could not open a terminal")
            return False
        if isinstance(exc, net.RateLimited):
            self.set_busy(False, "GitHub limit reached")
            self.log(f"✖ {exc}")
            if self.ask("GitHub is busy", str(exc) + "\n\nA token is free and takes a minute to "
                        "create: GitHub → Settings → Developer settings → Personal access tokens "
                        "(no permissions needed).", "Add Token"):
                self.show_page("settings")
                self.token_entry.grab_focus()
            return False
        self.set_busy(False, f"{title}: {exc}")
        self.log(f"✖ {exc}")
        dlg = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.ERROR,
                                buttons=Gtk.ButtonsType.CLOSE, text=title)
        dlg.format_secondary_text(str(exc) or exc.__class__.__name__)
        dlg.run()
        dlg.destroy()
        return False

    def ask(self, title: str, text: str, ok: str = "Continue", destructive: bool = False,
            check: Optional[str] = None):
        """Yes/no dialog. With *check*, returns (answer, checkbox_state)."""
        dlg = Gtk.MessageDialog(transient_for=self, modal=True,
                                message_type=Gtk.MessageType.QUESTION, text=title)
        dlg.format_secondary_text(text)
        box = None
        if check:
            box = Gtk.CheckButton(label=check)
            dlg.get_message_area().pack_start(box, False, False, 6)
            box.show()
        dlg.add_button("Cancel", Gtk.ResponseType.CANCEL)
        btn = dlg.add_button(ok, Gtk.ResponseType.OK)
        btn.get_style_context().add_class("destructive-action" if destructive else "suggested-action")
        answer = dlg.run() == Gtk.ResponseType.OK
        checked = bool(box and box.get_active())
        dlg.destroy()
        return (answer, checked) if check else answer

    def open_folder(self, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        try:
            Gio.AppInfo.launch_default_for_uri(folder.as_uri(), None)
        except GLib.Error as e:
            self.log(f"Could not open folder: {e.message}")

    def about(self) -> None:
        dlg = Gtk.AboutDialog(transient_for=self, modal=True)
        dlg.set_program_name(APP_NAME)
        dlg.set_version(__version__)
        dlg.set_comments("Open archives and install Linux apps from GitHub or any website.")
        dlg.set_authors([__author__])
        dlg.set_copyright(f"© {__author__}")
        dlg.set_license_type(Gtk.License.MIT_X11)
        pb = logo_pixbuf(128)
        if pb:
            dlg.set_logo(pb)
        dlg.set_website("https://github.com/yeeboein/interstellar")
        dlg.run()
        dlg.destroy()

    # ================================================================== open page

    def choose_file(self) -> None:
        chooser = Gtk.FileChooserNative(title="Choose an App or Archive", transient_for=self,
                                        action=Gtk.FileChooserAction.OPEN, accept_label="Open")
        flt = Gtk.FileFilter()
        flt.set_name("Apps and archives")
        for suffix in list(archive.ARCHIVE_SUFFIXES) + [".AppImage", ".deb", ".rpm", ".flatpakref",
                                                        ".flatpak", ".snap", ".run", ".sh"]:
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

    def open_path(self, path: Path, install: bool = False) -> None:
        """Archives are shown (and installed right away if *install*); app packages install."""
        path = Path(path)
        self.show_page("open")
        kind = installer.kind_of(path) if path.is_file() else "unknown"
        if kind in ("appimage", "deb", "rpm", "pacman", "flatpak", "snap", "script", "binary"):
            self.install_local(path)
            return
        self.set_busy(True, f"Reading {path.name}…")

        def shown(entries):
            self._show_archive(path, entries)
            if install:
                self.install_local(path)

        in_background(lambda: archive.list_entries(path), shown,
                      lambda e: self.fail(e, "Could not open the file"))

    def _show_archive(self, path: Path, entries: list[archive.Entry]) -> None:
        self.current_archive = path
        self.tree_store.clear()
        nodes: dict[str, Gtk.TreeIter] = {}
        total = 0
        folder_icon = icon("folder-symbolic", "folder")
        exe_icon = icon("application-x-executable-symbolic", "application-x-executable")
        file_icon = icon("text-x-generic-symbolic", "text-x-generic")
        link_icon = icon("emblem-symbolic-link")

        def parent_for(parts: tuple[str, ...]):
            if not parts:
                return None
            key = "/".join(parts)
            if key not in nodes:
                nodes[key] = self.tree_store.append(parent_for(parts[:-1]), [folder_icon, parts[-1], ""])
            return nodes[key]

        for e in sorted(entries, key=lambda e: e.name):
            parts = tuple(p for p in e.name.split("/") if p and p != ".")
            if not parts:
                continue
            if e.is_dir:
                parent_for(parts)
                continue
            total += e.size
            ic = link_icon if e.is_link else exe_icon if e.executable else file_icon
            self.tree_store.append(parent_for(parts[:-1]),
                                   [ic, parts[-1], archive.human_size(e.size) if e.size else ""])
        files = sum(1 for e in entries if not e.is_dir)
        self.archive_title.set_text(path.name)
        self.archive_sub.set_text(f"{plural(files, 'file')}  ·  {archive.human_size(total)} unpacked  ·  "
                                  f"{archive.human_size(path.stat().st_size)} on disk")
        if len(nodes) <= 1:
            self.archive_tree.expand_all()
        else:
            self.archive_tree.expand_row(Gtk.TreePath.new_first(), False)
        self.open_stack.set_visible_child_name("loaded")
        self.set_busy(False, f"Opened {path.name}")

    def extract_to(self) -> None:
        chooser = Gtk.FileChooserNative(title="Extract To", transient_for=self,
                                        action=Gtk.FileChooserAction.SELECT_FOLDER,
                                        accept_label="Extract Here")
        if chooser.run() == Gtk.ResponseType.ACCEPT:
            base = Path(chooser.get_filename())
            self.extract(base / archive.default_extract_dir(self.current_archive).name)
        chooser.destroy()

    def extract(self, dest: Optional[Path]) -> None:
        src = self.current_archive
        if not src or self.busy:
            return
        dest = dest or archive.default_extract_dir(src)
        self.set_busy(True, f"Extracting to {dest}…")
        self.set_progress(0)

        def done(_):
            self.set_busy(False, f"Extracted to {dest}")
            self.log(f"✔ Extracted {src.name} → {dest}")
            self.toast(f"Extracted to {dest.name}", "Show Files", lambda: self.open_folder(dest))

        in_background(lambda: archive.extract(src, dest, lambda f, n: GLib.idle_add(self.set_progress, f, n)),
                      done, lambda e: self.fail(e, "Extraction failed"))

    # ================================================================== install flows

    def install_local(self, path: Optional[Path], meta: Optional[dict] = None) -> None:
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
        self.set_busy(True, f"Installing {name}…")
        self.set_progress(None, "Installing…")
        self._pulse_while_busy()
        in_background(lambda: installer.install(
            path, self.bg_log, name=name, source=meta.get("source", str(path)),
            version=meta.get("version", ""),
            progress=lambda f, t: GLib.idle_add(self.set_progress, f, "Extracting…")),
            self._installed_ok, lambda e: self.fail(e, "Installation failed"))

    def _installed_ok(self, rec: dict) -> None:
        self.set_busy(False, f"{rec['name']} is installed")
        self.refresh_installed()
        if rec.get("exec") or rec.get("desktop_id"):
            self.toast(f"🚀  {rec['name']} is installed and in your app menu", "Open",
                       lambda: self.launch(rec), seconds=10)
        else:
            self.toast(f"{rec['name']} is installed", "View", lambda: self.show_page("installed"))

    def _download(self, asset: net.Asset, dest_dir: Path, then: Callable[[Path], None]) -> None:
        self.set_busy(True, f"Downloading {asset.name}…", cancellable=True)
        self.set_progress(0, "Starting…")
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

        name = asset.name if "/" not in asset.name and asset.name.strip() and \
            not asset.name.startswith("Source code") else None
        in_background(lambda: net.download(asset.url, dest_dir, progress, cancel, filename=name),
                      finished, lambda e: self.fail(e, "Download failed"))

    def download_and_install(self, asset: net.Asset, meta: dict) -> None:
        if asset.name.startswith("Source code"):
            self.build_from_source(asset, meta)
            return
        meta = dict(meta)
        all_assets = meta.pop("all_assets", None) or [asset]

        def downloaded(path: Path):
            self.set_busy(True, "Checking the download…")

            def verified(digest):
                self.set_busy(False)
                self.log("✔ Checksum verified (SHA-256 matches the published one)" if digest
                         else "No checksum was published for this file")
                self.install_local(path, meta)

            in_background(lambda: net.verify_download(path, asset, all_assets), verified,
                          lambda e: self.fail(e, "Download check failed"))

        self._download(asset, paths.download_dir(), downloaded)

    def download_only(self, asset: net.Asset) -> None:
        def after(path: Path):
            if installer.kind_of(path) == "archive":
                self.toast(f"Saved {path.name} to {path.parent.name}", "Open",
                           lambda: self.open_path(path))
            else:
                self.toast(f"Saved {path.name} to {path.parent.name}", "Show",
                           lambda: self.open_folder(path.parent))

        self._download(asset, paths.user_downloads(), after)

    # ================================================================== github / web

    def github_search(self, text: Optional[str] = None) -> None:
        if text is not None:
            self.gh_entry.set_text(text)
        raw = self.gh_entry.get_text().strip()
        if not raw or self.busy:
            return
        self.show_page("github")
        if net.is_github_asset_url(raw):
            url = net.normalize_url(raw)
            repo = net.parse_github(url) or ("", "")
            name = net.urllib.parse.unquote(url.rsplit("/", 1)[-1])
            tag = net.urllib.parse.unquote(url.split("/releases/download/")[1].split("/")[0])
            self.download_and_install(net.rank_assets([net.Asset(name, url)])[0],
                                      {"name": self._pretty_name(*repo) if repo[0] else None,
                                       "source": f"https://github.com/{repo[0]}/{repo[1]}",
                                       "version": tag})
            return
        repo = net.parse_github(raw)
        if repo and "/" in raw:
            self.gh_back.hide()
            self.open_repo(*repo, tag=net.github_tag_in(raw))
            return
        self.search_github(raw)

    def search_github(self, query: str) -> None:
        self.set_busy(True, f"Searching GitHub for “{query}”…")

        def done(items):
            self.set_busy(False, f"Found {plural(len(items), 'project')}")
            for child in self.gh_results.get_children():
                self.gh_results.remove(child)
            for it in items:
                self.gh_results.add(self._repo_row(it))
            self.gh_results.show_all()
            self.gh_results_title.set_text(f"Results for “{query}” – pick a project:" if items else
                                           f"Nothing found for “{query}”. Try another name.")
            self.gh_stack.set_visible_child_name("results")

        in_background(lambda: net.search_repos(query), done,
                      lambda e: self.fail(e, "Search failed"))

    def _repo_row(self, it: dict) -> Gtk.Widget:
        row = Gtk.ListBoxRow()
        row.repo = (it["owner"], it["repo"])
        box = Gtk.Box(spacing=14)
        box.set_border_width(12)
        box.pack_start(kind_badge("Tar archive"), False, False, 0)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, valign=Gtk.Align.CENTER)
        text.pack_start(label(it["full_name"], "row-title", ellipsize=True), False, False, 0)
        if it["description"]:
            d = label(it["description"], "row-sub", wrap=True)
            d.set_lines(2)
            d.set_ellipsize(Pango.EllipsizeMode.END)
            text.pack_start(d, False, False, 0)
        box.pack_start(text, True, True, 0)
        box.pack_end(pill(f"★ {net.human_count(it['stars'])}"), False, False, 0)
        if it.get("language"):
            box.pack_end(pill(it["language"]), False, False, 0)
        row.add(box)
        return row

    @staticmethod
    def _pretty_name(owner: str, repo: str) -> str:
        name = net.re.sub(r"[-_.]?(releases?|desktop|app|linux)$", "", repo, flags=net.re.I) or owner
        name = name.replace("-", " ").replace("_", " ")
        return name if any(c.isupper() for c in name) else name.title()

    def open_repo(self, owner: str, repo: str, tag: Optional[str] = None) -> None:
        if self.busy:
            return
        if self.gh_stack.get_visible_child_name() == "results":
            self.gh_back.show()
        self.set_busy(True, f"Looking up {owner}/{repo} on GitHub…")
        self.gh_repo = (owner, repo)

        def work():
            releases = net.github_releases(owner, repo)
            try:
                info = net.repo_info(owner, repo)
            except net.NetError:
                info = {}
            return info, releases

        in_background(work, lambda r: self._show_repo(*r, tag=tag),
                      lambda e: self.fail(e, "Could not open that project"))

    def _show_repo(self, info: dict, releases: list[net.Release], tag: Optional[str] = None) -> None:
        owner, repo = self.gh_repo
        self.gh_title.set_text(info.get("full_name") or f"{owner}/{repo}")
        self.gh_desc.set_text(info.get("description") or "")
        self.gh_desc.set_visible(bool(info.get("description")))
        bits = []
        if info.get("stars"):
            bits.append(f"★ {net.human_count(info['stars'])}")
        for k in ("language", "license"):
            if info.get(k):
                bits.append(info[k])
        if info.get("archived"):
            bits.append("archived – no longer maintained")
        self.gh_meta.set_text("  ·  ".join(bits) or f"github.com/{owner}/{repo}")
        self.gh_data = releases
        self.gh_releases.remove_all()
        for r in releases:
            self.gh_releases.append_text(r.label + (f"   ·   {r.published}" if r.published else ""))
        idx = next((i for i, r in enumerate(releases) if tag and r.tag == tag), None)
        if idx is None:
            idx = next((i for i, r in enumerate(releases) if not r.prerelease and r.assets), 0)
        self.gh_stack.set_visible_child_name("repo")
        self.set_busy(False, f"{owner}/{repo}: {plural(len(releases), 'version')}")
        self.gh_releases.set_active(idx)

    def _on_release_changed(self, combo: Gtk.ComboBoxText) -> None:
        i = combo.get_active()
        if i < 0 or i >= len(self.gh_data):
            return
        rel = self.gh_data[i]
        if not rel.loaded:
            self.set_busy(True, f"Loading files for {rel.tag}…")

            def loaded(_):
                self.set_busy(False, "")
                self._on_release_changed(combo)

            in_background(lambda: net.load_release_assets(*self.gh_repo, rel), loaded,
                          lambda e: self.fail(e, "Could not load that version"))
            return
        owner, repo = self.gh_repo
        meta = {"name": self._pretty_name(owner, repo), "source": f"https://github.com/{owner}/{repo}",
                "version": rel.tag, "all_assets": list(rel.assets)}
        assets = list(rel.assets)
        source = None
        if rel.source_url:
            source = net.Asset(f"Source code ({rel.tag}).tar.gz", rel.source_url, 0, -10, "Tar archive")
            assets.append(source)
        self.gh_panel.set_assets(assets, meta)
        best = next((a for a in rel.assets if a.recommended), None)
        if best:
            self._set_main_action(f"Install {rel.tag if rel.tag != 'HEAD' else ''}".strip(),
                                  f"{best.name}" + (f"  ·  {archive.human_size(best.size)}" if best.size else ""),
                                  lambda: self.download_and_install(best, meta))
        elif source:
            self._set_main_action("Build from Source", "No Linux download – builds it for you",
                                  lambda: self.build_from_source(source, meta))
            self.gh_panel.hint.set_text("No ready-made Linux download in this version – "
                                        "Interstellar can build it from source.")
        else:
            self._set_main_action("No Linux download", "", None)

    def _set_main_action(self, text: str, note: str, action: Optional[Callable]) -> None:
        self.gh_install_btn.text_label.set_text(text)
        self.gh_install_note.set_text(note)
        self.gh_action = action
        self.gh_install_btn.set_sensitive(action is not None and not self.busy)

    def _gh_main_action(self) -> None:
        if self.gh_action and not self.busy:
            self.gh_action()

    # ------------------------------------------------------------------ build from source

    def build_from_source(self, asset: net.Asset, meta: dict) -> None:
        name = meta.get("name") or "app"
        if not self.ask(f"Build {name} from source?",
                        f"{name} doesn't offer a ready-made download for Linux, so Interstellar will "
                        "download its source code and build it on your computer. This usually takes "
                        "a few minutes, and any missing build tools can be installed for you.",
                        "Build & Install"):
            return
        self.log_toggle.set_active(True)
        fname = f"{installer.slugify(name)}-{installer.slugify(meta.get('version', 'src'))}-source.tar.gz"
        src_asset = net.Asset(fname, asset.url, asset.size)
        self._download(src_asset, paths.download_dir(), lambda p: self._prepare_build(p, meta))

    def _prepare_build(self, src: Path, meta: dict) -> None:
        self.set_busy(True, "Looking at the source code…")

        def inspected(result):
            recipe, missing = result
            self.set_busy(False, "")
            if recipe is None:
                self.fail(installer.InstallError(
                    "Interstellar couldn't work out how to build this project automatically. "
                    "Use “Download Only” on the source code and follow the project's README."),
                    "Can't build this project")
                return
            self.log(f"Build system: {recipe.label}")
            if missing:
                pkgs = builder.packages_for(missing)
                if not pkgs:
                    self.fail(installer.InstallError("These build tools are needed: " + ", ".join(missing)),
                              "Missing build tools")
                    return
                if not self.ask("Install build tools?",
                                f"Building this {recipe.label} needs: {', '.join(missing)}.\n\n"
                                f"Interstellar will install these packages: {' '.join(pkgs)}\n"
                                "You'll be asked for your password.", "Install Tools"):
                    return
                self._run_then(lambda: builder.install_packages(pkgs, self.bg_log),
                               "Installing build tools…", lambda _: self._build(src, meta))
                return
            self._build(src, meta)

        in_background(lambda: builder.inspect(src), inspected,
                      lambda e: self.fail(e, "Could not read the source code"))

    def _run_then(self, work: Callable, message: str, then: Callable) -> None:
        self.set_busy(True, message)
        self.set_progress(None, message)
        self._pulse_while_busy()

        def done(result):
            self.set_busy(False, "")
            then(result)

        in_background(work, done, lambda e: self.fail(e, "Something went wrong"))

    def _build(self, src: Path, meta: dict, attempt: int = 1) -> None:
        name = meta.get("name") or "app"
        self.set_busy(True, f"Building {name}… (this can take a few minutes)", cancellable=True)
        self.set_progress(None, "Building…")
        self._pulse_while_busy()
        cancel = self.cancel_event

        def failed(exc):
            if isinstance(exc, builder.BuildFailed) and exc.missing and attempt < 3:
                self.set_busy(True, "Looking up missing libraries…")
                pkgs_holder = {}

                def find():
                    pkgs_holder["p"] = builder.dev_packages_for(exc.missing)
                    return pkgs_holder["p"]

                def found(pkgs):
                    self.set_busy(False, "Build needs more libraries")
                    if pkgs and self.ask("Install missing libraries?",
                                         f"The build needs these libraries: {', '.join(exc.missing)}.\n\n"
                                         f"Install {' '.join(pkgs)} and try again? You'll be asked "
                                         "for your password.", "Install & Retry"):
                        self._run_then(lambda: builder.install_packages(pkgs, self.bg_log),
                                       "Installing libraries…",
                                       lambda _: self._build(src, meta, attempt + 1))
                    elif not pkgs:
                        self.fail(exc, "Build failed")

                in_background(find, found, lambda e: self.fail(exc, "Build failed"))
                return
            self.fail(exc, "Build failed")

        in_background(lambda: builder.build_and_install(src, name, meta.get("source", ""),
                                                        meta.get("version", ""), self.bg_log, cancel),
                      self._installed_ok, failed)

    def web_search(self, text: Optional[str] = None) -> None:
        if text is not None:
            self.web_entry.set_text(text)
        raw = self.web_entry.get_text()
        if net.parse_github(raw) and "github.com" in raw:
            self.github_search(raw)
            return
        try:
            url = net.normalize_url(raw)
        except net.NetError as e:
            self.fail(e, "Invalid address")
            return
        self.show_page("web")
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
                self.web_panel.set_placeholder("No downloadable app files were found on that page.\n"
                                               "Try pasting the download link itself.")
            self.set_busy(False, f"Found {plural(len(assets), 'file')} on {host}")

        in_background(work, done, lambda e: self.fail(e, "Could not load that address"))

    # ================================================================== installed page

    def refresh_installed(self) -> None:
        for child in self.installed_list.get_children():
            self.installed_list.remove(child)
        upd_ids = {u.record_id for u in self.available_updates}
        for rec in sorted(installer.load_registry(), key=lambda r: r.get("name", "").lower()):
            self.installed_list.add(self._installed_row(rec, rec.get("id") in upd_ids))
        self.installed_list.show_all()

    def _installed_row(self, rec: dict, has_update: bool) -> Gtk.Widget:
        row = Gtk.ListBoxRow(activatable=False)
        box = Gtk.Box(spacing=14)
        box.set_border_width(12)
        box.pack_start(app_icon_image(rec, 44), False, False, 0)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, valign=Gtk.Align.CENTER)
        title = Gtk.Box(spacing=8)
        title.pack_start(label(rec.get("name", "?"), "row-title"), False, False, 0)
        if rec.get("version"):
            title.pack_start(pill(rec["version"]), False, False, 0)
        if has_update:
            title.pack_start(pill("Update available", "update"), False, False, 0)
        text.pack_start(title, False, False, 0)
        kind = {"appimage": "AppImage", "archive": "App folder", "deb": "Debian package",
                "rpm": "RPM package", "flatpak": "Flatpak", "snap": "Snap",
                "pacman": "Arch package", "binary": "Program", "source": "Built from source"}.get(rec.get("kind"), rec.get("kind", ""))
        text.pack_start(label(f"{kind}  ·  installed {rec.get('installed_at', '')}", "row-sub"), False, False, 0)
        if rec.get("source"):
            text.pack_start(label(rec["source"], "row-sub", "faint", ellipsize=True), False, False, 0)
        box.pack_start(text, True, True, 0)

        if has_update:
            upd = next(u for u in self.available_updates if u.record_id == rec.get("id"))
            ubtn = button("Update", icon("software-update-available-symbolic", "go-down-symbolic"))
            ubtn.set_valign(Gtk.Align.CENTER)
            ubtn.connect("clicked", lambda *_: self.apply_updates([upd]))
            box.pack_start(ubtn, False, False, 0)
        if rec.get("exec") or rec.get("desktop_id"):
            launch = button("Open", "media-playback-start-symbolic", "primary")
            launch.set_valign(Gtk.Align.CENTER)
            launch.connect("clicked", lambda *_: self.launch(rec))
            box.pack_start(launch, False, False, 0)
        folder = next((Path(f) for f in rec.get("files", [])
                       if Path(f).is_dir() or f.endswith(".AppImage")), None)
        if folder:
            fbtn = Gtk.Button.new_from_icon_name("folder-symbolic", Gtk.IconSize.BUTTON)
            fbtn.get_style_context().add_class("flat-icon")
            fbtn.set_valign(Gtk.Align.CENTER)
            fbtn.set_tooltip_text("Show files")
            fbtn.connect("clicked", lambda *_: self.open_folder(folder if folder.is_dir() else folder.parent))
            box.pack_start(fbtn, False, False, 0)
        rm = button("Uninstall", "user-trash-symbolic", "danger")
        rm.set_valign(Gtk.Align.CENTER)
        rm.connect("clicked", lambda *_: self.uninstall_app(rec))
        box.pack_start(rm, False, False, 0)
        row.add(box)
        return row

    def launch(self, rec: dict) -> None:
        try:
            installer.launch(rec)
            self.status.set_text(f"Launched {rec.get('name')}")
        except (installer.InstallError, OSError) as e:
            self.fail(e, "Could not launch app")

    def uninstall_app(self, rec: dict) -> None:
        if self.busy or not self.ask(f"Uninstall {rec.get('name')}?",
                                     "The app and the shortcuts Interstellar created for it "
                                     "will be removed.", "Uninstall", destructive=True):
            return
        self.set_busy(True, f"Uninstalling {rec.get('name')}…")

        def done(_):
            self.set_busy(False, f"{rec.get('name')} was uninstalled")
            self.available_updates = [u for u in self.available_updates if u.record_id != rec.get("id")]
            self._update_badge()
            self.refresh_installed()
            self.toast(f"{rec.get('name')} was uninstalled")

        def failed(exc):
            self.fail(exc, "Uninstall failed")
            self.refresh_installed()

        in_background(lambda: installer.uninstall(rec, self.bg_log), done, failed)

    # ================================================================== app updates

    def _update_badge(self) -> None:
        n = len(self.available_updates)
        self.update_badge.set_text(str(n))
        self.update_badge.set_visible(n > 0)
        self.update_all_btn.set_sensitive(n > 0 and not self.busy)

    def refresh_updates(self) -> None:
        for child in self.updates_list.get_children():
            self.updates_list.remove(child)
        records = {r["id"]: r for r in installer.load_registry()}
        self.available_updates = [u for u in self.available_updates if u.record_id in records]
        for upd in self.available_updates:
            self.updates_list.add(self._update_row(upd, records[upd.record_id]))
        self.updates_list.show_all()
        n_github = len(updates.updatable(list(records.values())))
        last = float(updates.load_state().get("last_check", 0) or 0)
        if not records:
            self.updates_placeholder.set_text("You haven't installed any apps yet.")
        elif not n_github:
            self.updates_placeholder.set_text("Only apps installed from GitHub can be updated "
                                              "automatically.\nYou don't have any yet.")
        else:
            self.updates_placeholder.set_text("✨  All your apps are up to date.")
        count = len(self.available_updates)
        self.updates_info.set_text(
            (f"{plural(count, 'update')} available  ·  " if count else "")
            + f"{plural(n_github, 'app')} from GitHub  ·  last checked {ago(last)}")
        self._update_badge()

    def _update_row(self, upd: updates.Update, rec: dict) -> Gtk.Widget:
        row = Gtk.ListBoxRow(activatable=False)
        box = Gtk.Box(spacing=14)
        box.set_border_width(12)
        box.pack_start(app_icon_image(rec, 44), False, False, 0)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, valign=Gtk.Align.CENTER)
        text.pack_start(label(upd.name, "row-title"), False, False, 0)
        vers = Gtk.Box(spacing=6)
        vers.pack_start(pill(upd.current or "?"), False, False, 0)
        vers.pack_start(label("→", "dim"), False, False, 0)
        vers.pack_start(pill(upd.latest, "update"), False, False, 0)
        text.pack_start(vers, False, False, 0)
        size = f"  ·  {archive.human_size(upd.asset.size)}" if upd.asset.size else ""
        text.pack_start(label(upd.asset.name + size, "row-sub", ellipsize=True), False, False, 0)
        box.pack_start(text, True, True, 0)
        btn = button("Update", icon("software-update-available-symbolic", "go-down-symbolic"), "primary")
        btn.set_valign(Gtk.Align.CENTER)
        btn.connect("clicked", lambda *_: self.apply_updates([upd]))
        box.pack_end(btn, False, False, 0)
        row.add(box)
        return row

    def check_app_updates(self, quiet: bool = False) -> None:
        if self.busy:
            return
        records = installer.load_registry()
        if not updates.updatable(records):
            if not quiet:
                self.refresh_updates()
                self.toast("No apps from GitHub to check")
            return
        self.set_busy(True, "Checking your apps for updates…")

        def done(found):
            self.available_updates = found
            self.set_busy(False, f"{plural(len(found), 'update')} available" if found else "All apps are up to date")
            self.refresh_updates()
            self.refresh_installed()
            if found:
                self.toast(f"{plural(len(found), 'app update')} available", "View",
                           lambda: self.show_page("updates"))
            elif not quiet:
                self.toast("✨  All your apps are up to date")

        def failed(exc):
            if quiet:
                self.set_busy(False, "Could not check for updates")
                self.log(f"Update check failed: {exc}")
            else:
                self.fail(exc, "Could not check for updates")

        in_background(lambda: updates.check_all(records, self.bg_log), done, failed)

    def apply_updates(self, todo: list[updates.Update]) -> None:
        if self.busy or not todo:
            return
        self.set_busy(True, f"Updating {plural(len(todo), 'app')}…", cancellable=True)
        cancel = self.cancel_event
        self.set_progress(0, "")

        def work():
            records = {r["id"]: r for r in installer.load_registry()}
            done_ids, errors = [], []
            for n, upd in enumerate(todo, 1):
                rec = records.get(upd.record_id)
                if not rec:
                    continue
                prefix = f"[{n}/{len(todo)}] {upd.name}: "
                self.bg_log(f"Updating {upd.name} {upd.current} → {upd.latest}")

                def progress(d, t, prefix=prefix):
                    text = f"{archive.human_size(d)} of {archive.human_size(t)}" if t else archive.human_size(d)
                    GLib.idle_add(self.set_progress, d / t if t else None, prefix + text)

                try:
                    from_source = upd.asset.name.startswith("Source code")
                    fname = f"{rec['slug']}-{installer.slugify(upd.latest)}-source.tar.gz" \
                        if from_source else upd.asset.name
                    path = net.download(upd.asset.url, paths.download_dir(), progress, cancel,
                                        filename=fname)
                    if from_source:
                        GLib.idle_add(self.set_progress, None, prefix + "building…")
                        builder.build_and_install(path, rec["name"], rec.get("source", ""),
                                                  upd.latest, self.bg_log, cancel)
                    else:
                        GLib.idle_add(self.set_progress, None, prefix + "installing…")
                        installer.install(path, self.bg_log, name=rec["name"],
                                          source=rec.get("source", ""), version=upd.latest)
                    done_ids.append(upd.record_id)
                except net.Cancelled:
                    raise
                except KNOWN_ERRORS as e:
                    errors.append(f"{upd.name}: {e}")
                    self.bg_log(f"✖ {upd.name}: {e}")
            return done_ids, errors

        def done(result):
            done_ids, errors = result
            self.available_updates = [u for u in self.available_updates if u.record_id not in done_ids]
            self.set_busy(False, f"Updated {plural(len(done_ids), 'app')}")
            self.refresh_updates()
            self.refresh_installed()
            if errors:
                self.fail(installer.InstallError("\n".join(errors)), "Some updates failed")
            else:
                self.toast(f"🚀  Updated {plural(len(done_ids), 'app')}")

        in_background(work, done, lambda e: self.fail(e, "Update failed"))

    # ================================================================== self update / uninstall

    def check_self_update(self, quiet: bool = False) -> None:
        if self.busy:
            return
        if not quiet:
            self.set_busy(True, "Checking for a new version of Interstellar…")
        self.self_update_status.set_text("Checking…")

        def done(info):
            updates.save_state(last_self_check=time.time())
            self.self_update_info = info
            if not quiet:
                self.set_busy(False, "Interstellar update available" if info else "Interstellar is up to date")
            if info:
                msg = info.get("message") or "Improvements and fixes"
                self.self_update_status.set_text(f"A new version is available ({info.get('date', '')}): {msg}")
                self.self_update_btn.set_no_show_all(False)
                self.self_update_btn.show_all()
                self.toast("A new version of Interstellar is available", "Update",
                           lambda: (self.show_page("settings"), self.apply_self_update()), seconds=12)
            else:
                self.self_update_status.set_text("✨  You have the latest version of Interstellar.")
                self.self_update_btn.hide()

        def failed(exc):
            self.self_update_status.set_text(f"Could not check for updates: {exc}")
            if quiet:
                self.log(f"Interstellar update check failed: {exc}")
            else:
                self.fail(exc, "Could not check for updates")

        in_background(selfupdate.check, done, failed)

    def apply_self_update(self) -> None:
        if self.busy:
            return
        self.set_busy(True, "Updating Interstellar…")
        self.set_progress(None, "Downloading…")
        self._pulse_while_busy()
        sha = (self.self_update_info or {}).get("sha")

        def done(_):
            self.set_busy(False, "Interstellar was updated")
            self.self_update_btn.hide()
            self.self_update_status.set_text("✔ Updated – restart Interstellar to use the new version.")
            if self.ask("Interstellar was updated", "Restart now to use the new version?", "Restart"):
                selfupdate.restart()

        in_background(lambda: selfupdate.apply(self.bg_log, sha), done,
                      lambda e: self.fail(e, "Could not update Interstellar"))

    def _save_token(self) -> None:
        token = self.token_entry.get_text().strip()
        updates.save_state(github_token=token)
        self.toast("GitHub token saved" if token else "GitHub token removed")

    def _on_integration_toggled(self, sw: Gtk.Switch, _p) -> None:
        try:
            if sw.get_active():
                integration.install(selfupdate.launcher_path(), self.log)
                updates.save_state(integration_off=False)
                self.toast("“Install with Interstellar” added to right-click menus")
            else:
                integration.remove(self.log)
                updates.save_state(integration_off=True)
                self.toast("Right-click menu entries removed")
        except OSError as e:
            self.fail(e, "Could not change file manager integration")

    def uninstall_self(self) -> None:
        if self.busy:
            return
        n = len(installer.load_registry())
        text = ("Interstellar, its menu entry and its right-click options will be removed from "
                "this computer.")
        if n:
            ok, remove_apps = self.ask("Uninstall Interstellar?", text, "Uninstall", True,
                                       check=f"Also uninstall the {plural(n, 'app')} I installed "
                                             "with Interstellar")
        else:
            ok, remove_apps = self.ask("Uninstall Interstellar?", text, "Uninstall", True), False
        if not ok:
            return
        self.log_toggle.set_active(True)
        self.set_busy(True, "Uninstalling Interstellar…")

        def done(_):
            self.set_busy(False, "Interstellar was uninstalled")
            dlg = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.INFO,
                                    buttons=Gtk.ButtonsType.CLOSE, text="Interstellar was uninstalled")
            dlg.format_secondary_text("Thanks for using Interstellar. Goodbye! 👋")
            dlg.run()
            dlg.destroy()
            self.get_application().quit()

        in_background(lambda: selfupdate.uninstall_self(self.bg_log, remove_apps), done,
                      lambda e: self.fail(e, "Could not uninstall Interstellar"))

    # ================================================================== drag and drop / targets

    def _on_drag_motion(self, *_):
        if self.stack.get_visible_child_name() == "open":
            self.dropzone.get_style_context().add_class("drag-over")
        return False

    def _on_drop(self, _widget, _ctx, _x, _y, data, _info, _time):
        self.dropzone.get_style_context().remove_class("drag-over")
        uris = data.get_uris() or []
        if not uris:
            text = data.get_text()
            uris = [text.strip()] if text else []
        for uri in uris[:1]:
            self.open_target(uri)

    def open_target(self, target: str, install: bool = False) -> None:
        """Open a file path, file:// URI, GitHub repo or web URL."""
        if target.startswith("file://"):
            self.open_path(Path(Gio.File.new_for_uri(target).get_path()), install)
        elif target.startswith(("http://", "https://")) or \
                (net.parse_github(target) and not Path(target).exists()):
            if net.parse_github(target) and ("github.com" in target or not target.startswith("http")):
                self.github_search(target)
            else:
                self.web_search(target)
        else:
            self.open_path(Path(target).expanduser(), install)
