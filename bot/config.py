# Copyright (C) 2026 meta-magic_mount-rs developers
# SPDX-License-Identifier: GPL-v3

from pathlib import Path

from pydantic import AliasChoices, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PARSING_MAX_LEN = 800
MESSAGE_MAX_LEN = 4096
MAX_UPLOAD_SIZE = 2_000_000_000
LOCAL_API_URL = "http://127.0.0.1:8081/bot{0}/{1}"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore", populate_by_name=True)

    bot_token: SecretStr = SecretStr("")
    chat_id: str = ""
    topic_id: int | None = Field(default=None, gt=0, strict=True)
    telegram_api_id: int = 0
    telegram_api_hash: SecretStr = SecretStr("")
    upload_path: str = ""
    is_release: bool = False
    tags: str = ""
    fold_threshold: int = Field(default=4, ge=0)
    log_out: bool = False
    api_startup_timeout: int = Field(default=120, gt=0)
    upload_timeout: int = Field(default=1800, gt=0)
    run_no: int = Field(default=0, validation_alias=AliasChoices("GITHUB_RUN_NUMBER", "RUN_NO"))
    run_id: int = Field(default=0, validation_alias=AliasChoices("GITHUB_RUN_ID", "RUN_ID"))
    github_repository: str = ""
    github_sha: str = ""
    github_event_path: str = ""
    github_ref_name: str = ""
    github_ref: str = ""
    github_workspace: Path = Field(default_factory=Path.cwd)
    github_server_url: str = "https://github.com"

    @field_validator("topic_id", mode="before")
    @classmethod
    def normalize_topic_id(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        value = value.strip()
        if not value:
            return None
        if not value.isdecimal():
            raise ValueError("topic_id must be a positive integer")
        return int(value)

    def validate_runtime(self) -> None:
        required = {
            "bot-token": self.bot_token.get_secret_value().strip(),
            "chat-id": self.chat_id.strip(),
            "api-id": self.telegram_api_id > 0,
            "api-hash": self.telegram_api_hash.get_secret_value().strip(),
        }
        missing = [name for name, value in required.items() if not value]
        if missing:
            raise ValueError(f"Missing required action inputs: {', '.join(missing)}")

    def redact(self, message: str) -> str:
        for secret in (self.bot_token, self.telegram_api_hash):
            if value := secret.get_secret_value():
                message = message.replace(value, "***")
        return message
