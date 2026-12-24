"""Read release metadata for the private Dofus Tools repository."""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

REPOSITORY = "houssamX/dofus"
RELEASES_URL = f"https://github.com/{REPOSITORY}/releases"
BUILD_FILE = Path(__file__).with_name("release-build.txt")
TAG_PATTERN = re.compile(r"build-([1-9][0-9]*)")
ASSET_NAME = "Dofus-Tools.zip"


class UpdateError(RuntimeError):
    pass


def local_build():
    try:
        return int(BUILD_FILE.read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        return 0


def latest_update():
    gh = shutil.which("gh")
    if not gh:
        raise UpdateError("Install GitHub CLI and run gh auth login once.")
    try:
        result = subprocess.run(
            [gh, "release", "view", "--repo", REPOSITORY, "--json", "tagName,assets"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            env={**os.environ, "GH_PROMPT_DISABLED": "1"},
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise UpdateError("GitHub update check could not run. Try again later.") from error
    if result.returncode:
        raise UpdateError("Cannot read the latest release. Check GitHub access and gh auth status.")
    try:
        release = json.loads(result.stdout)
        tag = release["tagName"]
        build = TAG_PATTERN.fullmatch(tag)
        has_zip = any(asset["name"] == ASSET_NAME for asset in release["assets"])
    except (ValueError, KeyError, TypeError) as error:
        raise UpdateError("GitHub returned unexpected release information.") from error
    if build is None or not has_zip:
        raise UpdateError("The latest GitHub release has no Dofus Tools build.")
    if int(build[1]) <= local_build():
        return None
    return tag, f"{RELEASES_URL}/tag/{tag}"
