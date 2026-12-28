"""Windows and Linux update files, signed with a key made for the test. The publisher's keys are never read."""

import base64
import io
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest

import desktop_update

VERSION = "9.8.7"


def ar_member(name, data):
    header = f"{name:<16}{0:<12}{0:<6}{0:<6}{'100644':<8}{len(data):<10}`\n".encode()
    return header + data + b"\n" * (len(data) % 2)


def deb(package="cortex-case", version=VERSION, arch="amd64"):
    control = f"Package: {package}\nVersion: {version}\nArchitecture: {arch}\n".encode()
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w:gz") as tar:
        info = tarfile.TarInfo("./control")
        info.size = len(control)
        tar.addfile(info, io.BytesIO(control))
    return b"!<arch>\n" + ar_member("debian-binary", b"2.0\n") + ar_member("control.tar.gz", raw.getvalue())


def appimage(machine=62):
    return b"\x7fELF\x02\x01\x01\x00AI\x02".ljust(18, b"\0") + machine.to_bytes(2, "little") + b"\0" * 60


def installer(version=VERSION):
    # The version text sits across the edge of a read block.
    return b"MZ".ljust(2**20 - 5, b"\0") + version.encode("utf-16-le") + b"\0" * 9


class DesktopUpdate(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def file(self, name, data):
        path = self.root / name
        path.write_bytes(data)
        return path

    def test_system_and_processor_come_from_the_package(self):
        for name, data, expected in (
            (f"Cortex Case_{VERSION}_amd64.deb", deb(), ("linux", "x86_64", "deb")),
            ("renamed.deb", deb(arch="arm64"), ("linux", "aarch64", "deb")),
            (f"Cortex Case_{VERSION}_amd64.AppImage", appimage(), ("linux", "x86_64", "AppImage")),
            (f"Cortex Case_{VERSION}_aarch64.AppImage", appimage(183), ("linux", "aarch64", "AppImage")),
            (f"Cortex Case_{VERSION}_x64-setup.exe", installer(), ("windows", "x86_64", "exe")),
        ):
            with self.subTest(name=name):
                self.assertEqual(desktop_update.describe(self.file(name, data), VERSION), expected)

    def test_another_product_version_processor_or_file_is_refused(self):
        for name, data in (
            ("a.deb", deb(package="other")), ("a.deb", deb(version="9.8.6")), ("a.deb", deb(arch="riscv64")),
            ("a.deb", b"not a package"), (f"a_{VERSION}_amd64.AppImage", b"\x7fELF" + b"\0" * 60),
            ("a_9.8.6_amd64.AppImage", appimage()), (f"a_{VERSION}_armv7.AppImage", appimage(40)),
            (f"a_{VERSION}_x64-setup.exe", installer("9.8.6")), ("a_9.8.6_x64-setup.exe", installer()),
            (f"a_{VERSION}_x86-setup.exe", installer()), (f"a_{VERSION}_x64.msi", b"anything"), ("a.deb", b""),
        ):
            with self.subTest(name=name), self.assertRaises(ValueError):
                desktop_update.describe(self.file(name, data), VERSION)

    @unittest.skipUnless(desktop_update.TAURI.exists(), "needs npm ci in apps/legal/desktop")
    def test_update_file_carries_the_package_and_a_signature_that_names_it(self):
        key = self.root / "desktop.key"
        subprocess.run([desktop_update.TAURI, "signer", "generate", "--ci", "-p", "", "-w", key],
                       stdout=subprocess.DEVNULL, check=True)
        out = self.root / "out"
        for name, data, result, signed in (
            ("a.deb", deb(), "linux-x86_64-deb.cortexlinux", "linux-x86_64.deb"),
            (f"a_{VERSION}_x64-setup.exe", installer(), "windows-x86_64-exe.cortexwin", "windows-x86_64.exe"),
        ):
            with self.subTest(name=name):
                source = self.file(name, data)
                packed = desktop_update.pack(source, out, key, VERSION)
                self.assertEqual(packed.name, f"CORTEX-CASE-{VERSION}-{result}")
                raw = packed.read_bytes()
                size = int.from_bytes(raw[-4:], "big")
                self.assertEqual(raw[:-4 - size], data)
                comment = base64.b64decode(raw[-4 - size:-4]).decode().splitlines()[2]
                self.assertIn(f"\tfile:CORTEX-CASE-{VERSION}-{signed}\tversion:{VERSION}", comment)
                with self.assertRaisesRegex(ValueError, "already exists"):
                    desktop_update.pack(source, out, key, VERSION)
        self.assertEqual(len(list(out.iterdir())), 2)
        with self.assertRaisesRegex(ValueError, "signing key"):
            desktop_update.pack(source, self.root / "none", self.root / "absent.key", VERSION)


if __name__ == "__main__":
    unittest.main()
