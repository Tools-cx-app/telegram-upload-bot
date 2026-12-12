# Copyright (C) 2026 meta-magic_mount-rs developers
# SPDX-License-Identifier: GPL-v3

import logging
import os
import shutil
import subprocess
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import requests
from telebot import TeleBot, apihelper

from .config import LOCAL_API_URL, Settings

logger = logging.getLogger(__name__)


def _stop_process(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=20)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def _wait_until_ready(process: subprocess.Popen, client: TeleBot, timeout: int) -> None:
    deadline = time.monotonic() + timeout
    while True:
        if process.poll() is not None:
            raise RuntimeError(f"Local Telegram Bot API exited with code {process.returncode}")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(
                "Local Telegram Bot API did not become ready; check api-id/api-hash, "
                "network access and whether the bot must first log out of the cloud API"
            )
        apihelper.CONNECT_TIMEOUT = min(1, remaining)
        apihelper.READ_TIMEOUT = min(5, remaining)
        try:
            client.get_me()
            return
        except apihelper.ApiTelegramException as exc:
            if exc.error_code in (400, 401, 403, 404, 409):
                raise RuntimeError(
                    f"Local Telegram Bot API rejected getMe ({exc.error_code}): {exc.description}"
                ) from exc
        except (apihelper.ApiException, requests.RequestException):
            pass
        time.sleep(min(0.5, max(0, deadline - time.monotonic())))


def _log_server_failure(log, settings: Settings) -> None:
    log.flush()
    log.seek(0, os.SEEK_END)
    log.seek(max(0, log.tell() - 4096))
    detail = log.read().decode("utf-8", errors="replace").strip()
    if detail:
        logger.error("Local API diagnostics: %s", settings.redact(detail))


@contextmanager
def local_bot(settings: Settings) -> Iterator[TeleBot]:
    """Own the API process and restore pyTelegramBotAPI's process-wide routing."""
    binary = shutil.which("telegram-bot-api")
    if not binary:
        raise RuntimeError("telegram-bot-api is not installed; run this action's Docker image")
    previous = {
        name: getattr(apihelper, name)
        for name in ("API_URL", "CONNECT_TIMEOUT", "READ_TIMEOUT", "RETRY_ON_ERROR", "CUSTOM_REQUEST_SENDER")
    }
    token = settings.bot_token.get_secret_value()
    client = TeleBot(token, parse_mode="HTML", threaded=False)
    # A loopback request must never go through HTTP_PROXY/HTTPS_PROXY. Cloud
    # migration happens before this session is installed, using normal routing.
    session = requests.Session()
    session.trust_env = False
    try:
        apihelper.RETRY_ON_ERROR = False
        if settings.log_out:
            logger.info("Logging the bot out of the cloud API before local migration")
            apihelper.API_URL = None
            apihelper.CONNECT_TIMEOUT = 10
            apihelper.READ_TIMEOUT = 30
            if not client.log_out():
                raise RuntimeError("Cloud Bot API logOut failed")
        apihelper.API_URL = LOCAL_API_URL
        apihelper.CUSTOM_REQUEST_SENDER = session.request
        with tempfile.TemporaryDirectory(prefix="telegram-bot-api-") as directory:
            root = Path(directory)
            data = root / "data"
            data.mkdir()
            temp = root / "temp"
            temp.mkdir()
            env = dict(os.environ)
            env.update(
                TELEGRAM_API_ID=str(settings.telegram_api_id),
                TELEGRAM_API_HASH=settings.telegram_api_hash.get_secret_value(),
            )
            with (root / "server.log").open("w+b") as log:
                process = subprocess.Popen(
                    [
                        binary,
                        "--local",
                        "--http-ip-address=127.0.0.1",
                        "--http-port=8081",
                        f"--dir={data}",
                        f"--temp-dir={temp}",
                        "--verbosity=1",
                    ],
                    env=env,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                )
                ready = False
                try:
                    logger.info("Waiting for the local Telegram Bot API")
                    _wait_until_ready(process, client, settings.api_startup_timeout)
                    ready = True
                    apihelper.CONNECT_TIMEOUT = 10
                    apihelper.READ_TIMEOUT = settings.upload_timeout
                    logger.info("Local Telegram Bot API is ready")
                    yield client
                except BaseException:
                    _log_server_failure(log, settings)
                    raise
                finally:
                    # This container has no persistent Telegram session. Log out
                    # before stopping so a later workflow can use a fresh server.
                    try:
                        if ready and process.poll() is None:
                            apihelper.CONNECT_TIMEOUT = 5
                            apihelper.READ_TIMEOUT = 15
                            try:
                                if not client.log_out():
                                    logger.warning("Local API logOut did not confirm success")
                            except Exception as exc:
                                logger.warning("Local API logOut failed: %s", settings.redact(str(exc)))
                    finally:
                        _stop_process(process)
    finally:
        session.close()
        for name, value in previous.items():
            setattr(apihelper, name, value)
