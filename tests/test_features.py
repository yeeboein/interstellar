import os
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

from interstellar import installer, integration, net, updates
from tests.test_core import make_tar


class TempHome(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.env = mock.patch.dict(os.environ, {"HOME": str(self.home), "XDG_DATA_HOME": "",
                                                "XDG_CACHE_HOME": "", "XDG_CONFIG_HOME": ""})
        self.env.start()
        self.logs = []

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()


class ArchiveInstallTests(TempHome):
    def test_tarball_wrapping_appimage(self):
        src = self.home / "Thing-1.0-x86_64.tar.gz"
        make_tar(src, {"Thing-1.0/Thing.AppImage": (b"#!/bin/sh\nexit 0\n", 0o755),
                       "Thing-1.0/README": (b"hi", 0o644)})
        rec = installer.install(src, self.logs.append)
        self.assertTrue((self.home / "Applications/thing.AppImage").exists())
        installer.uninstall(rec, self.logs.append)
        self.assertFalse((self.home / "Applications/thing.AppImage").exists())

    def test_desktop_file_inside_archive_is_used(self):
        src = self.home / "zz-2.0.tar.gz"
        make_tar(src, {"zz/zz.desktop": (b"[Desktop Entry]\nType=Application\nName=Zed Zed\n"
                                         b"Exec=run-me %U\nIcon=zzicon\n", 0o644),
                       "zz/run-me": (b"#!/bin/sh\n", 0o755),
                       "zz/other-tool": (b"#!/bin/sh\n", 0o755),
                       "zz/zzicon.png": (b"\x89PNG", 0o644)})
        rec = installer.install(src, self.logs.append)
        self.assertEqual(rec["name"], "Zed Zed")
        self.assertTrue(rec["exec"].endswith("/zz/run-me"))
        self.assertTrue(any("/icons/" in f for f in rec["files"]))

    def test_archive_with_install_script(self):
        src = self.home / "vendor-tool.tar.gz"
        make_tar(src, {"vendor/install.sh": (b"#!/bin/sh\necho installing\n", 0o755),
                       "vendor/payload.dat": (b"x", 0o644)})
        with self.assertRaises(installer.NeedsScript) as ctx:
            installer.install(src, self.logs.append)
        self.assertTrue(ctx.exception.script.is_file())

    def test_kind_from_name(self):
        self.assertEqual(installer.kind_of(Path("/nope/x.tar.gz")), "archive")
        self.assertEqual(installer.kind_of(Path("/nope/x.AppImage")), "appimage")
        self.assertEqual(installer.kind_from_name("a.pkg.tar.zst"), "pacman")


class UpdateTests(TempHome):
    def test_version_compare(self):
        self.assertTrue(updates.is_newer("v1.10.0", "v1.9.2"))
        self.assertFalse(updates.is_newer("v1.9.2", "v1.10.0"))
        self.assertFalse(updates.is_newer("v2", "v2"))
        self.assertTrue(updates.is_newer("stable", "nightly"))

    def test_check_record_prefers_same_kind(self):
        rec = {"id": "1", "name": "Tool", "version": "v1.0", "file": "tool-1.0-x86_64.AppImage",
               "source": "https://github.com/o/tool"}
        assets = [net.Asset(n, "u/" + n) for n in
                  ("tool_1.1_amd64.deb", "tool-1.1-x86_64.AppImage", "tool-1.1-win64.exe")]
        rel = net.Release("v1.1", "", False, "", net.rank_assets(assets))
        with mock.patch.object(net, "github_releases", return_value=[rel]):
            upd = updates.check_record(rec)
        self.assertEqual(upd.latest, "v1.1")
        self.assertEqual(upd.asset.name, "tool-1.1-x86_64.AppImage")
        rec["version"] = "v1.1"
        with mock.patch.object(net, "github_releases", return_value=[rel]):
            self.assertIsNone(updates.check_record(rec))

    def test_non_github_records_skipped(self):
        self.assertEqual(updates.updatable([{"source": "/home/me/x.tar.gz"},
                                            {"source": "https://github.com/a/b"}]),
                         [{"source": "https://github.com/a/b"}])


class IntegrationTests(TempHome):
    def test_install_and_remove(self):
        thunar = self.home / ".config/Thunar"
        thunar.mkdir(parents=True)
        (thunar / "uca.xml").write_text('<?xml version="1.0"?><actions><action><unique-id>mine'
                                        '</unique-id><name>Keep me</name></action></actions>')
        integration.install("/opt/my launcher/interstellar")
        t = integration._targets()
        for key in ("openwith", "nautilus_ext", "nemo", "dolphin6", "caja"):
            self.assertTrue(t[key].exists(), key)
        self.assertIn('Exec="/opt/my launcher/interstellar" --install %f', t["openwith"].read_text())
        self.assertTrue(os.access(t["dolphin6"], os.X_OK))
        compile(t["nautilus_ext"].read_text(), "ext", "exec")  # valid python
        names = [a.findtext("name") for a in ET.parse(thunar / "uca.xml").getroot()]
        self.assertEqual(names, ["Keep me", integration.LABEL])
        integration.install("/x/interstellar")  # idempotent
        self.assertEqual(len(ET.parse(thunar / "uca.xml").getroot()), 2)
        integration.remove()
        self.assertFalse(any(p.exists() for p in t.values()))
        names = [a.findtext("name") for a in ET.parse(thunar / "uca.xml").getroot()]
        self.assertEqual(names, ["Keep me"])


class ScriptTests(TempHome):
    def test_install_and_uninstall_scripts(self):
        repo = Path(__file__).resolve().parent.parent
        env = dict(os.environ, HOME=str(self.home), PATH=os.environ["PATH"])
        # Skip the GTK dependency check (it needs a desktop); everything else runs for real.
        script = (repo / "install.sh").read_text().replace(
            "if ! /usr/bin/python3 -c", "if false && /usr/bin/python3 -c")
        test_install = repo / ".install-under-test.sh"
        test_install.write_text(script)
        try:
            subprocess.run(["bash", str(test_install)], env=env, check=True, capture_output=True)
        finally:
            test_install.unlink()
        lib = self.home / ".local/lib/interstellar"
        self.assertTrue((lib / "interstellar/__init__.py").is_file())
        self.assertTrue((lib / "uninstall.sh").is_file())
        self.assertTrue((self.home / ".local/share/icons/hicolor/256x256/apps/interstellar.png").is_file())
        subprocess.run(["bash", str(lib / "uninstall.sh")], env=env, check=True, capture_output=True)
        self.assertFalse(lib.exists())
        self.assertFalse((self.home / ".local/bin/interstellar").exists())


if __name__ == "__main__":
    unittest.main()
