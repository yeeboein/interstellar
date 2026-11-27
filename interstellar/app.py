"""Application entry point."""

from __future__ import annotations

import os
import sys

USAGE = """Usage: interstellar [OPTION] [FILE | URL | owner/repo]

Open archives (.tar.gz, .gz.tar, .zip, …) and install Linux apps from
GitHub or any website with a graphical interface.

  --install FILE   install FILE right away (used by "Install with Interstellar")
  --updates        open the app updates page
  --settings       open settings (update or uninstall Interstellar)
  --integrate      add "Install with Interstellar" to file manager menus
  --unintegrate    remove those menu entries
  -V, --version    print the version
"""


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    args = argv[1:]
    if args and args[0] in ("-h", "--help"):
        print(USAGE)
        return 0
    if args and args[0] in ("-V", "--version"):
        from interstellar import __version__
        print(f"Interstellar {__version__}")
        return 0
    if args and args[0] in ("--integrate", "--unintegrate"):
        from interstellar import integration, selfupdate
        if args[0] == "--integrate":
            integration.install(selfupdate.launcher_path(), print)
        else:
            integration.remove(print)
        return 0
    try:
        import gi

        gi.require_version("Gtk", "3.0")
        from gi.repository import Gio, Gtk
    except (ImportError, ValueError):
        sys.stderr.write(
            "Interstellar needs GTK 3 and PyGObject.\n"
            "  Debian/Ubuntu: sudo apt install python3-gi gir1.2-gtk-3.0\n"
            "  Fedora:        sudo dnf install python3-gobject gtk3\n"
            "  Arch:          sudo pacman -S python-gobject gtk3\n")
        return 1

    from interstellar import APP_ID
    from interstellar.ui.window import MainWindow

    class App(Gtk.Application):
        def __init__(self):
            super().__init__(application_id=APP_ID,
                             flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
            self.window = None

        def _win(self) -> MainWindow:
            if self.window is None:
                self.window = MainWindow(self)
                self.window.show_all()
                self.window.after_show()
            self.window.present()
            return self.window

        def do_activate(self):
            self._win()

        def do_command_line(self, command_line):
            args = command_line.get_arguments()[1:]
            cwd = command_line.get_cwd() or "."
            win = self._win()
            install = False
            if args and args[0] == "--install":
                install, args = True, args[1:]
            elif args and args[0] in ("--updates", "--settings"):
                win.show_page(args[0][2:])
                return 0
            for arg in args[:1]:
                if not arg.startswith(("http://", "https://", "file://")) and os.path.exists(
                        os.path.join(cwd, arg)):
                    arg = os.path.abspath(os.path.join(cwd, arg))
                win.open_target(arg, install=install)
            return 0

    import signal

    signal.signal(signal.SIGINT, signal.SIG_DFL)  # Ctrl+C in a terminal just closes the app
    return App().run(argv)
