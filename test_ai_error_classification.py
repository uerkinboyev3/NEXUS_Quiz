import ast
import re
import unittest
from pathlib import Path

source = Path("bot.py").read_text(encoding="utf-8-sig")
tree = ast.parse(source)

function_node = next(
    node for node in tree.body
    if isinstance(node, ast.FunctionDef)
    and node.name == "_ai_error_message"
)

module = ast.Module(body=[function_node], type_ignores=[])
namespace = {"re": re}
exec(compile(module, "bot.py", "exec"), namespace)

ai_error_message = namespace["_ai_error_message"]


class TestAIErrorClassification(unittest.TestCase):

    def test_daily_quota(self):
        for error in (
            "429: requests per day exceeded",
            "free_tier_requests limit reached",
            "Daily limit exceeded",
            "Quota exceeded per day",
        ):
            with self.subTest(error=error):
                self.assertIn("kunlik limiti", ai_error_message(error))

    def test_temporary_429(self):
        result = ai_error_message("HTTP 429: too many requests")
        self.assertIn("vaqtincha", result)
        self.assertNotIn("kunlik limiti", result)

    def test_resource_exhausted_without_daily_details(self):
        result = ai_error_message("RESOURCE_EXHAUSTED")
        self.assertIn("vaqtincha", result)
        self.assertNotIn("kunlik limiti", result)

    def test_server_errors(self):
        for error in (
            "HTTP 503",
            "HTTP 504",
            "UNAVAILABLE",
            "DEADLINE_EXCEEDED",
        ):
            with self.subTest(error=error):
                self.assertIn("serveri vaqtincha", ai_error_message(error))

    def test_generic_error(self):
        result = ai_error_message("Unknown internal failure")
        self.assertIn("texnik xatolik", result)

    def test_sensitive_details_not_returned(self):
        secret = "API_KEY_SECRET_123"
        result = ai_error_message(f"Unexpected error: {secret}")
        self.assertNotIn(secret, result)


if __name__ == "__main__":
    unittest.main(verbosity=2)
