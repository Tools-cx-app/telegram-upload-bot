# Copyright (C) 2026 meta-magic_mount-rs developers
# SPDX-License-Identifier: GPL-v3

from html import escape

from .config import PARSING_MAX_LEN


def split_values(value: str) -> list[str]:
    """Preserve input order while accepting newlines and commas."""
    return list(dict.fromkeys(
        item.strip()
        for line in value.splitlines()
        for item in line.split(",")
        if item.strip()
    ))


def parse_git_log(log: str, *, escape_html: bool = True) -> str:
    """Render newest-first records in chronological order, within the text budget."""
    lines = [line for line in log.splitlines() if line.strip()]
    if not lines:
        return "No commit found"
    parsed: list[str] = []
    length = 0
    # Reserve room for the omitted-commits indicator.
    budget = PARSING_MAX_LEN - 80
    for line in lines:
        safe = escape(line, quote=False) if escape_html else line
        if length + len(safe) + 1 > budget:
            if not parsed:
                fragment = ""
                for char in line:
                    escaped = escape(char, quote=False) if escape_html else char
                    if len(fragment) + len(escaped) > budget - 1:
                        break
                    fragment += escaped
                parsed.append(fragment + "…")
            break
        parsed.append(safe)
        length += len(safe) + 1
    rendered = "\n".join(reversed(parsed))
    if omitted := len(lines) - len(parsed):
        rendered = f"…{omitted} more commits…\n{rendered}"
    return rendered
