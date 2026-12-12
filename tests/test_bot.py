# Copyright (C) 2026 meta-magic_mount-rs developers
# SPDX-License-Identifier: GPL-v3

import json
import os
import subprocess
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch

from bot.config import MESSAGE_MAX_LEN, PARSING_MAX_LEN, Settings
from bot.files import UploadFile
from bot.gh_helpers import (
    get_commits_from_event,
    get_git_log,
    get_release_tag,
    get_url_from_event,
    load_event_payload,
    run_git,
)
from bot.msg_gen import generate_msg_ci, generate_msg_release
from bot.parsing import parse_git_log


def configured(**overrides):
    values = dict(
        bot_token="123456:test-token", chat_id="@test-channel",
        telegram_api_id=123, telegram_api_hash="test-api-hash",
        github_repository="test/repo", github_sha="abcdef123456",
        github_workspace=Path("nonexistent-workspace"),
        github_ref="refs/heads/main", run_no=42, run_id=999,
    )
    values.update(overrides)
    return Settings(**values)


class TestSettings(unittest.TestCase):
    def test_inputs_from_environment_and_redaction(self):
        with patch.dict(os.environ, {
            "BOT_TOKEN": "123456:secret", "CHAT_ID": "@my_channel",
            "TELEGRAM_API_ID": "42", "TELEGRAM_API_HASH": "private-api-hash",
            "UPLOAD_PATH": "dist/*.zip", "IS_RELEASE": "true", "LOG_OUT": "false",
        }):
            settings = Settings()
        settings.validate_runtime()
        self.assertEqual(settings.chat_id, "@my_channel")
        self.assertEqual(settings.upload_path, "dist/*.zip")
        self.assertTrue(settings.is_release)
        self.assertFalse(settings.log_out)
        self.assertNotIn("private-api-hash", repr(settings))
        self.assertEqual(settings.redact("123456:secret private-api-hash"), "*** ***")

    def test_runner_native_environment_and_ci_link(self):
        with patch.dict(os.environ, {
            "GITHUB_RUN_NUMBER": "73", "GITHUB_RUN_ID": "987654321",
            "GITHUB_SERVER_URL": "https://github.example.com",
            "GITHUB_REPOSITORY": "caller/project", "GITHUB_SHA": "abcdef123456",
            "GITHUB_WORKSPACE": "nonexistent-workspace", "RUN_NO": "1", "RUN_ID": "2",
        }, clear=True):
            settings = Settings()
        self.assertEqual(settings.run_no, 73)
        self.assertEqual(settings.run_id, 987654321)
        self.assertEqual(settings.github_server_url, "https://github.example.com")
        self.assertEqual(settings.github_workspace, Path("nonexistent-workspace"))
        with patch("bot.msg_gen.load_event_payload", return_value={}):
            message = "\n".join(generate_msg_ci(settings))
        self.assertIn("https://github.example.com/caller/project/actions/runs/987654321", message)
        self.assertIn("#ci_73", message)

    def test_legacy_environment_and_explicit_arguments(self):
        with patch.dict(os.environ, {"RUN_NO": "7", "RUN_ID": "42"}, clear=True):
            settings = Settings()
            explicit = Settings(run_no=8, run_id=43)
        self.assertEqual((settings.run_no, settings.run_id), (7, 42))
        self.assertEqual((explicit.run_no, explicit.run_id), (8, 43))
        with patch.dict(os.environ, {"GITHUB_RUN_NUMBER": "9", "GITHUB_RUN_ID": "44"}, clear=True):
            settings = Settings(run_no=10, run_id=45)
        self.assertEqual((settings.run_no, settings.run_id), (10, 45))

    def test_missing_credentials_and_invalid_timeouts(self):
        with self.assertRaisesRegex(ValueError, "api-id"):
            configured(telegram_api_id=0).validate_runtime()
        for key in ("upload_timeout", "api_startup_timeout"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                configured(**{key: 0})


class TestParsing(unittest.TestCase):
    def test_real_newlines_html_and_order(self):
        result = parse_git_log("2222222 second <tag> & value\n1111111 first")
        self.assertEqual(result, "1111111 first\n2222222 second &lt;tag&gt; &amp; value")
        self.assertNotIn("\\n", result)
        self.assertEqual(parse_git_log(" \n\n "), "No commit found")

    def test_truncation_never_splits_html_entities(self):
        result = parse_git_log("\n".join(f"{i:07d} <>&" * 30 for i in range(100)))
        self.assertIn("more commits", result)
        self.assertLessEqual(len(result), PARSING_MAX_LEN)
        self.assertNotIn("<", result)
        long_line = parse_git_log("abc1234 " + "&" * 1000)
        self.assertLessEqual(len(long_line), PARSING_MAX_LEN)
        self.assertTrue(long_line.endswith("…"))


class TestEventAndGit(unittest.TestCase):
    def test_event_file_and_missing_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "event.json"
            path.write_text(json.dumps({"release": {"tag_name": "v1"}}), encoding="utf-8")
            settings = configured(github_event_path=str(path))
            self.assertEqual(load_event_payload(settings)["release"]["tag_name"], "v1")
            path.write_text("not json", encoding="utf-8")
            self.assertEqual(load_event_payload(settings), {})
            path.unlink()
            self.assertEqual(load_event_payload(settings), {})

    def test_commit_event_order_and_initial_push_url(self):
        payload = {
            "commits": [
                {"id": "111111122", "message": "first\nbody"},
                {"id": "222222233", "message": "second"},
            ],
            "before": "0" * 40,
            "compare": "https://github.com/test/repo/compare/zero...head",
            "head_commit": {"id": "222222233", "message": "second", "url": "https://host/commit/head"},
        }
        self.assertEqual(get_commits_from_event(payload), ["2222222 second", "1111111 first"])
        self.assertEqual(get_url_from_event(payload, configured()), "https://host/commit/head")
        self.assertEqual(get_commits_from_event({"head_commit": payload["head_commit"]}), ["2222222 second"])

    def test_git_uses_caller_workspace(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            env = dict(os.environ, GIT_AUTHOR_NAME="Bot", GIT_COMMITTER_NAME="Bot",
                       GIT_AUTHOR_EMAIL="bot@example.com", GIT_COMMITTER_EMAIL="bot@example.com")
            for args in (("init", "--initial-branch=main"),
                         ("commit", "--allow-empty", "-m", "first"),
                         ("commit", "--allow-empty", "-m", "second")):
                subprocess.run(["git", "-c", "commit.gpgsign=false", *args],
                               cwd=repo, env=env, check=True, capture_output=True)
            settings = configured(github_workspace=repo)
            head = run_git(settings, "rev-parse", "HEAD").strip()
            base = run_git(settings, "rev-parse", "HEAD^").strip()
            self.assertTrue(run_git(settings, "show", "-s", "--format=%s", "HEAD").startswith("second"))
            self.assertIn("second", get_git_log(settings, base, head))
            self.assertEqual(get_git_log(settings, head, head), "")
            self.assertEqual(get_git_log(settings, "missing-base", head), "")


class BalancedHTML(HTMLParser):
    def __init__(self):
        super().__init__()
        self.stack = []

    def handle_starttag(self, tag, attrs):
        self.stack.append(tag)

    def handle_endtag(self, tag):
        if not self.stack or self.stack.pop() != tag:
            raise AssertionError(f"Unbalanced HTML tag: {tag}")


class TestMessages(unittest.TestCase):
    def test_ci_html_escaping_files_tags_and_event_fallback(self):
        settings = configured(tags="preview, stable\npreview")
        payload = {"commits": [{"id": "abcdef123", "message": "Fix <build> & test"}]}
        files = [UploadFile(Path('app <x> & "tools".zip'), 1200)]
        with patch("bot.msg_gen.load_event_payload", return_value=payload):
            result = "\n".join(generate_msg_ci(settings, files))
        self.assertIn("Fix &lt;build&gt; &amp; test", result)
        self.assertNotIn("app &lt;x&gt;", result)
        self.assertNotIn("Files (", result)
        self.assertLess(result.index("#stable"), result.index("#ci_42"))
        self.assertEqual(result.count("#preview"), 1)
        self.assertNotIn("\\n", result)

    def test_link_query_parameters_are_escaped_once(self):
        payload = {
            "commits": [{"id": "abcdef123", "message": "Build"}],
            "head_commit": {"url": 'https://host/commit/test?a=1&b="two"'},
        }
        with patch("bot.msg_gen.load_event_payload", return_value=payload):
            result = "\n".join(generate_msg_ci(configured()))
        self.assertIn('href="https://host/commit/test?a=1&amp;b=&quot;two&quot;"', result)
        self.assertNotIn("&amp;amp;", result)

    def test_compare_and_git_fallbacks(self):
        settings = configured()
        payload = {"before": "base", "compare": "https://host/compare/base...head"}
        with patch("bot.msg_gen.load_event_payload", return_value=payload), patch(
            "bot.msg_gen.get_git_log", return_value="abcdef1 compared commit"
        ):
            result = "\n".join(generate_msg_ci(settings))
        self.assertIn("compared commit", result)
        self.assertIn("https://host/compare/base...head", result)
        with patch("bot.msg_gen.load_event_payload", return_value={}), patch(
            "bot.msg_gen.get_git_log", return_value=""
        ), patch("bot.msg_gen.run_git", return_value="abcdef1 single commit"):
            self.assertIn("single commit", "\n".join(generate_msg_ci(settings)))

    def test_release_tag_url_and_name_are_escaped(self):
        payload = {"release": {"tag_name": "v1/test", "name": "App <release> & stable"}}
        with patch("bot.msg_gen.load_event_payload", return_value=payload):
            result = "\n".join(generate_msg_release(configured(is_release=True)))
        self.assertIn("App &lt;release&gt; &amp; stable", result)
        self.assertIn("/releases/tag/v1%2Ftest", result)
        self.assertNotIn("/actions/runs/", result)

    def test_tag_ref_git_fallback_and_no_tag(self):
        self.assertEqual(get_release_tag(configured(github_ref="refs/tags/v2"), {}), "v2")
        with patch("bot.gh_helpers.run_git", return_value="v3\n"):
            self.assertEqual(get_release_tag(configured(), {}), "v3")
        with patch("bot.msg_gen.load_event_payload", return_value={}), patch(
            "bot.gh_helpers.run_git", return_value=""
        ):
            result = "\n".join(generate_msg_release(configured()))
        self.assertIn('href="https://github.com/test/repo/releases"', result)

    def test_files_do_not_add_a_duplicate_list_to_release_summary(self):
        files = [UploadFile(Path(f'app-{i}-<&😀>.zip'), 1024) for i in range(180)]
        with patch("bot.msg_gen.load_event_payload", return_value={}):
            messages = generate_msg_release(configured(github_ref="refs/tags/v1"), files)
        self.assertEqual(len(messages), 1)
        for message in messages:
            self.assertLessEqual(len(message.encode("utf-16-le")) // 2, MESSAGE_MAX_LEN)
            parser = BalancedHTML()
            parser.feed(message)
            self.assertEqual(parser.stack, [])
        self.assertNotIn("app-", "\n".join(messages))
        self.assertNotIn("Files (", "\n".join(messages))


if __name__ == "__main__":
    unittest.main()
