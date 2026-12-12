# Copyright (C) 2026 meta-magic_mount-rs developers
# SPDX-License-Identifier: GPL-v3

import logging
import time
from typing import Callable, Sequence, TypeVar

from rich.console import Console
from telebot import TeleBot, apihelper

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
    from .rich_message import build_rich_message

    for file in files:
        current = UploadFile.from_path(file.path)
        if current.size != file.size:
            raise ValueError(f"Upload file changed since validation: {file.path.name}")
    message = build_rich_message(messages, files)
    # send_rich_message does not expose a per-call timeout in the SDK.
    previous = apihelper.READ_TIMEOUT
    apihelper.READ_TIMEOUT = settings.upload_timeout
    try:
        _send_with_retry(lambda: client.send_rich_message(
            chat_id=settings.chat_id, rich_message=message,
        ))
    finally:
        apihelper.READ_TIMEOUT = previous
    logger.info("Sent rich message with %s file(s)", len(files))
