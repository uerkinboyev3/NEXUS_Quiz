import unittest
from types import SimpleNamespace
from unittest.mock import patch

import ai_engine


class FakeAPIError(Exception):
    def __init__(self, code):
        self.code = code
        self.status = {
            400: "INVALID_ARGUMENT",
            404: "NOT_FOUND",
            429: "RESOURCE_EXHAUSTED",
            503: "UNAVAILABLE",
        }.get(code, str(code))

        message = (
            "RESOURCE_EXHAUSTED: quota exceeded"
            if code == 429
            else f"Fake API error: {code}"
        )
        super().__init__(message)


class TestAIFallback(unittest.TestCase):

    def run_with_mock(self, responses):
        with patch.object(ai_engine, "APIError", FakeAPIError):
            with patch.object(
                ai_engine.client.models,
                "generate_content",
                side_effect=responses,
            ) as mocked:
                with patch.object(ai_engine.time, "sleep"):
                    result = ai_engine.ask_ai("Offline test prompt")
        return result, mocked

    def test_429_moves_to_next_model(self):
        result, mocked = self.run_with_mock([
            FakeAPIError(429),
            SimpleNamespace(text='{"result": "success"}'),
        ])

        self.assertIn("success", result)
        self.assertEqual(mocked.call_count, 2)
        self.assertEqual(
            mocked.call_args_list[0].kwargs["model"],
            ai_engine.MODEL_FALLBACKS[0],
        )
        self.assertEqual(
            mocked.call_args_list[1].kwargs["model"],
            ai_engine.MODEL_FALLBACKS[1],
        )

        print("[PASS] 429 -> next model")

    def test_503_retries_same_model(self):
        result, mocked = self.run_with_mock([
            FakeAPIError(503),
            FakeAPIError(503),
            SimpleNamespace(text="success"),
        ])

        self.assertEqual(result, "success")
        self.assertEqual(mocked.call_count, 3)

        models = [
            call.kwargs["model"]
            for call in mocked.call_args_list
        ]

        self.assertEqual(models[0], ai_engine.MODEL_FALLBACKS[0])
        self.assertEqual(models[1], ai_engine.MODEL_FALLBACKS[0])
        self.assertEqual(models[2], ai_engine.MODEL_FALLBACKS[1])

        print("[PASS] 503 -> retry same model, then fallback")

    def test_empty_response_moves_to_next_model(self):
        result, mocked = self.run_with_mock([
            SimpleNamespace(text=""),
            SimpleNamespace(text="valid response"),
        ])

        self.assertEqual(result, "valid response")
        self.assertEqual(mocked.call_count, 2)

        print("[PASS] Empty response -> next model")

    def test_404_moves_to_next_model(self):
        result, mocked = self.run_with_mock([
            FakeAPIError(404),
            SimpleNamespace(text="success"),
        ])

        self.assertEqual(result, "success")
        self.assertEqual(mocked.call_count, 2)

        print("[PASS] 404 -> next model")

    def test_all_models_fail(self):
        with patch.object(ai_engine, "APIError", FakeAPIError):
            with patch.object(
                ai_engine.client.models,
                "generate_content",
                side_effect=[
                    FakeAPIError(429),
                    FakeAPIError(429),
                    FakeAPIError(429),
                    FakeAPIError(429),
                ],
            ) as mocked:
                with self.assertRaises(RuntimeError):
                    ai_engine.ask_ai("Offline test prompt")

        self.assertEqual(
            mocked.call_count,
            len(ai_engine.MODEL_FALLBACKS),
        )

        print("[PASS] All models failed -> controlled RuntimeError")

    def test_non_retryable_error_is_not_retried(self):
        with patch.object(ai_engine, "APIError", FakeAPIError):
            with patch.object(
                ai_engine.client.models,
                "generate_content",
                side_effect=FakeAPIError(400),
            ) as mocked:
                with patch.object(ai_engine.time, "sleep"):
                    with self.assertRaises(FakeAPIError):
                        ai_engine.ask_ai("Offline test prompt")

        self.assertEqual(mocked.call_count, 1)

        print("[PASS] Non-retryable error -> immediate failure")


    def test_empty_questions_payload_falls_back_to_next_model(self):
        empty = SimpleNamespace(text='{"questions": []}')
        valid = SimpleNamespace(text='{"questions": [{"question": "OK"}]}')

        with (
            patch.object(
                ai_engine.client.models,
                "generate_content",
                side_effect=[empty, valid],
            ) as mocked,
            patch.object(ai_engine.time, "sleep"),
        ):
            result = ai_engine.ask_ai(
                "Generation test",
                json_schema=ai_engine.GENERATION_JSON_SCHEMA,
            )

        self.assertEqual(result, valid.text)
        self.assertEqual(mocked.call_count, 2)
        self.assertEqual(
            mocked.call_args_list[0].kwargs["model"],
            ai_engine.MODEL_FALLBACKS[0],
        )
        self.assertEqual(
            mocked.call_args_list[1].kwargs["model"],
            ai_engine.MODEL_FALLBACKS[1],
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)

