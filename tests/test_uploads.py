import io
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import MagicMock, patch

from rich.console import Console
from telebot import TeleBot, apihelper, types

from bot import main
from bot.config import LOCAL_API_URL, MAX_UPLOAD_SIZE, Settings
from bot.files import UploadFile, resolve_files
from bot.telegram import post


def configured(**overrides):
    values = dict(bot_token="123456:test-token", chat_id="-1001234567890",
                  telegram_api_id=123, telegram_api_hash="test-hash")
    values.update(overrides)
    return Settings(**values)


def summary(files=()):
    return types.InputRichMessage(blocks=[
        types.InputRichBlockParagraph(types.RichTextBold("build & test")),
        *[types.InputRichBlockDocument(types.InputMediaDocument(media=f.path.as_uri())) for f in files],
    ])


class TestPathResolution(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "dist" / "nested").mkdir(parents=True)
        (self.root / "dist" / "app.zip").write_bytes(b"zip-data")
        (self.root / "dist" / "nested" / "build.exe").write_bytes(b"exe-data")
        (self.root / "other.zip").write_bytes(b"other-data")

    def test_directories_recursive_globs_order_and_deduplication(self):
        files = resolve_files("other.zip\ndist, dist/**/*.zip", self.root)
        self.assertEqual([file.path.name for file in files], ["other.zip", "app.zip", "build.exe"])
        self.assertTrue(all(file.path.is_absolute() for file in files))
        self.assertEqual(files[1].size, 8)

    def test_absolute_path_and_literal_brackets(self):
        path = self.root / "app [stable].zip"
        path.write_bytes(b"data")
        self.assertEqual(resolve_files(str(path), self.root)[0].path, path.resolve())

    def test_empty_input_allows_text_only_notification(self):
        self.assertEqual(resolve_files(" \n, ", self.root), [])

    def test_each_pattern_must_match_files(self):
        (self.root / "empty-dir").mkdir()
        for value in ("dist/*.zip, missing-*", "empty-dir"):
            with self.subTest(value=value), self.assertRaisesRegex(FileNotFoundError, "matched no files"):
                resolve_files(value, self.root)

    def test_empty_and_oversized_files_fail_preflight(self):
        empty = self.root / "empty.zip"
        empty.touch()
        with self.assertRaisesRegex(ValueError, "empty file"):
            resolve_files("empty.zip", self.root)
        with patch("bot.files.MAX_UPLOAD_SIZE", 4):
            with self.assertRaisesRegex(ValueError, "limit"):
                resolve_files("dist/*.zip", self.root)

    def test_limit_accepts_two_billion_bytes_but_rejects_larger(self):
        path = self.root / "dist" / "app.zip"
        # Patch only the metadata, without allocating a 2 GB fixture.
        from types import SimpleNamespace
        with patch.object(Path, "is_file", return_value=True), patch.object(
            Path, "resolve", return_value=path
        ), patch.object(Path, "stat", return_value=SimpleNamespace(st_size=MAX_UPLOAD_SIZE)):
            self.assertEqual(UploadFile.from_path(path).size, MAX_UPLOAD_SIZE)
        with patch.object(Path, "is_file", return_value=True), patch.object(
            Path, "resolve", return_value=path
        ), patch.object(Path, "stat", return_value=SimpleNamespace(st_size=MAX_UPLOAD_SIZE + 1)):
            with self.assertRaisesRegex(ValueError, "limit"):
                UploadFile.from_path(path)


