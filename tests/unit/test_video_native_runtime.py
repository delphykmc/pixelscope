import hashlib
import os
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from pixelscope.video import VideoError, _abi
from pixelscope.video import runtime as r


def pe_bytes():
    return b"MZ" + bytes(58) + struct.pack("<I", 64) + b"PE\0\0\x64\x86"


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.archive = self.root / "sdk.zip"
        self.bridge = self.root / r.BRIDGE_NAME
        self.bridge.write_bytes(pe_bytes())
        with zipfile.ZipFile(self.archive, "w") as package:
            for stem in ("avcodec", "avformat", "avutil", "swscale", "swresample"):
                package.writestr(f"sdk/bin/{stem}-1.dll", pe_bytes())
        patches = patch.multiple(
            r,
            BRIDGE_SHA256=hashlib.sha256(pe_bytes()).hexdigest(),
            SDK_SHA256=hashlib.sha256(self.archive.read_bytes()).hexdigest(),
        )
        patches.start()
        self.addCleanup(patches.stop)

    def stage(self):
        return r.stage_owner_runtime(self.bridge, self.archive, self.root / "runtime")

    def test_verified_inventory_and_tamper(self):
        directory = self.stage()
        self.assertEqual(len(r._verified_files(directory, self.archive)), 6)
        (directory / "avcodec-1.dll").write_bytes(b"tampered")
        with self.assertRaisesRegex(VideoError, "RUNTIME_DLL_HASH_MISMATCH"):
            r._verified_files(directory, self.archive)

    def test_extra_missing_archive(self):
        directory = self.stage()
        (directory / "unapproved.dll").write_bytes(pe_bytes())
        with self.assertRaisesRegex(VideoError, "RUNTIME_DLL_INVENTORY"):
            r._verified_files(directory, self.archive)
        (directory / "unapproved.dll").unlink()
        (directory / "avutil-1.dll").unlink()
        with self.assertRaisesRegex(VideoError, "RUNTIME_DLL_INVENTORY"):
            r._verified_files(directory, self.archive)
        self.archive.write_bytes(b"tampered")
        with self.assertRaisesRegex(VideoError, "SDK_HASH_MISMATCH"):
            r._verified_files(directory, self.archive)

    def test_malicious_inventory(self):
        with zipfile.ZipFile(self.archive, "a") as package:
            package.writestr("../bin/file.dll", pe_bytes())
        with (
            patch.object(r, "SDK_SHA256", hashlib.sha256(self.archive.read_bytes()).hexdigest()),
            self.assertRaisesRegex(VideoError, "SDK_DLL_INVENTORY"),
        ):
            self.stage()

    @unittest.skipIf(os.name == "nt", "symlinks may require Windows privileges")
    def test_symlink_and_unsupported_os(self):
        target = self.stage()
        link = self.root / "link"
        link.symlink_to(target, target_is_directory=True)
        with self.assertRaisesRegex(VideoError, "RUNTIME_REPARSE_POINT"):
            r._verified_files(link, self.archive)
        with self.assertRaisesRegex(VideoError, "RUNTIME_WINDOWS_REQUIRED"):
            r.load_runtime(target, self.archive)

    def test_module_collision(self):
        directory = self.stage()
        files = r._verified_files(directory, self.archive)
        with (
            patch.object(r, "_loaded_modules", return_value=[self.bridge]),
            self.assertRaisesRegex(VideoError, "RUNTIME_DLL_COLLISION"),
        ):
            r._check_collisions(files)
        with (
            patch.object(r, "_loaded_modules", return_value=[files[r.BRIDGE_NAME]]),
            self.assertRaisesRegex(VideoError, "RUNTIME_DLL_PRELOADED"),
        ):
            r._check_collisions(files, reject_preloaded=True)
        with (
            patch.object(r, "_loaded_modules", return_value=[]),
            self.assertRaisesRegex(VideoError, "RUNTIME_BRIDGE_NOT_LOADED"),
        ):
            r._check_collisions(files, require_bridge=True)

    def test_abi_exports(self):
        with self.assertRaisesRegex(VideoError, "ABI_EXPORT_MISSING"):
            _abi.bind(object())


if __name__ == "__main__":
    unittest.main()
