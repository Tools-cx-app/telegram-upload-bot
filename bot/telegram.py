# Copyright (C) 2026 meta-magic_mount-rs developers
# SPDX-License-Identifier: GPL-v3

import logging
import time
from typing import Callable, Sequence, TypeVar

from rich.console import Console
from rich.progress import BarColumn, Progress, SpinnerColumn, TaskProgressColumn, TextColumn
from telebot import TeleBot, apihelper, formatting, types

from .config import Settings
from .files import UploadFile

logger = logging.getLogger(__name__)
T = TypeVar("T")


def _send_with_retry(operation: Callable[[], T]) -> T:
    """Only retry explicit flood limits; network retries could duplicate uploads."""
    for attempt in range(3):
        try:
            return operation()
        except apihelper.ApiTelegramException as exc:
            retry_after = exc.result_json.get("parameters", {}).get("retry_after")
            if exc.error_code != 429 or retry_after is None or attempt == 2:
                raise
            delay = max(1, int(retry_after))
            if delay > 300:
                raise
            logger.warning("Telegram rate limit; retrying after %s seconds", delay)
            time.sleep(delay)
    raise RuntimeError("Telegram retry limit exceeded")


def post(
    client: TeleBot,
    settings: Settings,
    messages: Sequence[str],
    files: Sequence[UploadFile] = (),
    console: Console | None = None,
) -> None:
    for message in messages:
        _send_with_retry(lambda: client.send_message(
            chat_id=settings.chat_id,
            text=message,
            parse_mode="HTML",
            link_preview_options=types.LinkPreviewOptions(is_disabled=True),
            timeout=settings.upload_timeout,
        ))
    if not files:
        return
    console = console or Console(stderr=True)
    with Progress(
        SpinnerColumn(),
        TextColumn("{task.description}", markup=False),
        BarColumn(),
        TaskProgressColumn(),
        console=console,
        disable=not console.is_terminal,
    ) as progress:
        task = progress.add_task("Uploading files", total=len(files))
        for file in files:
            # Revalidate just before sending in case the build workspace changed.
            current = UploadFile.from_path(file.path)
            if current.size != file.size:
                raise ValueError(f"Upload file changed since validation: {file.path.name}")
            progress.update(task, description=f"Uploading {file.path.name}")
            name = file.path.name
            caption = name if len(name) <= 200 else name[:199] + "…"
            _send_with_retry(lambda: client.send_document(
                chat_id=settings.chat_id,
                document=file.path.as_uri(),
                caption=formatting.hcode(caption),
                parse_mode="HTML",
                disable_content_type_detection=True,
                timeout=settings.upload_timeout,
            ))
            progress.advance(task)
            logger.info("Uploaded %s (%s bytes)", file.path.name, file.size)
