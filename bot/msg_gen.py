# Copyright (C) 2026 meta-magic_mount-rs developers
# SPDX-License-Identifier: GPL-v3

from html import escape
from typing import Sequence
from urllib.parse import quote

from rich.filesize import decimal
from telebot import formatting

from .config import MESSAGE_MAX_LEN, Settings
from .files import UploadFile
from .gh_helpers import (
    get_commits_from_event,
    get_git_log,
    get_release_tag,
    get_url_from_event,
    load_event_payload,
    repository_url,
    run_git,
)
from .parsing import parse_git_log, split_values


def _truncate(value: str, limit: int = 160) -> str:
    return value if len(value) <= limit else value[:limit - 1] + "…"


def _link(label: str, url: str) -> str:
    return formatting.hlink(label, url)


def _tags_text(value: str) -> str:
    tags = dict.fromkeys(tag.removeprefix("#").strip() for tag in split_values(value))
    return "\n".join(escape(f"#{_truncate(tag, 80)}") for tag in tags if tag)


def _chunks(blocks: Sequence[str]) -> list[str]:
    """Split at complete HTML block boundaries; never cut a tag or entity."""
    messages: list[str] = []
    current = ""
    for block in blocks:
        if not block:
            continue
        if len(block.encode("utf-16-le")) // 2 > MESSAGE_MAX_LEN:
            raise ValueError("A notification section is too long for Telegram")
        candidate = f"{current}\n\n{block}" if current else block
        # The encoded markup is counted too, keeping this conservatively below
        # Telegram's parsed UTF-16 text limit, including emoji and escaped HTML.
        if len(candidate.encode("utf-16-le")) // 2 > MESSAGE_MAX_LEN:
            messages.append(current)
            current = block
        else:
            current = candidate
    if current:
        messages.append(current)
    return messages


def _file_blocks(files: Sequence[UploadFile]) -> list[str]:
    if not files:
        return []
    blocks = [formatting.hbold(f"Files ({len(files)})")]
    for file in files:
        name = formatting.hcode(_truncate(file.path.name, 240))
        blocks.append(f"📎 {name} · {decimal(file.size)}")
    return blocks


def generate_msg_ci(settings: Settings, files: Sequence[UploadFile] = ()) -> list[str]:
    payload = load_event_payload(settings)
    repo_url = repository_url(settings, payload)
    before = payload.get("before", "")
    history = ""
    if before and set(before) != {"0"} and before != settings.github_sha:
        history = get_git_log(settings, before, settings.github_sha)
    if not history:
        history = "\n".join(get_commits_from_event(payload))
    if not history and settings.github_sha:
        history = get_git_log(settings, f"{settings.github_sha}^", settings.github_sha)
    if not history:
        history = run_git(settings, "show", "-s", "--format=%h %s", "HEAD").strip()
    if not history:
        history = f"{settings.github_sha[:7]} (commit details unavailable)".strip()
    commit_url = get_url_from_event(payload, settings)
    if before and set(before) != {"0"} and before != settings.github_sha:
        commit_url = payload.get("compare") or (
            f"{repo_url}/compare/{quote(before, safe='')}...{quote(settings.github_sha, safe='')}"
        )
    blocks = [
        formatting.hbold("New push to GitHub"),
        _link(_truncate(settings.github_repository or "Repository"), repo_url),
        *_file_blocks(files),
        formatting.hpre(parse_git_log(history), escape=False, language="git"),
        _link("See commit detail", commit_url),
    ]
    blocks.extend(_tags_text(settings.tags).splitlines())
    if settings.run_id:
        blocks.append(_link(f"#ci_{settings.run_no}", f"{repo_url}/actions/runs/{settings.run_id}"))
    return _chunks(blocks)


def generate_msg_release(settings: Settings, files: Sequence[UploadFile] = ()) -> list[str]:
    payload = load_event_payload(settings)
    tag = get_release_tag(settings, payload)
    name = payload.get("release", {}).get("name") or tag or "release"
    url = f"{repository_url(settings, payload)}/releases"
    if tag:
        url += f"/tag/{quote(tag, safe='')}"
    blocks = [
        f"New release available: {formatting.hbold(_truncate(name))}",
        *_file_blocks(files),
    ]
    blocks.extend(_tags_text(settings.tags).splitlines())
    blocks.append(_link("Release detail", url))
    return _chunks(blocks)
