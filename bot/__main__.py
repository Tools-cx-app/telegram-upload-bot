# Copyright (C) 2026 meta-magic_mount-rs developers
# SPDX-License-Identifier: GPL-v3

import logging
import signal

from rich.console import Console
from rich.logging import RichHandler

from . import main
from .config import Settings


def _interrupt(signum, frame) -> None:
    raise KeyboardInterrupt


def cli() -> int:
    console = Console(stderr=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(message)s",
        handlers=[RichHandler(console=console, markup=False, show_path=False)],
    )
    # pyTelegramBotAPI has its own handler; errors are rendered once by our CLI.
    logging.getLogger("TeleBot").handlers.clear()
    logging.getLogger("TeleBot").propagate = True
    logging.getLogger("TeleBot").setLevel(logging.CRITICAL)
    settings = None
    try:
        settings = Settings()  # type: ignore[call-arg]
        signal.signal(signal.SIGTERM, _interrupt)
        main(settings)
    except KeyboardInterrupt:
        logging.getLogger(__name__).error("Upload interrupted")
        return 130
    except Exception as exc:
        detail = settings.redact(str(exc)) if settings is not None else "Invalid environment configuration"
        logging.getLogger(__name__).error("Action failed: %s", detail)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(cli())
