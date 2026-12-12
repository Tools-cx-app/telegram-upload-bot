# Copyright (C) 2026 meta-magic_mount-rs developers
# SPDX-License-Identifier: GPL-v3

from typing import Sequence
from urllib.parse import quote

from telebot import types

from .config import Settings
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


def _link(label: str, url: str) -> types.InputRichBlockParagraph:
    return types.InputRichBlockParagraph(types.RichTextUrl(label, url))


def _tag_blocks(value: str) -> list[types.InputRichBlock]:
    tags = dict.fromkeys(tag.removeprefix("#").strip() for tag in split_values(value))
    return [types.InputRichBlockParagraph(f"#{_truncate(tag, 80)}") for tag in tags if tag]


def _file_blocks(files: Sequence[UploadFile], threshold: int) -> list[types.InputRichBlock]:
    documents = [types.InputRichBlockDocument(types.InputMediaDocument(
        media=file.path.as_uri(), disable_content_type_detection=True,
    )) for file in files]
    if len(files) > threshold:
        return [types.InputRichBlockDetails(
            summary=f"Files ({len(files)})", blocks=documents, is_open=False,
        )]
    return documents


def generate_msg_ci(settings: Settings, files: Sequence[UploadFile] = ()) -> types.InputRichMessage:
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
        types.InputRichBlockParagraph(types.RichTextBold("New push to GitHub")),
        _link(_truncate(settings.github_repository or "Repository"), repo_url),
        *_file_blocks(files, settings.fold_threshold),
        types.InputRichBlockPreformatted(parse_git_log(history, escape_html=False), language="git"),
        _link("See commit detail", commit_url),
    ]
    blocks.extend(_tag_blocks(settings.tags))
    if settings.run_id:
        blocks.append(_link(f"#ci_{settings.run_no}", f"{repo_url}/actions/runs/{settings.run_id}"))
    return types.InputRichMessage(blocks=blocks)


def generate_msg_release(settings: Settings, files: Sequence[UploadFile] = ()) -> types.InputRichMessage:
    payload = load_event_payload(settings)
    tag = get_release_tag(settings, payload)
    name = payload.get("release", {}).get("name") or tag or "release"
    url = f"{repository_url(settings, payload)}/releases"
    if tag:
        url += f"/tag/{quote(tag, safe='')}"
    blocks = [
        types.InputRichBlockParagraph(["New release available: ", types.RichTextBold(_truncate(name))]),
        *_file_blocks(files, settings.fold_threshold),
    ]
    blocks.extend(_tag_blocks(settings.tags))
    blocks.append(_link("Release detail", url))
    return types.InputRichMessage(blocks=blocks)
