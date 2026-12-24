import unittest
from types import SimpleNamespace
from unittest.mock import patch, MagicMock
import httpx

import ai_engine


class FakeAPIError(Exception):
    def __init__(self, message, status):
        super().__init__(message)
        self.code = status
        self.status = str(status)


class TestAIEngineRetry(unittest.TestCase):

    def setUp(self):
        self.response = SimpleNamespace(
            text='{"questions": []}'
        )

    @patch("ai_engine.time.sleep")
    def test_503_then_success(self, mock_sleep):
        fake_client = MagicMock()
        fake_client.models.generate_content.side_effect = [
            FakeAPIError("Server unavailable", 503),
            self.response,
        ]

        with (
            patch.object(ai_engine, "client", fake_client),
            patch.object(ai_engine, "APIError", FakeAPIError),
        ):
            result = ai_engine.ask_ai("test")

        self.assertEqual(result, self.response.text)
        self.assertEqual(
            fake_client.models.generate_content.call_count, 2
        )
        mock_sleep.assert_called_once()

    def test_404_uses_fallback(self):
        fake_client = MagicMock()
        fake_client.models.generate_content.side_effect = [
            FakeAPIError("Model not found", 404),
            self.response,
        ]

        with (
            patch.object(ai_engine, "client", fake_client),
            patch.object(ai_engine, "APIError", FakeAPIError),
        ):
            result = ai_engine.ask_ai("test")

        self.assertEqual(result, self.response.text)
        self.assertEqual(
            fake_client.models.generate_content.call_count, 2
        )

    @patch("ai_engine.time.sleep")
    def test_429_quota_uses_fallback(self, mock_sleep):
        fake_client = MagicMock()
        fake_client.models.generate_content.side_effect = [
            FakeAPIError("RESOURCE_EXHAUSTED: quota exceeded", 429),
            self.response,
        ]

        with (
            patch.object(ai_engine, "client", fake_client),
            patch.object(ai_engine, "APIError", FakeAPIError),
        ):
            result = ai_engine.ask_ai("test")

        self.assertEqual(result, self.response.text)
        self.assertEqual(
            fake_client.models.generate_content.call_count, 2
        )
        mock_sleep.assert_not_called()

    def test_all_models_fail(self):
        fake_client = MagicMock()
        fake_client.models.generate_content.side_effect = [
            FakeAPIError("Model not found", 404)
            for _ in ai_engine.MODEL_FALLBACKS
        ]

        with (
            patch.object(ai_engine, "client", fake_client),
            patch.object(ai_engine, "APIError", FakeAPIError),
        ):
            with self.assertRaises(RuntimeError):
                ai_engine.ask_ai("test")

        self.assertEqual(
            fake_client.models.generate_content.call_count,
            len(ai_engine.MODEL_FALLBACKS),
        )

    @patch("ai_engine.time.sleep")
    def test_504_retries_then_falls_back(self, mock_sleep):
        fake_client = MagicMock()
        fake_client.models.generate_content.side_effect = [
            FakeAPIError("Gateway timeout", 504),
            FakeAPIError("Gateway timeout", 504),
            self.response,
        ]

        with (
            patch.object(ai_engine, "client", fake_client),
            patch.object(ai_engine, "APIError", FakeAPIError),
        ):
            result = ai_engine.ask_ai("test")

        self.assertEqual(result, self.response.text)
        models = [
            call.kwargs["model"]
            for call in fake_client.models.generate_content.call_args_list
        ]
        self.assertEqual(models, [
            ai_engine.MODEL_FALLBACKS[0],
            ai_engine.MODEL_FALLBACKS[0],
            ai_engine.MODEL_FALLBACKS[1],
        ])
        mock_sleep.assert_called_once()

    @patch("ai_engine.time.sleep")
    def test_network_error_retries_then_falls_back(self, mock_sleep):
        fake_client = MagicMock()
        fake_client.models.generate_content.side_effect = [
            httpx.ReadTimeout("read timeout"),
            httpx.ConnectError("connection failed"),
            self.response,
        ]

        with patch.object(ai_engine, "client", fake_client):
            result = ai_engine.ask_ai("test")

        self.assertEqual(result, self.response.text)
        self.assertEqual(
            fake_client.models.generate_content.call_count,
            3,
        )
        mock_sleep.assert_called_once()

    @patch("ai_engine.time.sleep")
    def test_timeout_falls_back_after_two_attempts(self, mock_sleep):
        fake_client = MagicMock()
        fake_client.models.generate_content.side_effect = [
            TimeoutError("request timed out"),
            TimeoutError("request timed out"),
            self.response,
        ]

        with patch.object(ai_engine, "client", fake_client):
            result = ai_engine.ask_ai("test")

        self.assertEqual(result, self.response.text)
        self.assertEqual(
            fake_client.models.generate_content.call_count,
            3,
        )
        mock_sleep.assert_called_once()

    def test_api_status_name_is_normalized(self):
        status_error = SimpleNamespace(
            code=None,
            status="UNAVAILABLE",
        )
        self.assertEqual(
            ai_engine._get_api_status_code(status_error),
            503,
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
