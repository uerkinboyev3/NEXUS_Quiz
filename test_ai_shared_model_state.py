import json
import unittest
from unittest.mock import patch

import ai_engine


class TestSharedModelState(unittest.TestCase):

    def test_generation_and_review_share_same_model_state(self):
        received_states = []
        call_count = 0

        question = {
            "question": "Hujayraning asosiy vazifasi nima?",
            "options": [
                "Modda almashinuvi",
                "Faqat harakatlanish",
                "Faqat himoyalanish",
                "Faqat ko'payish",
            ],
            "correct_index": 0,
            "explanation": "Hujayra hayotiy jarayonlarni amalga oshiradi.",
            "concept": "Hujayra vazifasi",
            "needs_review": False,
        }

        def fake_ask_ai(prompt, model_state=None, json_schema=None, usage_tracker=None, usage_kind='unknown'):
            nonlocal call_count
            call_count += 1
            received_states.append(model_state)

            if call_count == 1:
                # Generation paytida quota fallback holatini simulyatsiya qilamiz.
                model_state["unavailable_models"] = [
                    "gemini-3.5-flash-lite"
                ]
                model_state["preferred_model"] = "gemini-3.8-flash"

                return json.dumps({"questions": [question]})

            # Review ham aynan shu state obyektini olganini tekshiramiz.
            self.assertIn(
                "gemini-3.5-flash-lite",
                model_state["unavailable_models"],
            )
            self.assertEqual(
                model_state["preferred_model"],
                "gemini-3.8-flash",
            )

            return json.dumps({
                "reviews": [
                    {"index": 0, "approved": True, "reason": "Question is valid."}
                ]
            })

        with (
            patch.object(ai_engine, "ask_ai", side_effect=fake_ask_ai),
            patch.object(
                ai_engine,
                "_build_generation_prompt",
                return_value="generation prompt",
            ),
            patch.object(
                ai_engine,
                "_validate_question",
                return_value=True,
            ),
            patch.object(
                ai_engine,
                "_is_duplicate",
                return_value=False,
            ),
        ):
            result = ai_engine.generate_quiz(
                source_text="Biologiya haqida test matni.",
                mode="new",
                count=1,
            )

        self.assertEqual(len(result), 1)
        self.assertEqual(call_count, 2)
        self.assertIs(received_states[0], received_states[1])
        self.assertIsNotNone(received_states[0])

        print("[PASS] Generation va review bir xil model_state ishlatdi.")
        print("[PASS] Quota fallback holati reviewgacha saqlandi.")


if __name__ == "__main__":
    unittest.main(verbosity=2)

