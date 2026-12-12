# Copyright (C) 2026 meta-magic_mount-rs developers
# SPDX-License-Identifier: GPL-v3

import json
import logging
import subprocess
from pathlib import Path
from urllib.parse import quote

from .config import Settings

logger = logging.getLogger(__name__)


def run_git(settings: Settings, *args: str) -> str:
    """Read the caller's checkout, even when the package lives in /app."""
    workspace = settings.github_workspace
    if not workspace.is_dir():
        return ""
    try:
        result = subprocess.run(
            ["git", "-c", f"safe.directory={workspace.resolve().as_posix()}", *args],
            cwd=workspace,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        logger.warning("Git history is unavailable; using event metadata")
        return ""
    if result.returncode != 0:
        return ""
    return result.stdout


def load_event_payload(settings: Settings) -> dict:
    if not settings.github_event_path:
        return {}
    try:
        payload = json.loads(Path(settings.github_event_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        logger.warning("Could not read the GitHub event payload; using checkout metadata")
        return {}
    return payload if isinstance(payload, dict) else {}


def get_commits_from_event(payload: dict) -> list[str]:
    commits = payload.get("commits") or []
    if not commits and payload.get("head_commit"):
        commits = [payload["head_commit"]]
    records = []
    for commit in commits:
        sha = commit.get("id", "")
        message = commit.get("message", "")
        if sha and message:
            records.append(f"{sha[:7]} {message.splitlines()[0]}")
    return list(reversed(records))


def repository_url(settings: Settings, payload: dict | None = None) -> str:
    repository = (payload or {}).get("repository", {}).get("full_name")
    repository = repository or settings.github_repository
    return f"{settings.github_server_url.rstrip('/')}/{repository}"


def get_url_from_event(payload: dict, settings: Settings) -> str:
    before = payload.get("before")
    if payload.get("compare") and before and set(before) != {"0"}:
        return payload["compare"]
    if url := (payload.get("head_commit") or {}).get("url"):
        return url
    sha = payload.get("after") or settings.github_sha
    return f"{repository_url(settings, payload)}/commit/{quote(sha, safe='')}"


def get_git_log(settings: Settings, base: str, head: str) -> str:
    if not base or base == head:
        return ""
    # Newest first, matching the event records and parse_git_log convention.
    return run_git(settings, "log", "--format=%h %s", f"{base}..{head}")


def get_release_tag(settings: Settings, payload: dict) -> str:
    if tag := payload.get("release", {}).get("tag_name"):
        return tag.strip()
    for ref in (settings.github_ref, payload.get("ref", "")):
        if ref.startswith("refs/tags/"):
            return ref.removeprefix("refs/tags/").strip()
    tag = run_git(settings, "describe", "--tags", "--exact-match", "HEAD").strip()
    if not tag:
        tag = run_git(settings, "describe", "--tags", "--abbrev=0").strip()
    if not tag and not settings.github_ref and not payload.get("ref"):
        tag = settings.github_ref_name.strip()
    return tag
