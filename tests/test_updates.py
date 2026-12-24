"""Offline tests for GitHub release selection and the Windows updater."""

import hashlib
import io
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch
from zipfile import ZipFile

import updates


def build_zip(extra=None):
    data = io.BytesIO()
    with ZipFile(data, "w") as archive:
        for name, value in {
            "VERSION": "V1.0.1",
            updates.EXE: "new executable",
            "assets/dofuloy.png": "logo",
            "runtime.dll": "new runtime",
        }.items():
            archive.writestr(f"{updates.BUNDLE}/{name}", value)
        if extra:
            archive.writestr(extra, "unexpected")
    return data.getvalue()


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        (self.root / updates.EXE).write_text("old executable")
        (self.root / "VERSION").write_text("V1.0.0")
        (self.root / "ui_state.json").write_text("saved state")
        (self.root / "runtime.dll").write_text("old runtime")

    def release(self, archive):
        url = f"https://github.com/{updates.REPOSITORY}/releases/download/V1.0.1/Dofuloy-V1.0.1.zip"
        return updates.Release("V1.0.1", url, len(archive), hashlib.sha256(archive).hexdigest())

    def prepare(self, archive, release=None):
        response = MagicMock()
        response.__enter__.return_value = response
        response.iter_content.return_value = [archive]
        with patch.object(updates.requests, "get", return_value=response):
            return updates.prepare_update(self.root, release or self.release(archive))

    def test_uses_only_newer_versioned_github_assets(self):
        release = self.release(build_zip())
        response = MagicMock(status_code=200)
        asset = dict(name="Dofuloy-V1.0.1.zip", browser_download_url=release.url,
                     digest=f"sha256:{release.sha256}", size=release.size)
        response.json.return_value = {"tag_name": release.tag, "assets": [asset]}
        with patch.object(updates.requests, "get", return_value=response):
            self.assertEqual(updates.latest_update("V1.0.0"), release)
            self.assertIsNone(updates.latest_update("V1.0.1"))
            self.assertIsNone(updates.latest_update("V1.0.10"))
            asset["browser_download_url"] = "https://example.com/other.zip"
            with self.assertRaises(updates.UpdateError):
                updates.latest_update("V1.0.0")

    def test_verified_package_updates_executable_and_preserves_user_data(self):
        stage = self.prepare(build_zip())
        self.assertEqual((self.root / updates.EXE).read_text(), "old executable")
        updates.install_files(self.root, stage)
        self.assertEqual((self.root / updates.EXE).read_text(), "new executable")
        self.assertEqual((self.root / "VERSION").read_text(), "V1.0.1")
        self.assertEqual((self.root / "ui_state.json").read_text(), "saved state")
        updates.clean_stage(self.root, stage.name)
        self.assertFalse(stage.exists())

    def test_refuses_wrong_checksum_and_unsafe_archive_entries(self):
        archive = build_zip()
        release = self.release(archive)
        bad = updates.Release(release.tag, release.url, release.size, "0" * 64)
        with self.assertRaisesRegex(updates.UpdateError, "verification"):
            self.prepare(archive, bad)
        for entry in ("Dofus-Tools/../bad.dll", "Dofus-Tools/ui_state.json",
                      "Dofus-Tools/claim_all_zaaps/progress.json"):
            with self.subTest(entry=entry), self.assertRaises(updates.UpdateError):
                self.prepare(build_zip(entry))
        self.assertEqual(list((self.root / updates.STAGING).iterdir()), [])

    def test_install_rolls_back_if_executable_is_locked(self):
        stage = self.prepare(build_zip())
        replace = Path.replace
        def locked(source, target):
            if source == self.root / updates.EXE:
                raise PermissionError("The executable is still open.")
            return replace(source, target)
        with patch.object(Path, "replace", locked):
            with self.assertRaisesRegex(updates.UpdateError, "previous files were restored"):
                updates.install_files(self.root, stage)
        self.assertEqual((self.root / updates.EXE).read_text(), "old executable")
        self.assertEqual((self.root / "runtime.dll").read_text(), "old runtime")
        self.assertEqual((self.root / "VERSION").read_text(), "V1.0.0")
        self.assertFalse((self.root / "assets" / "dofuloy.png").exists())
