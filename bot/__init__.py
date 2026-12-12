# Copyright (C) 2026 meta-magic_mount-rs developers
# SPDX-License-Identifier: GPL-v3

import logging

from rich.console import Console

from .config import Settings

logger = logging.getLogger(__name__)


def main(settings: Settings | None = None) -> None:
    from .files import resolve_files
    from .local_api import local_bot
    from .msg_gen import generate_msg_ci, generate_msg_release
    from .telegram import post

    settings = settings or Settings()  # type: ignore[call-arg]
    settings.validate_runtime()
    files = resolve_files(settings.upload_path, settings.github_workspace)
    generate = generate_msg_release if settings.is_release else generate_msg_ci
    message = generate(settings, files)
    logger.info("Prepared %s file(s) and %s rich message block(s)", len(files), len(message.blocks or []))
    with local_bot(settings) as client:
        post(client, settings, message, files, console=Console(stderr=True))
    logger.info("Telegram notification and uploads completed")
