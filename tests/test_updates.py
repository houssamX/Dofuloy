"""Offline tests for the single-file Dofuloy release and updater."""

import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch

import updates


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.target = self.root / "Dofuloy-V1.0.1.exe"
        self.target.write_bytes(b"MZ old executable")
        self.data = b"MZ new executable"
        self.release = self.make_release(self.data)
        self.stamp = self.target.stat().st_mtime_ns

    @staticmethod
    def make_release(data):
        url = f"https://github.com/{updates.REPOSITORY}/releases/download/V1.0.2/Dofuloy-V1.0.2.exe"
        return updates.Release("V1.0.2", url, len(data), hashlib.sha256(data).hexdigest())

    def prepare(self, data=None, release=None):
        response = MagicMock()
        response.__enter__.return_value = response
        response.iter_content.return_value = [self.data if data is None else data]
        with patch.object(updates.requests, "get", return_value=response):
            return updates.prepare_update(self.root, release or self.release)

    def test_selects_newer_exe_from_correct_github_release(self):
        response = MagicMock(status_code=200)
        asset = dict(name="Dofuloy-V1.0.2.exe", browser_download_url=self.release.url,
                     digest=f"sha256:{self.release.sha256}", size=self.release.size)
        response.json.return_value = {"tag_name": self.release.tag, "assets": [asset]}
        with patch.object(updates.requests, "get", return_value=response):
            self.assertEqual(updates.latest_update("V1.0.1"), self.release)
            self.assertIsNone(updates.latest_update("V1.0.2"))
            self.assertIsNone(updates.latest_update("V1.0.10"))
            asset["browser_download_url"] = "https://example.com/other.exe"
            with self.assertRaises(updates.UpdateError):
                updates.latest_update("V1.0.1")

    def test_falls_back_to_release_page_when_api_is_rate_limited(self):
        limited = MagicMock(status_code=403)
        redirect = MagicMock(status_code=302, headers={
            "Location": f"/{updates.REPOSITORY}/releases/tag/V1.0.2",
        })
        redirect.__enter__.return_value = redirect
        metadata = MagicMock(status_code=200)
        metadata.json.return_value = {
            "version": "V1.0.2", "size": self.release.size, "sha256": self.release.sha256,
        }
        with patch.object(updates.requests, "get", side_effect=[limited, redirect, metadata]):
            self.assertEqual(updates.latest_update("V1.0.1"), self.release)
        with patch.object(updates.requests, "get", side_effect=[limited, redirect]):
            self.assertIsNone(updates.latest_update("V1.0.2"))

    def test_replaces_only_exe_and_restarts_at_its_original_path(self):
        stage = self.prepare()
        candidate = stage / updates.EXE
        state = self.root / "ui_state.json"
        state.write_text("saved state")
        self.assertEqual(self.target.read_bytes(), b"MZ old executable")
        with (patch.object(updates, "_wait_for_exit") as wait,
              patch.object(updates, "_wait_for_installed_processes") as wait_for_exe,
              patch.object(updates.subprocess, "Popen") as start):
            updates.run_installer(candidate, 123, self.target.name, self.stamp,
                                  "V1.0.2", "V1.0.1", "V1.0.2")
        wait.assert_called_once_with(123)
        wait_for_exe.assert_called_once_with(self.target)
        start.assert_called_once_with([str(self.target), "--clean-update", stage.name], cwd=self.root)
        self.assertEqual(self.target.read_bytes(), self.data)
        self.assertEqual(state.read_text(), "saved state")
        updates.clean_stage(self.root, stage.name)
        self.assertFalse(stage.exists())

    def test_rejects_bad_checksum_non_exe_and_wrong_version(self):
        with self.assertRaisesRegex(updates.UpdateError, "verification"):
            self.prepare(b"MZ corrupted data")
        non_exe = b"PK wrong file type"
        with self.assertRaisesRegex(updates.UpdateError, "Windows executable"):
            self.prepare(non_exe, self.make_release(non_exe))
        self.assertEqual(list((self.root / updates.STAGING).iterdir()), [])
        stage = self.prepare()
        with self.assertRaisesRegex(updates.UpdateError, "requested update"):
            updates.run_installer(stage / updates.EXE, 123, self.target.name,
                                  self.stamp, "V1.0.2", "V1.0.1", "V1.0.3")

    def test_restores_previous_executable_if_launch_fails(self):
        stage = self.prepare()
        with self.assertRaisesRegex(updates.UpdateError, "previous executable was restored"):
            updates.install_executable(stage / updates.EXE, self.target, self.stamp,
                                       MagicMock(side_effect=OSError))
        self.assertEqual(self.target.read_bytes(), b"MZ old executable")

    def test_waits_for_only_the_executable_being_updated(self):
        same = MagicMock(info={"exe": str(self.target)})
        other = MagicMock(info={"exe": str(self.root / "other" / self.target.name)})
        with patch.object(updates.psutil, "process_iter", return_value=[other, same]):
            updates._wait_for_installed_processes(self.target)
        same.wait.assert_called_once()
        other.wait.assert_not_called()

    def test_retries_after_windows_temporarily_locks_target(self):
        stage = self.prepare()
        original = Path.replace
        attempts = 0

        def replace(path, target):
            nonlocal attempts
            attempts += 1
            if attempts < 8:
                raise PermissionError("Sharing violation")
            return original(path, target)

        with patch.object(Path, "replace", replace), patch.object(updates.time, "sleep"):
            launch = MagicMock()
            updates.install_executable(stage / updates.EXE, self.target, self.stamp, launch)
        self.assertEqual(attempts, 8)
        self.assertEqual(self.target.read_bytes(), self.data)
        launch.assert_called_once()

    def test_fails_safely_if_older_bootstrap_still_blocks_executable(self):
        stage = self.prepare()
        with patch.object(Path, "replace", side_effect=PermissionError), patch.object(updates.time, "sleep"):
            with self.assertRaisesRegex(updates.UpdateError, "still blocking replacement"):
                updates.install_executable(stage / updates.EXE, self.target, self.stamp, MagicMock())
        self.assertEqual(self.target.read_bytes(), b"MZ old executable")
