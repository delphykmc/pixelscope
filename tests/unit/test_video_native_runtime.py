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
            SDK_DLL_SHA256={
                f"{stem}-1.dll": hashlib.sha256(pe_bytes()).hexdigest()
                for stem in ("avcodec", "avformat", "avutil", "swscale", "swresample")
            },
            _RUNTIME=None,
            _IDENTITY=None,
            _PINNED_LIBRARY=None,
            _LOAD_FAILED=False,
        )
        patches.start()
        self.addCleanup(patches.stop)

    def stage(self):
        return r.stage_owner_runtime(self.bridge, self.archive, self.root / "runtime")

    def test_stage_bridge_pin_mismatch_reports_both_checkouts(self):
        old = "ece410ffcfd7b15d13f77cff6d1b0750bdbdb0547710141ed440d04a88f958d7"
        new = "c2e01708f88ac12750c5f537454665b5c71bfe82e57e1ede746355da42fc086c"
        with (
            patch.object(r, "BRIDGE_SHA256", old),
            patch.object(r, "_digest", return_value=new),
            self.assertRaises(VideoError) as error,
        ):
            self.stage()
        self.assertEqual(error.exception.code, "RUNTIME_BRIDGE_HASH_MISMATCH")
        message = str(error.exception)
        self.assertIn("expected SHA256=ece410ff, actual=c2e01708", message)
        self.assertIn("expected pin: video/v03b2-viewer-alignment", message)
        self.assertIn("video/v03b4-runtime-reuse", message)
        self.assertIn("supplied DLL pin: video/v03c2-viewer-idle-index", message)
        self.assertNotIn(str(self.root), message)
        self.assertFalse((self.root / "runtime").exists())

    def test_bridge_load_mismatch_and_unknown_prefix_collision(self):
        directory = self.stage()
        old = "ece410ffcfd7b15d13f77cff6d1b0750bdbdb0547710141ed440d04a88f958d7"
        new = "c2e01708f88ac12750c5f537454665b5c71bfe82e57e1ede746355da42fc086c"
        original_digest = r._digest

        def digest(stream):
            if getattr(stream, "name", None) == str(directory / r.BRIDGE_NAME):
                return old
            return original_digest(stream)

        with (
            patch.object(r, "BRIDGE_SHA256", new),
            patch.object(r, "_digest", side_effect=digest),
            self.assertRaises(VideoError) as error,
        ):
            r._verified_files(directory)
        self.assertEqual(error.exception.code, "RUNTIME_DLL_HASH_MISMATCH")
        self.assertIn("expected SHA256=c2e01708, actual=ece410ff", str(error.exception))
        self.assertIn("expected pin: video/v03c2-viewer-idle-index", str(error.exception))
        self.assertIn("video/v03b4-runtime-reuse", str(error.exception))
        unknown = old[:8] + "0" * 56
        self.assertIn(
            "supplied DLL pin: unrecognized candidate",
            str(r._bridge_hash_error("RUNTIME_BRIDGE_HASH_MISMATCH", unknown)),
        )

    def test_verified_inventory_and_tamper(self):
        directory = self.stage()
        self.assertEqual(len(r._verified_files(directory)), 6)
        (directory / "avcodec-1.dll").write_bytes(b"tampered")
        with self.assertRaisesRegex(VideoError, "RUNTIME_DLL_HASH_MISMATCH") as error:
            r._verified_files(directory)
        self.assertIn("avcodec-1.dll: expected SHA256=", str(error.exception))
        self.assertIn(hashlib.sha256(b"tampered").hexdigest()[:8], str(error.exception))

    def test_extra_missing_archive(self):
        directory = self.stage()
        (directory / "unapproved.dll").write_bytes(pe_bytes())
        with self.assertRaisesRegex(VideoError, "RUNTIME_DLL_INVENTORY"):
            r._verified_files(directory)
        (directory / "unapproved.dll").unlink()
        (directory / "avutil-1.dll").unlink()
        with self.assertRaisesRegex(VideoError, "RUNTIME_DLL_INVENTORY"):
            r._verified_files(directory)
        self.archive.write_bytes(b"tampered")
        with self.assertRaisesRegex(VideoError, "SDK_HASH_MISMATCH"):
            r.verify_sdk_manifest(self.archive)

    def test_sdk_manifest_exact_dll_inventory_and_hashes(self):
        r.verify_sdk_manifest(self.archive)
        for pins in (
            {**r.SDK_DLL_SHA256, "extra.dll": "0" * 64},
            {name: digest for name, digest in r.SDK_DLL_SHA256.items() if name != "avutil-1.dll"},
            {**r.SDK_DLL_SHA256, "avutil-1.dll": "0" * 64},
        ):
            with (
                patch.object(r, "SDK_DLL_SHA256", pins),
                self.assertRaisesRegex(VideoError, "SDK_DLL_PIN_MISMATCH"),
            ):
                r.verify_sdk_manifest(self.archive)

    def test_first_load_never_opens_sdk_archive(self):
        directory = self.stage()
        load, _ = self.mock_native_load(directory)
        # The ZIP isn't an executable dependency: an unreadable/invalid
        # archive must not replace the independently pinned DLL verification.
        self.archive.write_bytes(b"invalid ZIP")
        with (
            patch.object(r, "_sdk", side_effect=AssertionError("unexpected ZIP read")),
            patch.object(r.zipfile, "ZipFile", side_effect=AssertionError("unexpected ZIP open")),
            patch.object(r, "_digest", wraps=r._digest) as digest,
        ):
            r.load_runtime(directory, self.archive)
            self.assertEqual(digest.call_count, len(r.SDK_DLL_SHA256) + 1)
        load.assert_called_once()
        with self.assertRaisesRegex(VideoError, "SDK_HASH_MISMATCH"):
            r.verify_sdk_manifest(self.archive)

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
            r._verified_files(link)
        with self.assertRaisesRegex(VideoError, "RUNTIME_WINDOWS_REQUIRED"):
            r.load_runtime(target, self.archive)

    def test_module_collision(self):
        directory = self.stage()
        files = r._verified_files(directory)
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

    def mock_native_load(self, directory):
        platform = patch.object(r, "_check_platform")
        loader = patch.object(r.c, "CDLL")
        binding = patch.object(r, "bind")
        modules = patch.object(r, "_loaded_modules", side_effect=[[], [directory / r.BRIDGE_NAME]])
        for item in (platform, loader, binding, modules):
            self.addCleanup(item.stop)
        platform.start()
        load = loader.start()
        binding.start()
        loaded = modules.start()
        return load, loaded

    def test_runtime_reused_without_hashing_or_reloading(self):
        directory = self.stage()
        load, loaded = self.mock_native_load(directory)
        with patch.object(r, "_digest", wraps=r._digest) as digest:
            runtime = r.load_runtime(directory, self.archive)
            self.assertGreater(digest.call_count, 0)
        loaded.side_effect = None
        loaded.return_value = [directory / r.BRIDGE_NAME]
        with (
            patch.object(r, "_digest", side_effect=AssertionError("unexpected hash")),
            patch.object(r, "_check_pe", side_effect=AssertionError("unexpected PE read")),
        ):
            self.assertIs(r.load_runtime(directory, self.archive), runtime)
            self.assertIs(r.load_runtime(directory, self.archive), runtime)
            loaded.return_value = [self.bridge]
            with self.assertRaisesRegex(VideoError, "RUNTIME_DLL_COLLISION"):
                r.load_runtime(directory, self.archive)
        load.assert_called_once()

    def test_cached_runtime_detects_changed_dll(self):
        directory = self.stage()
        load, _ = self.mock_native_load(directory)
        r.load_runtime(directory, self.archive)
        dll = directory / "avcodec-1.dll"
        dll.write_bytes(b"tampered")
        with (
            patch.object(r, "_digest", side_effect=AssertionError("unexpected hash")),
            self.assertRaisesRegex(VideoError, "RUNTIME_FILES_CHANGED_RESTART_REQUIRED"),
        ):
            r.load_runtime(directory, self.archive)
        load.assert_called_once()

    def test_cached_runtime_detects_changed_archive(self):
        directory = self.stage()
        load, _ = self.mock_native_load(directory)
        r.load_runtime(directory, self.archive)
        self.archive.write_bytes(b"changed archive")
        with (
            patch.object(r, "_digest", side_effect=AssertionError("unexpected hash")),
            self.assertRaisesRegex(VideoError, "RUNTIME_FILES_CHANGED_RESTART_REQUIRED"),
        ):
            r.load_runtime(directory, self.archive)
        load.assert_called_once()

    def test_cached_runtime_rejects_alternate_paths_and_inventory(self):
        directory = self.stage()
        alternate = self.root / "alternate.zip"
        alternate.write_bytes(self.archive.read_bytes())
        other_directory = self.root / "other"
        other_directory.mkdir()
        load, _ = self.mock_native_load(directory)
        r.load_runtime(directory, self.archive)
        with patch.object(r, "_digest", side_effect=AssertionError("unexpected hash")):
            with self.assertRaisesRegex(VideoError, "RUNTIME_IDENTITY_CONFLICT"):
                r.load_runtime(directory, alternate)
            with self.assertRaisesRegex(VideoError, "RUNTIME_IDENTITY_CONFLICT"):
                r.load_runtime(other_directory, self.archive)
            extra = directory / "extra.dll"
            extra.write_bytes(pe_bytes())
            with self.assertRaisesRegex(VideoError, "RUNTIME_DLL_INVENTORY"):
                r.load_runtime(directory, self.archive)
            extra.unlink()
            (directory / "avutil-1.dll").unlink()
            with self.assertRaisesRegex(VideoError, "RUNTIME_DLL_INVENTORY"):
                r.load_runtime(directory, self.archive)
        load.assert_called_once()

    def test_first_verification_failure_does_not_cache_or_load(self):
        directory = self.stage()
        load, _ = self.mock_native_load(directory)
        (directory / "avcodec-1.dll").write_bytes(b"tampered")
        with self.assertRaisesRegex(VideoError, "RUNTIME_DLL_HASH_MISMATCH"):
            r.load_runtime(directory, self.archive)
        self.assertIsNone(r._RUNTIME)
        self.assertIsNone(r._IDENTITY)
        load.assert_not_called()

    def test_failed_native_load_requires_restart(self):
        directory = self.stage()
        load, _ = self.mock_native_load(directory)
        load.side_effect = OSError("load failed")
        with self.assertRaisesRegex(VideoError, "RUNTIME_LOAD_FAILED"):
            r.load_runtime(directory, self.archive)
        self.assertIsNone(r._RUNTIME)
        self.assertIsNone(r._IDENTITY)
        with self.assertRaisesRegex(VideoError, "RUNTIME_RESTART_REQUIRED"):
            r.load_runtime(directory, self.archive)
        load.assert_called_once()

    def test_abi_exports(self):
        with self.assertRaisesRegex(VideoError, "ABI_EXPORT_MISSING"):
            _abi.bind(object())


if __name__ == "__main__":
    unittest.main()
