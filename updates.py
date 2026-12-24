"""Download and install a Dofuloy Windows release from GitHub."""

import ctypes
import hashlib
import ntpath
import os
import re
import shutil
import stat
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from zipfile import BadZipFile, ZipFile

import requests

REPOSITORY = "houssamX/dofus"
GITHUB_API = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
EXE = "Dofus-Tools.exe"
BUNDLE = "Dofus-Tools"
STAGING = ".dofuloy-updates"
MAX_DOWNLOAD = 300 * 1024**2
MAX_EXPANDED = 1500 * 1024**2
VERSION_PATTERN = re.compile(r"V([0-9]+)\.([0-9]+)\.([0-9]+)")
STAGE_PATTERN = re.compile(r"update-[a-z0-9_]+")
SAFE_PART = re.compile(r"[A-Za-z0-9_+ .-]+")
USER_FILES = {
    "ui_state.json", "chasse/calibration.json", "claim_all_zaaps/chat_calibration.json",
    "claim_all_zaaps/progress.json",
}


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
        name = f"Dofuloy-{tag}.zip"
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


def _reserved_windows_name(part):
    if hasattr(ntpath, "isreserved"):
        return ntpath.isreserved(part)
    return PureWindowsPath(part).is_reserved()


def _payload_path(parts):
    if not parts or any(not SAFE_PART.fullmatch(part) or part.endswith((".", " "))
                        or _reserved_windows_name(part) for part in parts):
        raise UpdateError("Invalid path in the update package.")
    path = Path(*parts)
    if path.as_posix().lower() in USER_FILES or any(
        part.lower() in {STAGING, "logs", ".venv", ".git"} for part in parts
    ):
        raise UpdateError("The update package contains local app data.")
    return path


def _unpack(archive, destination):
    seen = set()
    total = 0
    with ZipFile(archive) as zip_file:
        for item in zip_file.infolist():
            root, *parts = item.filename.rstrip("/").split("/")
            if root != BUNDLE or stat.S_ISLNK(item.external_attr >> 16):
                raise UpdateError("Unexpected entry in the update package.")
            if not parts and item.is_dir():
                continue
            relative = _payload_path(parts)
            key = relative.as_posix().lower()
            if key in seen:
                raise UpdateError("The update contains duplicate paths.")
            seen.add(key)
            total += item.file_size
            if total > MAX_EXPANDED or len(seen) > 12000:
                raise UpdateError("The extracted update exceeds the size limit.")
            target = destination / relative
            if item.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with zip_file.open(item) as source, target.open("xb") as output:
                    shutil.copyfileobj(source, output)


def _safe_stage(root, name):
    if not STAGE_PATTERN.fullmatch(name):
        raise UpdateError("Invalid update directory.")
    base = root / STAGING
    stage = base / name
    if stage.resolve() != stage or base.resolve() != base:
        raise UpdateError("Unsafe update directory.")
    return stage


def clean_stage(root, name):
    stage = _safe_stage(root, name)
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
        archive = stage / "package.zip"
        digest = hashlib.sha256()
        size = 0
        with requests.get(release.url, stream=True, timeout=(5, 30)) as response:
            response.raise_for_status()
            with archive.open("xb") as output:
                for chunk in response.iter_content(chunk_size=256 * 1024):
                    size += len(chunk)
                    if size > release.size:
                        raise UpdateError("The update download is larger than expected.")
                    output.write(chunk)
                    digest.update(chunk)
        if size != release.size or digest.hexdigest() != release.sha256:
            raise UpdateError("The update download failed verification.")
        bundle = stage / BUNDLE
        _unpack(archive, bundle)
        if not (bundle / EXE).is_file() or not (bundle / "assets" / "dofuloy.png").is_file():
            raise UpdateError("The update is missing required application files.")
        if (bundle / "VERSION").read_text(encoding="ascii").strip() != release.tag:
            raise UpdateError("The update version does not match its GitHub release.")
        archive.unlink()
        return stage
    except (UpdateError, OSError, ValueError, BadZipFile, requests.RequestException) as error:
        if stage is not None:
            shutil.rmtree(stage, ignore_errors=True)
        if isinstance(error, UpdateError):
            raise
        raise UpdateError("Could not download or extract the update. Try again later.") from error


def start_installer(stage):
    exe = stage / BUNDLE / EXE
    try:
        subprocess.Popen([str(exe), "--apply-update", str(os.getpid())], cwd=exe.parent)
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
        if ctypes.get_last_error() == 87:  # The app has already exited.
            return
        raise UpdateError("Could not wait for Dofuloy to close.")
    try:
        if kernel.WaitForSingleObject(handle, 60000) != 0:
            raise UpdateError("Dofuloy did not close. Close it and try again.")
    finally:
        kernel.CloseHandle(handle)


def install_files(root, stage):
    bundle = stage / BUNDLE
    work = stage / "install"
    backup = stage / "backup"
    work.mkdir()
    backup.mkdir()
    installed = []
    try:
        files = sorted((path for path in bundle.rglob("*") if path.is_file()),
                       key=lambda path: path.name in {EXE, "VERSION"})
        for source in files:
            relative = _payload_path(source.relative_to(bundle).parts)
            target = root / relative
            if target.resolve() != target or (target.exists() and not target.is_file()):
                raise UpdateError("An update file conflicts with a local path.")
            target.parent.mkdir(parents=True, exist_ok=True)
            incoming = work / relative
            incoming.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, incoming)
            previous = backup / relative if target.exists() else None
            if previous:
                previous.parent.mkdir(parents=True, exist_ok=True)
                target.replace(previous)
            installed.append((target, previous))
            incoming.replace(target)
    except (OSError, UpdateError) as error:
        for target, previous in reversed(installed):
            try:
                if previous:
                    previous.replace(target)
                else:
                    target.unlink(missing_ok=True)
            except OSError:
                raise UpdateError(f"Restore failed. Backups are in {backup}.") from error
        raise UpdateError("The update could not be installed. The previous files were restored.") from error


def run_installer(bundle, pid):
    stage = bundle.parent
    root = stage.parent.parent
    if bundle.name != BUNDLE or _safe_stage(root, stage.name) != stage:
        raise UpdateError("Invalid update staging path.")
    if not (root / EXE).is_file():
        raise UpdateError("The installed Dofuloy executable was not found.")
    _wait_for_exit(pid)
    next_version = (bundle / "VERSION").read_text(encoding="ascii").strip()
    installed_version = (root / "VERSION").read_text(encoding="ascii").strip()
    if version_key(next_version) <= version_key(installed_version):
        raise UpdateError("This update is no longer newer than the installed version.")
    install_files(root, stage)
    try:
        subprocess.Popen([str(root / EXE), "--clean-update", stage.name], cwd=root)
    except OSError as error:
        raise UpdateError("Update installed. Open Dofus-Tools.exe to restart the app.") from error
