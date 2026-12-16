#!/usr/bin/env python3
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
import subprocess
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "release", Path(__file__).with_name("release_assets.py"))
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.previous = Path.cwd()
        self.temporary = tempfile.TemporaryDirectory()
        os.chdir(self.temporary.name)
        self.directory = Path("release_assets/first")
        self.source = Path("bin/targets/x86/64")
        self.source.mkdir(parents=True)
        Path("first.diffconfig").write_text("config")
        rules = Path("package/external/nikki-profile-default/rules.mk")
        rules.parent.mkdir(parents=True)
        rules.write_text("rules")

    def tearDown(self):
        os.chdir(self.previous)
        self.temporary.cleanup()

    def package(self):
        (self.source / "openwrt-2026-10-15-device.bin").write_bytes(b"firmware")
        (self.source / "profiles.json").write_text("{}")
        release.package("first")

    def remote_assets(self):
        return [
            {"id": i, "name": path.name, "size": path.stat().st_size,
             "state": "uploaded", "digest": "sha256:" + release.digest(path)}
            for i, path in enumerate(sorted(self.directory.iterdir()), 1)
        ]

    def test_failed_target_does_not_select_another_targets_successful_artifact(self):
        entries = [{"id": 7, "name": "firmware-first", "expired": False},
                   {"id": 8, "name": "firmware-second", "expired": True}]
        with patch.object(release, "artifacts", return_value=entries), \
                patch.object(release, "output") as output:
            release.select("first")
            output.assert_called_with("artifact_id", 7)
            release.select("second")
            output.assert_called_with("artifact_id", "")

    def test_package_names_and_checksums_are_target_scoped(self):
        self.package()
        checksum = self.directory / "sha256sums-first.txt"
        self.assertEqual({"first--openwrt-2026-10-15-device.bin", "first--profiles.json",
                          "first--first.diffconfig", "first--nikki-rules.buildinfo"},
                         release.checksum_names(checksum.read_text()))
        self.assertEqual(5, len(list(self.directory.iterdir())))
        for path in self.directory.iterdir():
            self.assertFalse(path.is_symlink())
        self.assertNotIn("sha256sums-first.txt", checksum.read_text())

    def test_collection_rejects_ambiguous_targets_and_symlink_images(self):
        (self.source / "image.bin").symlink_to(Path("first.diffconfig").resolve())
        with self.assertRaisesRegex(ValueError, "Unexpected release asset"):
            release.package("first")
        (self.source.parent / "other").mkdir()
        with self.assertRaisesRegex(ValueError, "Expected one"):
            release.package("first")

    def test_empty_and_non_firmware_directories_are_rejected(self):
        for files in (False, True):
            with self.subTest(files=files):
                if files:
                    (self.source / "profiles.json").write_text("{}")
                with self.assertRaisesRegex(ValueError, "firmware"):
                    release.package("first")

    def test_checksum_index_rejects_unsafe_or_malformed_names(self):
        for name in ("../other.bin", "/absolute.bin", "a\\b.bin", "other/file.bin"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                release.checksum_names("a" * 64 + "  " + name + "\n")
        with self.assertRaises(ValueError):
            release.checksum_names("not-a-checksum  image.bin\n")

    def test_missing_release_is_allowed_but_api_outage_is_not(self):
        with patch.object(release, "api", side_effect=subprocess.CalledProcessError(
                1, ["gh"], output=b'{"status":"404"}')):
            self.assertIsNone(release.get_release("nightly"))
        with patch.object(release, "api", side_effect=subprocess.CalledProcessError(
                1, ["gh"], output=b'{"status":"503"}')):
            with self.assertRaises(subprocess.CalledProcessError):
                release.get_release("nightly")

    def test_verified_upload_retires_only_this_targets_old_assets(self):
        self.package()
        release.write_json(release.PREVIOUS, {
            "target": "first", "tag": "nightly", "release_id": 99})
        old = [
            {"id": 11, "name": "first--openwrt-2026-10-14-device.bin"},
            {"id": 12, "name": "first-extra--openwrt-2026-10-14-device.bin"},
            {"id": 13, "name": "legacy-first.bin"},
            {"id": 14, "name": "unrelated.bin"},
            {"id": 15, "name": "sha256sums-all.txt"},
        ]
        with patch.object(release, "get_release", return_value={"id": 99}), \
                patch.object(release, "assets", return_value=self.remote_assets() + old), \
                patch.object(release, "api") as api:
            release.retire("first", "nightly", self.directory)
        self.assertEqual([("releases/assets/11", "DELETE")],
                         [call.args for call in api.call_args_list])

    def test_failed_incomplete_or_changed_upload_keeps_previous_assets(self):
        self.package()
        release.write_json(release.PREVIOUS, {
            "target": "first", "tag": "nightly", "release_id": 99})
        complete = self.remote_assets()
        for entries in (complete[:-1], [{**entry, "digest": "sha256:" + "f" * 64}
                                        for entry in complete]):
            with self.subTest(entries=entries), \
                    patch.object(release, "get_release", return_value={"id": 99}), \
                    patch.object(release, "assets", return_value=entries), \
                    patch.object(release, "api") as api:
                with self.assertRaisesRegex(ValueError, "not confirmed"):
                    release.retire("first", "nightly", self.directory)
                api.assert_not_called()

    def test_replaced_release_or_wrong_target_receipt_never_deletes(self):
        self.package()
        for changed in ({"target": "second"}, {"release_id": 100}):
            release.write_json(release.PREVIOUS, {
                "target": "first", "tag": "nightly", "release_id": 99,
                **changed})
            with patch.object(release, "get_release", return_value={"id": 99}), \
                    patch.object(release, "api") as api:
                with self.assertRaisesRegex(ValueError, "identity"):
                    release.retire("first", "nightly", self.directory)
                api.assert_not_called()

    def test_empty_replacement_cannot_remove_previous_firmware(self):
        self.directory.mkdir(parents=True)
        (self.directory / "sha256sums-first.txt").touch()
        release.write_json(release.PREVIOUS, {
            "target": "first", "tag": "nightly", "release_id": 99})
        with patch.object(release, "get_release", return_value={"id": 99}), \
                patch.object(release, "assets", return_value=[]), \
                patch.object(release, "api") as api:
            with self.assertRaisesRegex(ValueError, "invalid target payload"):
                release.retire("first", "nightly", self.directory)
            api.assert_not_called()


if __name__ == "__main__":
    unittest.main()
