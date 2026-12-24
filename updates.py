"""Fetch and replace the portable Dofuloy executable using GitHub Releases."""

import ctypes
import hashlib
import os
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

import requests

REPOSITORY = "houssamX/Dofuloy"
GITHUB_API = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
EXE = "Dofuloy.exe"
STAGING = ".dofuloy-updates"
MAX_DOWNLOAD = 300 * 1024**2
VERSION_PATTERN = re.compile(r"V([0-9]+)\.([0-9]+)\.([0-9]+)")
STAGE_PATTERN = re.compile(r"update-[a-z0-9_]+")


class UpdateError(RuntimeError):
    pass


@dataclass(frozen=True)
class Release:
    tag: str
    url: str
    size: int
    sha256: str


def version_key(tag):
    match = VERSION_PATTERN.fullmatch(tag)
    if not match:
        raise UpdateError("Invalid release version.")
    return tuple(int(part) for part in match.groups())


def latest_update(current_version):
    try:
        response = requests.get(GITHUB_API, headers={"Accept": "application/vnd.github+json"},
                                timeout=(5, 12))
        if response.status_code == 404:
            return None
        response.raise_for_status()
        release = response.json()
        tag = release["tag_name"]
        if version_key(tag) <= version_key(current_version):
            return None
        name = f"Dofuloy-{tag}.exe"
        expected = f"https://github.com/{REPOSITORY}/releases/download/{tag}/{name}"
        for asset in release["assets"]:
            if asset.get("name") != name or asset.get("browser_download_url") != expected:
                continue
            digest = re.fullmatch(r"sha256:([a-f0-9]{64})", asset.get("digest") or "")
            size = asset.get("size")
            if digest and type(size) is int and 0 < size <= MAX_DOWNLOAD:
                return Release(tag, expected, size, digest[1])
    except (requests.RequestException, KeyError, TypeError, ValueError) as error:
        raise UpdateError("Could not check GitHub for updates. Try again later.") from error
    raise UpdateError(f"{tag} has no verified Windows download.")


def _safe_stage(root, name):
    if not STAGE_PATTERN.fullmatch(name):
        raise UpdateError("Invalid update directory.")
    base = root / STAGING
    stage = base / name
    if stage.resolve() != stage or base.resolve() != base:
        raise UpdateError("Unsafe update directory.")
    return stage


def clean_stage(root, name):
    stage = _safe_stage(root.resolve(), name)
    if stage.is_dir():
        shutil.rmtree(stage)


def prepare_update(root, release):
    root = root.resolve()
    base = root / STAGING
    stage = None
    try:
        if base.resolve() != base:
            raise UpdateError("Unsafe update directory.")
        base.mkdir(exist_ok=True)
        stage = Path(tempfile.mkdtemp(prefix="update-", dir=base))
        candidate = stage / EXE
        digest = hashlib.sha256()
        size = 0
        with requests.get(release.url, stream=True, timeout=(5, 30)) as response:
            response.raise_for_status()
            with candidate.open("xb") as output:
                for chunk in response.iter_content(chunk_size=256 * 1024):
                    size += len(chunk)
                    if size > release.size:
                        raise UpdateError("The update is larger than expected.")
                    output.write(chunk)
                    digest.update(chunk)
        if size != release.size or digest.hexdigest() != release.sha256:
            raise UpdateError("The update download failed verification.")
        with candidate.open("rb") as executable:
            if executable.read(2) != b"MZ":
                raise UpdateError("The download is not a Windows executable.")
        return stage
    except (UpdateError, OSError, ValueError, requests.RequestException) as error:
        if stage is not None:
            shutil.rmtree(stage, ignore_errors=True)
        if isinstance(error, UpdateError):
            raise
        raise UpdateError("Could not download the update. Try again later.") from error


def start_installer(stage, installed_exe, release, current_version):
    candidate = stage / EXE
    try:
        stamp = installed_exe.stat().st_mtime_ns
        subprocess.Popen(
            [str(candidate), "--apply-update", str(os.getpid()), installed_exe.name,
             str(stamp), release.tag, current_version],
            cwd=stage,
        )
    except OSError as error:
        raise UpdateError("Could not launch the update installer.") from error


def _wait_for_exit(pid):
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenProcess(0x00100000, False, pid)
    if not handle:
        if ctypes.get_last_error() == 87:
            return
        raise UpdateError("Could not wait for Dofuloy to close.")
    try:
        if kernel.WaitForSingleObject(handle, 60000) != 0:
            raise UpdateError("Dofuloy did not close. Close it and try again.")
    finally:
        kernel.CloseHandle(handle)


def install_executable(candidate, target, stamp, launch):
    """Use an atomic swap, with a backup in case the new executable cannot start."""
    backup = candidate.with_name("previous.exe")
    incoming = candidate.with_name("incoming.exe")
    try:
        shutil.copy2(target, backup)
        shutil.copy2(candidate, incoming)
        for attempt in range(30):
            if target.stat().st_mtime_ns != stamp:
                raise UpdateError("The installed file changed. Check for updates again.")
            try:
                incoming.replace(target)
                break
            except PermissionError:
                if attempt == 29:
                    raise
                # The old onefile bootstrap may briefly outlive its child process.
                time.sleep(0.2)
    except OSError as error:
        raise UpdateError("Could not replace Dofuloy. The previous version is still installed.") from error
    try:
        launch()
    except OSError as error:
        try:
            backup.replace(target)
        except OSError:
            raise UpdateError(f"Restart failed. The previous executable is at {backup}.") from error
        raise UpdateError("Restart failed. The previous executable was restored.") from error


def run_installer(candidate, pid, target_name, stamp, expected_version, installed_version, app_version):
    stage = candidate.parent
    root = stage.parent.parent
    if candidate != _safe_stage(root, stage.name) / EXE:
        raise UpdateError("Invalid update staging path.")
    if Path(target_name).name != target_name or not target_name.lower().endswith(".exe"):
        raise UpdateError("Invalid installed executable name.")
    target = root / target_name
    if target.resolve() != target or not target.is_file():
        raise UpdateError("The installed Dofuloy executable was not found.")
    if app_version != expected_version or version_key(app_version) <= version_key(installed_version):
        raise UpdateError("The downloaded executable does not match the requested update.")

    _wait_for_exit(pid)
    install_executable(candidate, target, stamp, lambda: subprocess.Popen(
        [str(target), "--clean-update", stage.name], cwd=root,
    ))
