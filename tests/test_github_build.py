import io
import os
import shutil
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from interstellar import builder, installer, net
from tests.test_features import TempHome

ATOM = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry><id>tag:github.com,2008:Repository/1/v2.0.0</id><updated>2026-11-20T10:00:00Z</updated>
    <link rel="alternate" type="text/html" href="https://github.com/acme/rocket/releases/tag/v2.0.0"/>
    <title>Rocket 2.0</title></entry>
  <entry><id>tag:github.com,2008:Repository/1/v2.1.0-beta.1</id><updated>2026-11-25T10:00:00Z</updated>
    <link rel="alternate" type="text/html" href="https://github.com/acme/rocket/releases/tag/v2.1.0-beta.1"/>
    <title>2.1 beta</title></entry>
</feed>"""

EXPANDED = """<div><ul>
<li class="Box-row"><div><svg></svg><a href="/acme/rocket/releases/download/v2.0.0/rocket-2.0.0-x86_64.AppImage" rel="nofollow" class="Truncate">
<span class="Truncate-text text-bold">rocket-2.0.0-x86_64.AppImage</span></a></div>
<div><span style="white-space: nowrap;" class="color-fg-muted text-sm-right flex-auto ml-md-3">95.4 MB</span></div></li>
<li class="Box-row"><a href="/acme/rocket/releases/download/v2.0.0/rocket-2.0.0-win64.exe" rel="nofollow">x</a>
<span class="color-fg-muted">80 MB</span></li>
<li class="Box-row"><a href="/acme/rocket/releases/download/v2.0.0/SHA256SUMS" rel="nofollow">x</a>
<span class="color-fg-muted">312 Bytes</span></li>
<li class="Box-row"><a href="/acme/rocket/archive/refs/tags/v2.0.0.tar.gz" rel="nofollow">Source code</a></li>
</ul></div>"""


class GithubTests(unittest.TestCase):
    def test_parse_atom(self):
        self.assertEqual(net.parse_releases_atom(ATOM),
                         [("v2.0.0", "Rocket 2.0", "2026-11-20"), ("v2.1.0-beta.1", "2.1 beta", "2026-11-25")])

    def test_parse_expanded_assets(self):
        assets = net.parse_expanded_assets("acme", "rocket", EXPANDED)
        self.assertEqual([a.name for a in assets],
                         ["rocket-2.0.0-x86_64.AppImage", "rocket-2.0.0-win64.exe", "SHA256SUMS"])
        self.assertEqual(assets[0].url, "https://github.com/acme/rocket/releases/download/v2.0.0/"
                                        "rocket-2.0.0-x86_64.AppImage")
        self.assertAlmostEqual(assets[0].size, 95.4 * 1024 ** 2, delta=1024)
        self.assertEqual(assets[2].size, 312)

    def test_falls_back_to_web_when_rate_limited(self):
        def fake_text(url, limit=0):
            if url.endswith("releases.atom"):
                return url, ATOM
            if "expanded_assets/v2.0.0" in url:
                return url, EXPANDED
            return url, "<html></html>"

        with mock.patch.object(net, "fetch_json", side_effect=net.RateLimited("limit")), \
                mock.patch.object(net, "fetch_text", side_effect=fake_text), \
                mock.patch.object(net, "machine_arch", return_value="x86_64"), \
                mock.patch.object(net, "distro_family", return_value="other"):
            rels = net.github_releases("acme", "rocket")
        self.assertEqual([r.tag for r in rels], ["v2.0.0", "v2.1.0-beta.1"])
        self.assertTrue(rels[1].prerelease)
        self.assertEqual(rels[0].assets[0].name, "rocket-2.0.0-x86_64.AppImage")
        self.assertTrue(rels[0].assets[0].recommended)
        self.assertIn("codeload.github.com/acme/rocket/tar.gz/v2.0.0", rels[0].source_url)

    def test_not_found_is_not_masked(self):
        with mock.patch.object(net, "fetch_json", side_effect=net.NetError("Not found (x)")):
            with self.assertRaises(net.NetError):
                net.github_releases("acme", "nope")

    def test_url_helpers(self):
        self.assertEqual(net.github_tag_in("https://github.com/a/b/releases/tag/v1.2%2B3"), "v1.2+3")
        self.assertTrue(net.is_github_asset_url("https://github.com/a/b/releases/download/v1/x.deb"))
        self.assertFalse(net.is_github_asset_url("https://github.com/a/b"))


class ChecksumTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.f = Path(self.tmp.name) / "app.AppImage"
        self.f.write_bytes(b"hello world")
        self.good = net.sha256_of(self.f)

    def tearDown(self):
        self.tmp.cleanup()

    def test_digest_from_api(self):
        a = net.Asset("app.AppImage", "u", digest="sha256:" + self.good)
        self.assertEqual(net.verify_download(self.f, a, [a]), self.good)
        bad = net.Asset("app.AppImage", "u", digest="sha256:" + "0" * 64)
        with self.assertRaises(net.ChecksumMismatch):
            net.verify_download(self.f, bad, [bad])
        self.assertFalse(self.f.exists())

    def test_checksum_file(self):
        a = net.Asset("app.AppImage", "u1")
        sums = net.Asset("SHA256SUMS", "u2")
        text = f"{'1' * 64}  other.deb\n{self.good} *app.AppImage\n"
        with mock.patch.object(net, "fetch_text", return_value=("u2", text)):
            self.assertEqual(net.verify_download(self.f, a, [a, sums]), self.good)

    def test_nothing_to_check(self):
        a = net.Asset("app.AppImage", "u1")
        self.assertIsNone(net.verify_download(self.f, a, [a]))


def make_src_tar(path: Path, files: dict):
    with tarfile.open(path, "w:gz") as tf:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o755 if name.endswith(".sh") else 0o644
            tf.addfile(info, io.BytesIO(data))


C_HELLO = b'#include <stdio.h>\nint main(void){puts("hi");return 0;}\n'


class BuilderTests(TempHome):
    def test_detect(self):
        d = self.home / "p"
        d.mkdir()
        (d / "Cargo.toml").write_text('[package]\nname = "zap"\nversion = "0.1.0"\n')
        self.assertEqual(builder.detect(d).key, "cargo")
        (d / "Cargo.toml").unlink()
        (d / "CMakeLists.txt").write_text("")
        self.assertEqual(builder.detect(d).key, "cmake")
        (d / "CMakeLists.txt").unlink()
        (d / "Makefile").write_text("")
        self.assertEqual(builder.detect(d).key, "make")
        (d / "Makefile").unlink()
        self.assertIsNone(builder.detect(d))

    def test_missing_library_parsing(self):
        out = ("Package 'gtk4', required by 'virtual:world', not found\n"
               "Run-time dependency libadwaita-1 found: NO (tried pkgconfig)\n")
        self.assertEqual(builder.missing_libraries(out), ["gtk4", "libadwaita-1"])
        self.assertEqual(builder.packages_for(["cargo", "cc"], "debian"), ["cargo", "build-essential"])
        self.assertEqual(builder.packages_for(["cargo"], "arch"), ["rust"])

    @unittest.skipUnless(shutil.which("make") and shutil.which("cc"), "needs make and a C compiler")
    def test_build_make_project_and_uninstall(self):
        src = self.home / "hello-1.0-source.tar.gz"
        make_src_tar(src, {"hello-1.0/hello.c": C_HELLO, "hello-1.0/Makefile": (
            b"PREFIX ?= /usr/local\nall: hello\nhello: hello.c\n\tcc -o hello hello.c\n"
            b"install: hello\n\tinstall -Dm755 hello $(DESTDIR)$(PREFIX)/bin/hello\n")})
        rec = builder.build_and_install(src, "Hello", "https://github.com/x/hello", "v1.0", self.logs.append)
        exe = self.home / ".local/bin/hello"
        self.assertTrue(exe.is_file() and os.access(exe, os.X_OK))
        self.assertEqual(rec["exec"], str(exe))
        self.assertTrue((self.home / ".local/share/applications/interstellar-hello.desktop").exists())
        self.assertIn("Terminal=true", (self.home / ".local/share/applications/interstellar-hello.desktop").read_text())
        installer.uninstall(rec, self.logs.append)
        self.assertFalse(exe.exists())

    @unittest.skipUnless(shutil.which("cmake") and shutil.which("cc") and shutil.which("make"), "needs cmake")
    def test_build_cmake_project(self):
        src = self.home / "cm-source.tar.gz"
        make_src_tar(src, {"cm/main.c": C_HELLO, "cm/CMakeLists.txt": (
            b"cmake_minimum_required(VERSION 3.10)\nproject(cmhello C)\nadd_executable(cmhello main.c)\n"
            b"install(TARGETS cmhello DESTINATION bin)\n")})
        rec = builder.build_and_install(src, "cmhello", "", "", self.logs.append)
        self.assertTrue((self.home / ".local/bin/cmhello").is_file())
        self.assertIn(str(self.home / ".local/bin/cmhello"), rec["files"])

    def test_build_failure_reports_missing_libs(self):
        src = self.home / "broken-source.tar.gz"
        make_src_tar(src, {"b/Makefile": b"all:\n\t@echo \"No package 'gtk+-3.0' found\"; exit 1\ninstall:\n"})
        with self.assertRaises(builder.BuildFailed) as ctx:
            builder.build_and_install(src, "broken", "", "", self.logs.append)
        self.assertEqual(ctx.exception.missing, ["gtk+-3.0"])


class RobustnessTests(TempHome):
    def test_appimage_without_fuse_uses_extract_and_run(self):
        src = self.home / "Tool-x86_64.AppImage"
        src.write_text("#!/bin/sh\nexit 0\n")
        with mock.patch.object(installer, "appimage_can_mount", return_value=False):
            rec = installer.install(src, self.logs.append)
        desktop = Path(self.home / ".local/share/applications" / rec["desktop_id"]).read_text()
        self.assertIn("Exec=env APPIMAGE_EXTRACT_AND_RUN=1 ", desktop)
        wrapper = (self.home / ".local/bin/tool").read_text()
        self.assertIn("APPIMAGE_EXTRACT_AND_RUN=1", wrapper)
        installer.uninstall(rec, self.logs.append)
        self.assertFalse((self.home / ".local/bin/tool").exists())

    def test_zip_binary_without_exec_bit(self):
        z = self.home / "zipped-linux-x64.zip"
        elf = b"\x7fELF" + b"\0" * 60
        with zipfile.ZipFile(z, "w") as zf:
            zf.writestr("zipped/zipped", elf)  # no permission bits stored
        rec = installer.install(z, self.logs.append)
        self.assertTrue(os.access(rec["exec"], os.X_OK))

    def test_path_is_added_once(self):
        (self.home / ".zshrc").write_text("# my zshrc\n")
        with mock.patch.dict(os.environ, {"PATH": "/usr/bin:/bin"}):
            installer.ensure_path(self.logs.append)
            installer.ensure_path(self.logs.append)
        text = (self.home / ".zshrc").read_text()
        self.assertEqual(text.count('export PATH="$HOME/.local/bin:$PATH"'), 1)

    def test_no_pkexec_asks_for_terminal(self):
        with mock.patch.object(installer.os, "geteuid", return_value=1000), \
                mock.patch.object(installer.shutil, "which", side_effect=lambda c: "/usr/bin/sudo" if c == "sudo" else None):
            with self.assertRaises(installer.NeedsTerminal):
                installer.privileged(["apt-get", "install", "x"])


if __name__ == "__main__":
    unittest.main()


class SourceUpdateTests(TempHome):
    def test_built_apps_update_by_rebuilding(self):
        from interstellar import updates
        rec = {"id": "1", "name": "Zap", "kind": "source", "version": "v0.1.0",
               "file": "zap-v0-1-0-source.tar.gz", "source": "https://github.com/acme/zap"}
        rel = net.Release("v0.2.0", "", False, "", [], net._source_url("acme", "zap", "v0.2.0"))
        with mock.patch.object(net, "github_releases", return_value=[rel]):
            upd = updates.check_record(rec)
        self.assertEqual(upd.latest, "v0.2.0")
        self.assertTrue(upd.asset.name.startswith("Source code"))
