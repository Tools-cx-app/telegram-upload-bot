import subprocess
import unittest
from unittest.mock import MagicMock, patch

import requests
from telebot import apihelper

from bot.config import LOCAL_API_URL, Settings
from bot.local_api import _stop_process, _wait_until_ready, local_bot


def configured():
    return Settings(bot_token="123456:test-token", chat_id="123",
                    telegram_api_id=42, telegram_api_hash="test-api-hash")


class TestLocalAPI(unittest.TestCase):
    def setUp(self):
        self.process = MagicMock()
        self.process.poll.return_value = None
        self.client = MagicMock()

    def test_readiness_retries_connection_until_get_me_succeeds(self):
        self.client.get_me.side_effect = [requests.ConnectionError(), MagicMock()]
        with patch("bot.local_api.time.sleep"), patch.object(apihelper, "CONNECT_TIMEOUT", 10), patch.object(
            apihelper, "READ_TIMEOUT", 30
        ):
            _wait_until_ready(self.process, self.client, 120)
        self.assertEqual(self.client.get_me.call_count, 2)

    def test_early_server_exit_and_timeout_are_fatal(self):
        self.process.poll.return_value = 1
        self.process.returncode = 1
        with self.assertRaisesRegex(RuntimeError, "exited with code 1"):
            _wait_until_ready(self.process, self.client, 120)
        self.process.poll.return_value = None
        with patch("bot.local_api.time.monotonic", side_effect=[0, 121]):
            with self.assertRaises(TimeoutError):
                _wait_until_ready(self.process, self.client, 120)

    def test_bad_token_does_not_wait_full_startup_timeout(self):
        self.client.get_me.side_effect = apihelper.ApiTelegramException("getMe", None, {
            "error_code": 401, "description": "Unauthorized"
        })
        with patch.object(apihelper, "CONNECT_TIMEOUT", 10), patch.object(apihelper, "READ_TIMEOUT", 30):
            with self.assertRaisesRegex(RuntimeError, "401"):
                _wait_until_ready(self.process, self.client, 120)
        self.client.get_me.assert_called_once()

    def test_terminate_then_kill_when_process_does_not_exit(self):
        self.process.wait.side_effect = [subprocess.TimeoutExpired("api", 20), 0]
        _stop_process(self.process)
        self.process.terminate.assert_called_once()
        self.process.kill.assert_called_once()

    def test_supervisor_uses_env_credentials_local_endpoint_and_cleanup(self):
        settings = configured()
        original_url = apihelper.API_URL
        original_sender = apihelper.CUSTOM_REQUEST_SENDER
        with patch("bot.local_api.shutil.which", return_value="/usr/local/bin/telegram-bot-api"), patch(
            "bot.local_api.TeleBot", return_value=self.client
        ), patch("bot.local_api.subprocess.Popen", return_value=self.process) as launch, patch(
            "bot.local_api._wait_until_ready"
        ), patch("bot.local_api.requests.Session") as session:
            with local_bot(settings) as client:
                self.assertIs(client, self.client)
                self.assertEqual(apihelper.API_URL, LOCAL_API_URL)
                self.assertEqual(apihelper.CUSTOM_REQUEST_SENDER, session.return_value.request)
                self.assertFalse(session.return_value.trust_env)
            self.assertEqual(self.client.log_out.call_count, 1)
            command = launch.call_args.args[0]
            self.assertIn("--local", command)
            self.assertIn("--http-ip-address=127.0.0.1", command)
            self.assertNotIn("test-api-hash", " ".join(command))
            self.assertEqual(launch.call_args.kwargs["env"]["TELEGRAM_API_ID"], "42")
            self.assertEqual(launch.call_args.kwargs["env"]["TELEGRAM_API_HASH"], "test-api-hash")
            self.process.terminate.assert_called_once()
            session.return_value.close.assert_called_once()
        self.assertEqual(apihelper.API_URL, original_url)
        self.assertEqual(apihelper.CUSTOM_REQUEST_SENDER, original_sender)

    def test_explicit_cloud_logout_happens_before_local_routing(self):
        settings = configured()
        settings.log_out = True
        endpoints = []
        self.client.log_out.side_effect = lambda: endpoints.append(apihelper.API_URL) or True
        with patch("bot.local_api.shutil.which", return_value="telegram-bot-api"), patch(
            "bot.local_api.TeleBot", return_value=self.client
        ), patch("bot.local_api.subprocess.Popen", return_value=self.process), patch(
            "bot.local_api._wait_until_ready"
        ):
            with local_bot(settings):
                pass
        self.assertEqual(endpoints, [None, LOCAL_API_URL])

    def test_failed_cloud_logout_restores_sdk_state_without_starting_server(self):
        settings = configured()
        settings.log_out = True
        self.client.log_out.side_effect = requests.Timeout("cloud API unreachable")
        original = {name: getattr(apihelper, name) for name in (
            "API_URL", "CONNECT_TIMEOUT", "READ_TIMEOUT", "CUSTOM_REQUEST_SENDER", "RETRY_ON_ERROR"
        )}
        with patch("bot.local_api.shutil.which", return_value="telegram-bot-api"), patch(
            "bot.local_api.TeleBot", return_value=self.client
        ), patch("bot.local_api.subprocess.Popen") as launch, patch(
            "bot.local_api.requests.Session"
        ) as session:
            with self.assertRaises(requests.Timeout):
                with local_bot(settings):
                    self.fail("Cloud logout failure must stop local startup")
            launch.assert_not_called()
            session.return_value.close.assert_called_once()
        for name, value in original.items():
            self.assertEqual(getattr(apihelper, name), value)

    def test_failed_start_stops_process_without_local_logout(self):
        with patch("bot.local_api.shutil.which", return_value="telegram-bot-api"), patch(
            "bot.local_api.TeleBot", return_value=self.client
        ), patch("bot.local_api.subprocess.Popen", return_value=self.process), patch(
            "bot.local_api._wait_until_ready", side_effect=RuntimeError("not ready")
        ):
            with self.assertRaisesRegex(RuntimeError, "not ready"):
                with local_bot(configured()):
                    self.fail("Failed server should not yield a client")
        self.process.terminate.assert_called_once()
        self.client.log_out.assert_not_called()

    def test_upload_failure_still_logs_out_and_stops_process(self):
        with patch("bot.local_api.shutil.which", return_value="telegram-bot-api"), patch(
            "bot.local_api.TeleBot", return_value=self.client
        ), patch("bot.local_api.subprocess.Popen", return_value=self.process), patch(
            "bot.local_api._wait_until_ready"
        ):
            with self.assertRaisesRegex(RuntimeError, "send failed"):
                with local_bot(configured()):
                    raise RuntimeError("send failed")
        self.client.log_out.assert_called_once()
        self.process.terminate.assert_called_once()


if __name__ == "__main__":
    unittest.main()