class TestUploads(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "app [test] 中文 & data.zip"
        self.path.write_bytes(b"build-data")
        self.files = [UploadFile.from_path(self.path)]
        self.settings = configured(topic_id=None)
        self.client = MagicMock()
        self.console = Console(file=io.StringIO())

    def test_summary_and_documents_are_sent_as_one_rich_message(self):
        post(self.client, self.settings, summary(self.files * 11), self.files * 11, self.console)
        self.assertEqual([call[0] for call in self.client.method_calls], ["send_rich_message"])
        call = self.client.send_rich_message.call_args.kwargs
        self.assertEqual(call["chat_id"], self.settings.chat_id)
        blocks = call["rich_message"].to_dict()["blocks"]
        self.assertEqual([b["type"] for b in blocks], ["paragraph"] + ["document"] * 11)
        self.assertEqual(blocks[0]["text"], {"type": "bold", "text": "build & test"})
        documents = [b for b in blocks if b["type"] == "document"]
        self.assertEqual(len(documents), 11)
        self.assertEqual(documents[0]["document"]["media"], self.path.resolve().as_uri())

    def test_real_sdk_passes_file_uri_without_multipart_upload(self):
        import json
        response = MagicMock()
        response.status_code = 200
        response.json.return_value = {
            "ok": True,
            "result": {"message_id": 1, "date": 0, "chat": {"id": 123, "type": "private"}},
        }
        response.text = json.dumps(response.json.return_value)
        transport = MagicMock(return_value=response)
        with patch.object(apihelper, "API_URL", LOCAL_API_URL), patch.object(
            apihelper, "CUSTOM_REQUEST_SENDER", transport
        ):
            client = TeleBot(self.settings.bot_token.get_secret_value(), threaded=False)
            post(client, self.settings, summary(self.files), self.files, self.console)
        call = transport.call_args
        self.assertEqual(call.args[1], "http://127.0.0.1:8081/bot123456:test-token/sendRichMessage")
        self.assertNotIn("message_thread_id", call.kwargs["params"])
        payload = json.loads(call.kwargs["params"]["rich_message"])
        self.assertEqual(payload["blocks"][-1]["document"]["media"], self.path.resolve().as_uri())
        self.assertFalse(call.kwargs["files"])
        self.assertEqual(call.kwargs["timeout"][1], 1800)

    def test_topic_id_routes_both_summary_and_attachments(self):
        settings = configured(topic_id=42)
        for files in ([], self.files):
            with self.subTest(attachments=len(files)):
                message = summary(files)
                post(self.client, settings, message, files)
                self.client.send_rich_message.assert_called_with(
                    chat_id=settings.chat_id, message_thread_id=42, rich_message=message,
                )

    def test_generated_ci_and_release_blocks_preserve_content(self):
        from bot.msg_gen import generate_msg_ci, generate_msg_release

        settings = configured(github_repository="owner/repo", github_sha="abcdef1")
        payload = {"commits": [{"id": "abcdef1", "message": "Fix <build> & test"}],
                   "release": {"name": "App & tools", "tag_name": "v1"}}
        with patch("bot.msg_gen.load_event_payload", return_value=payload):
            for generate in (generate_msg_ci, generate_msg_release):
                rich = generate(settings, self.files)
                serialized, uploads = rich.convert_input_rich_message()
                self.assertIn("document", serialized)
                self.assertFalse(uploads)
                blocks = rich.to_dict()["blocks"]
                self.assertEqual(blocks[0]["type"], "paragraph")
                index = 2 if generate is generate_msg_ci else 1
                self.assertEqual(blocks[index]["document"]["media"], self.path.resolve().as_uri())
                if generate is generate_msg_release:
                    self.assertIn("App & tools", str(blocks[0]))
                if generate is generate_msg_ci:
                    self.assertIn("owner/repo", str(blocks[1]))
                    self.assertEqual(blocks[3]["type"], "pre")
                    code = next(b for b in blocks if b["type"] == "pre")
                    self.assertIn("Fix <build> & test", code["text"])

    def test_read_timeout_restored_after_failure(self):
        previous = apihelper.READ_TIMEOUT
        self.client.send_rich_message.side_effect = TimeoutError("timeout")
        with self.assertRaises(TimeoutError):
            post(self.client, self.settings, summary(self.files), self.files)
        self.assertEqual(apihelper.READ_TIMEOUT, previous)

    def test_empty_path_sends_only_message(self):
        post(self.client, self.settings, summary(), console=self.console)
        self.client.send_rich_message.assert_called_once()
        self.client.send_document.assert_not_called()
        self.client.send_message.assert_not_called()

    def test_changed_file_fails_before_document_send(self):
        self.path.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "changed since validation"):
            post(self.client, self.settings, summary(self.files), self.files, self.console)
        self.client.send_document.assert_not_called()
        self.client.send_message.assert_not_called()

    def test_explicit_rate_limit_retry(self):
        error = apihelper.ApiTelegramException("sendDocument", None, {
            "error_code": 429, "description": "Too Many Requests", "parameters": {"retry_after": 2}
        })
        self.client.send_rich_message.side_effect = [error, MagicMock()]
        with patch("bot.telegram.time.sleep") as sleep:
            post(self.client, self.settings, summary(self.files), self.files, self.console)
        self.assertEqual(self.client.send_rich_message.call_count, 2)
        sleep.assert_called_once_with(2)

    def test_network_failure_is_not_retried(self):
        self.client.send_rich_message.side_effect = TimeoutError("upload timed out")
        with self.assertRaises(TimeoutError):
            post(self.client, self.settings, summary(self.files), self.files, self.console)
        self.assertEqual(self.client.send_rich_message.call_count, 1)

    def test_main_validates_paths_before_starting_server_or_sending(self):
        settings = configured(upload_path="missing-*.zip", github_workspace=Path(self.temp.name))
        with patch("bot.local_api.local_bot") as local, patch("bot.telegram.post") as send:
            with self.assertRaises(FileNotFoundError):
                main(settings)
        local.assert_not_called()
        send.assert_not_called()

    def test_main_cleans_up_server_when_sending_fails(self):
        state = []
        @contextmanager
        def server(settings):
            state.append("started")
            try:
                yield self.client
            finally:
                state.append("stopped")
        settings = configured(upload_path=str(self.path))
        with patch("bot.local_api.local_bot", server), patch(
            "bot.msg_gen.generate_msg_ci", return_value=summary(self.files)
        ), patch("bot.telegram.post", side_effect=RuntimeError("send failed")):
            with self.assertRaisesRegex(RuntimeError, "send failed"):
                main(settings)
        self.assertEqual(state, ["started", "stopped"])


if __name__ == "__main__":
    unittest.main()
