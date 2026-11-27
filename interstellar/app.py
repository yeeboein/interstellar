"""Application entry point."""

from __future__ import annotations

import sys


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    if len(argv) > 1 and argv[1] in ("-h", "--help"):
        print("Usage: interstellar [FILE | URL | owner/repo]\n\n"
              "Open archives (.tar.gz, .gz.tar, .zip, …) and install Linux apps from\n"
              "GitHub or any website with a graphical interface.")
        return 0
    if len(argv) > 1 and argv[1] in ("-V", "--version"):
        from interstellar import __version__
        print(f"Interstellar {__version__}")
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
            self.window.present()
            return self.window

        def do_activate(self):
            self._win()

        def do_command_line(self, command_line):
            args = command_line.get_arguments()[1:]
            win = self._win()
            cwd = command_line.get_cwd() or "."
            for arg in args[:1]:
                import os
                if not arg.startswith(("http://", "https://", "file://")) and os.path.exists(
                        os.path.join(cwd, arg)):
                    arg = os.path.abspath(os.path.join(cwd, arg))
                win.open_target(arg)
            return 0

    import signal

    signal.signal(signal.SIGINT, signal.SIG_DFL)  # Ctrl+C in a terminal just closes the app
    return App().run(argv)
