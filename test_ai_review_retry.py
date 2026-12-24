import json
import unittest
from unittest.mock import patch

import ai_engine


class TestAIReviewRetry(unittest.TestCase):

    def setUp(self):
        self.questions = [
            {
                "question": "Hujayraning asosiy vazifasi nima?",
                "options": ["A", "B", "C", "D"],
                "correct_index": 0,
            }
        ]

        self.valid_review = json.dumps({
            "reviews": [
                {
                    "index": 0,
                    "approved": True,
                    "reason": "Savol to'g'ri."
                }
            ]
        })

    def test_invalid_first_response_then_success(self):
        model_state = {}

        with patch.object(
            ai_engine,
            "ask_ai",
            side_effect=["[]", self.valid_review],
        ) as mock_ai:
            result = ai_engine._review_questions(
                "Test manbasi",
                self.questions,
                model_state=model_state,
            )

        self.assertEqual(len(result), 1)
        self.assertTrue(result[0]["approved"])
        self.assertEqual(mock_ai.call_count, 2)
        self.assertIs(
            mock_ai.call_args_list[0].kwargs["model_state"],
            model_state,
        )
        self.assertIs(
            mock_ai.call_args_list[1].kwargs["model_state"],
            model_state,
        )

    def test_all_three_invalid_responses_raise_error(self):
        with patch.object(
            ai_engine,
            "ask_ai",
            return_value="[]",
        ) as mock_ai:
            with self.assertRaises(RuntimeError):
                ai_engine._review_questions(
                    "Test manbasi",
                    self.questions,
                    model_state={},
                )

        self.assertEqual(mock_ai.call_count, 3)

    def test_duplicate_index_cannot_approve_unreviewed_question(self):
        questions = self.questions * 2

        invalid_review = json.dumps({
            "reviews": [
                {"index": 0, "approved": True},
                {"index": 0, "approved": True},
            ]
        })

        with patch.object(
            ai_engine,
            "ask_ai",
            return_value=invalid_review,
        ) as mock_ai:
            with self.assertRaises(RuntimeError):
                ai_engine._review_questions(
                    "Test manbasi",
                    questions,
                    model_state={},
                )

        self.assertEqual(mock_ai.call_count, 3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
