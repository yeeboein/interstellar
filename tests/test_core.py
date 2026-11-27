import io
import os
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from interstellar import archive, installer, net


def make_tar(path: Path, files: dict, mode="w:gz"):
    with tarfile.open(path, mode) as tf:
        for name, (data, perm) in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = perm
            tf.addfile(info, io.BytesIO(data))


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_gz_tar_name_detected_by_content(self):
        p = self.d / "thing.gz.tar"
        make_tar(p, {"thing/readme.txt": (b"hi", 0o644)})
        self.assertEqual(archive.detect_format(p), "tar")
        self.assertEqual([e.name for e in archive.list_entries(p)], ["thing/readme.txt"])
        out = archive.extract(p, self.d / "out")
        self.assertEqual((out / "thing/readme.txt").read_bytes(), b"hi")
        self.assertEqual(archive.single_root(out).name, "thing")

    def test_tar_xz_and_zip(self):
        p = self.d / "a.tar.xz"
        make_tar(p, {"x": (b"1", 0o755)}, "w:xz")
        self.assertTrue(archive.list_entries(p)[0].executable)
        z = self.d / "b.zip"
        with zipfile.ZipFile(z, "w") as zf:
            zf.writestr("dir/file.txt", "data")
        archive.extract(z, self.d / "zout")
        self.assertEqual((self.d / "zout/dir/file.txt").read_text(), "data")

    def test_path_traversal_refused(self):
        p = self.d / "evil.tar.gz"
        make_tar(p, {"../escape.txt": (b"x", 0o644)})
        with self.assertRaises(archive.ArchiveError):
            archive.extract(p, self.d / "out")
        self.assertFalse((self.d / "escape.txt").exists())
        z = self.d / "evil.zip"
        with zipfile.ZipFile(z, "w") as zf:
            zf.writestr("/etc/evil", "x")
        with self.assertRaises(archive.ArchiveError):
            archive.extract(z, self.d / "zout")

    def test_not_an_archive(self):
        p = self.d / "x.tar.gz"
        p.write_text("nope")
        with self.assertRaises(archive.ArchiveError):
            archive.detect_format(p)

    def test_default_dir_and_suffix(self):
        p = self.d / "app-1.0.tar.gz"
        p.touch()
        self.assertEqual(archive.default_extract_dir(p).name, "app-1.0")
        (self.d / "app-1.0").mkdir()
        self.assertEqual(archive.default_extract_dir(p).name, "app-1.0 (2)")


class NetTests(unittest.TestCase):
    def test_parse_github(self):
        self.assertEqual(net.parse_github("owner/repo"), ("owner", "repo"))
        self.assertEqual(net.parse_github("https://github.com/a-b/c.d/releases/tag/v1"), ("a-b", "c.d"))
        self.assertEqual(net.parse_github("github.com/x/y.git"), ("x", "y"))
        self.assertIsNone(net.parse_github("https://example.com/a/b"))

    def test_scoring_prefers_matching_arch_and_format(self):
        names = ["app-1.0-x86_64.AppImage", "app-1.0-arm64.AppImage", "app_1.0_amd64.deb",
                 "app-1.0.x86_64.rpm", "app-1.0-win64.exe", "app-1.0.dmg", "SHA256SUMS",
                 "app-1.0-linux-x64.tar.gz"]
        assets = net.rank_assets([net.Asset(n, "u") for n in names])
        with mock.patch.object(net, "machine_arch", return_value="x86_64"), \
                mock.patch.object(net, "distro_family", return_value="debian"):
            assets = net.rank_assets(assets)
        self.assertEqual(assets[0].name, "app_1.0_amd64.deb")
        self.assertTrue(assets[0].recommended)
        bad = {a.name for a in assets if a.score < 0}
        self.assertTrue({"app-1.0-win64.exe", "app-1.0.dmg", "SHA256SUMS",
                         "app-1.0-arm64.AppImage"} <= bad)
        with mock.patch.object(net, "machine_arch", return_value="x86_64"), \
                mock.patch.object(net, "distro_family", return_value="other"):
            assets = net.rank_assets(assets)
        self.assertEqual(assets[0].name, "app-1.0-x86_64.AppImage")

    def test_find_links(self):
        html = """<a href="/dl/tool-2.0.AppImage">Get it</a> <a href="about.html">x</a>
                  <a href="https://cdn.example.com/tool-2.0.tar.gz">tar</a>
                  <a href="tool.exe">win</a>"""
        assets = net.find_download_links("https://example.com/download/", html)
        urls = {a.url for a in assets}
        self.assertIn("https://example.com/dl/tool-2.0.AppImage", urls)
        self.assertIn("https://cdn.example.com/tool-2.0.tar.gz", urls)
        self.assertEqual(len(assets), 2)

    def test_filename_sanitized(self):
        name = net._filename_from_headers({"Content-Disposition": 'attachment; filename="../../x.deb"'}, "u")
        self.assertEqual(name, "x.deb")

    def test_normalize(self):
        self.assertEqual(net.normalize_url("example.com/a"), "https://example.com/a")
        with self.assertRaises(net.NetError):
            net.normalize_url("ftp://x")


class InstallerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.env = mock.patch.dict(os.environ, {"HOME": str(self.home), "XDG_DATA_HOME": "",
                                                "XDG_CACHE_HOME": ""})
        self.env.start()
        self.logs = []

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_guess_name(self):
        self.assertEqual(installer.guess_app_name("Foo_Bar-1.2.3-x86_64.AppImage"), "Foo Bar")
        self.assertEqual(installer.guess_app_name("tool-v0.9-linux-amd64.tar.gz"), "tool")
        self.assertEqual(installer.slugify("Foo Bar!"), "foo-bar")

    def test_install_and_uninstall_archive(self):
        src = self.home / "mytool-1.0-linux-x86_64.tar.gz"
        make_tar(src, {"mytool-1.0/bin/mytool": (b"#!/bin/sh\necho hi\n", 0o755),
                       "mytool-1.0/bin/mytool-uninstall": (b"#!/bin/sh\n", 0o755),
                       "mytool-1.0/share/icons/mytool.png": (b"\x89PNG", 0o644)})
        rec = installer.install(src, self.logs.append)
        self.assertEqual(rec["name"], "mytool")
        exe = Path(rec["exec"])
        self.assertEqual(exe, self.home / ".local/opt/mytool/bin/mytool")
        self.assertTrue((self.home / ".local/bin/mytool").is_symlink())
        desktop = self.home / ".local/share/applications/interstellar-mytool.desktop"
        self.assertIn("Exec=", desktop.read_text())
        self.assertEqual(len(installer.load_registry()), 1)
        installer.uninstall(rec, self.logs.append)
        self.assertFalse((self.home / ".local/opt/mytool").exists())
        self.assertFalse(desktop.exists())
        self.assertFalse((self.home / ".local/bin/mytool").is_symlink())
        self.assertEqual(installer.load_registry(), [])

    def test_source_archive_refused(self):
        src = self.home / "proj-1.0.tar.gz"
        make_tar(src, {"proj-1.0/configure": (b"#!/bin/sh\n", 0o755),
                       "proj-1.0/main.c": (b"int main(){}", 0o644)})
        with self.assertRaises(installer.InstallError):
            installer.install(src, self.logs.append)
        self.assertFalse((self.home / ".local/opt/proj").exists())

    def test_appimage(self):
        src = self.home / "Cool-2.0-x86_64.AppImage"
        src.write_text("#!/bin/sh\nexit 0\n")
        rec = installer.install(src, self.logs.append)
        dest = self.home / "Applications/cool.AppImage"
        self.assertTrue(dest.exists() and os.access(dest, os.X_OK))
        installer.uninstall(rec, self.logs.append)
        self.assertFalse(dest.exists())

    def test_uninstall_never_touches_foreign_paths(self):
        victim = self.home / "important.txt"
        victim.write_text("keep")
        rec = {"id": "x", "name": "x", "kind": "archive", "files": [str(victim), "/etc/passwd"]}
        installer.uninstall(rec, self.logs.append)
        self.assertTrue(victim.exists())

    def test_desktop_exec_quoting(self):
        self.assertEqual(installer._quote_exec("/a b/$x"), '"/a b/\\$x"')


if __name__ == "__main__":
    unittest.main()
