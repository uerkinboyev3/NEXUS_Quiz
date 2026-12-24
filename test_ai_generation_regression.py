import json
import unittest
from unittest.mock import patch

import ai_engine


def make_question(number):
    return {
        "subject": "Biologiya",
        "topic": "Hujayra",
        "level": "O'rta",
        "concept": f"Concept {number}",
        "question": f"Hujayra haqidagi savol {number} nima?",
        "options": ["A", "B", "C", "D"],
        "correct_index": 0,
        "explanation": "Ilmiy izoh.",
        "needs_review": False,
    }


class TestGenerationRegression(unittest.TestCase):

    def run_generation(self, count, generated_batches, approvals=None):
        batch_index = 0
        approvals = approvals or {}

        def fake_ask(prompt, model_state=None, json_schema=None, usage_tracker=None, usage_kind='unknown'):
            nonlocal batch_index
            batch = generated_batches[min(batch_index, len(generated_batches)-1)]
            batch_index += 1
            return json.dumps({"questions": batch})

        def fake_review(source, questions, model_state=None, mode='existing', usage_tracker=None):
            result = []
            for i, question in enumerate(questions):
                approved = approvals.get(question["concept"], True)
                result.append({
                    "index": i,
                    "approved": approved,
                    "reason": "Offline regression test",
                })
            return result

        with (
            patch.object(ai_engine, "ask_ai", side_effect=fake_ask),
            patch.object(ai_engine, "_build_generation_prompt", return_value="test"),
            patch.object(ai_engine, "_validate_question", return_value=True),
            patch.object(ai_engine, "_is_duplicate", side_effect=lambda q, pool: any(
                x["concept"] == q["concept"] for x in pool
            )),
            patch.object(ai_engine, "_review_questions", side_effect=fake_review),
        ):
            return ai_engine.generate_quiz("Test source", "new", count)

    def test_over_generation_returns_exact_count(self):
        result = self.run_generation(
            2, [[make_question(i) for i in range(5)]]
        )
        self.assertEqual(len(result), 2)

    def test_one_approved_per_batch_can_complete(self):
        batches = [[make_question(i)] for i in range(1, 6)]
        result = self.run_generation(5, batches)
        self.assertEqual(len(result), 5)

    def test_no_progress_stops_with_controlled_error(self):
        with self.assertRaises(RuntimeError):
            self.run_generation(3, [[make_question(1)]] * 10,
                                {"Concept 1": False})

    def test_duplicate_questions_are_not_reaccepted(self):
        question = make_question(1)
        with self.assertRaises(RuntimeError):
            self.run_generation(2, [[question], [question], [question], [question]])

    def test_exact_requested_count_is_returned(self):
        result = self.run_generation(
            3, [[make_question(i) for i in range(1, 6)]]
        )
        self.assertEqual(len(result), 3)


    def test_invalid_json_responses_stop_after_max_batches(self):
        with (
            patch.object(ai_engine, "ask_ai", return_value="INVALID"),
            patch.object(ai_engine, "_build_generation_prompt", return_value="test"),
        ):
            with self.assertRaises(RuntimeError):
                ai_engine.generate_quiz("Test source", "new", 2)

    def test_non_list_questions_stop_after_max_batches(self):
        with (
            patch.object(
                ai_engine, "ask_ai",
                return_value=json.dumps({"questions": "invalid"}),
            ),
            patch.object(ai_engine, "_build_generation_prompt", return_value="test"),
        ):
            with self.assertRaises(RuntimeError):
                ai_engine.generate_quiz("Test source", "new", 2)

    def test_invalid_responses_stop_with_no_progress_guard(self):
        with (
            patch.object(ai_engine, "ask_ai", return_value="INVALID") as mocked,
            patch.object(ai_engine, "_build_generation_prompt", return_value="test"),
        ):
            with self.assertRaises(RuntimeError):
                ai_engine.generate_quiz("Test source", "new", 2)

            self.assertEqual(
                mocked.call_count,
                ai_engine.MAX_REGENERATION_ROUNDS,
            )


    def test_existing_mode_prompt(self):
        prompt = ai_engine._build_generation_prompt(
            "Manbadagi tayyor savol", "existing", 3, [], 1
        )
        self.assertIn("Faqat manbada aniq mavjud", prompt)
        self.assertIn("Yangi savol, fakt yoki javob yaratma", prompt)
        self.assertIn("3 ta savol yarat.", prompt)
        self.assertIn("Manbadagi tayyor savol", prompt)

    def test_mixed_mode_prompt(self):
        prompt = ai_engine._build_generation_prompt(
            "Biologiya manbasi", "mixed", 3, [], 1
        )
        self.assertIn("mavjud savollardan foydalan", prompt)
        self.assertIn("yangi savollar ham yarat", prompt)
        self.assertIn("3 ta yangi, noyob savol yarat.", prompt)

    def test_new_mode_prompt(self):
        prompt = ai_engine._build_generation_prompt(
            "Tarix manbasi", "new", 3, [], 1
        )
        self.assertIn("yangi", prompt.lower())
        self.assertIn("ishonchli umumiy bilimlardan", prompt)
        self.assertIn("Manba yagona fakt manbasi emas", prompt)
        self.assertIn("faqat shu mavzu doirasida", prompt)
        self.assertIn("Tarix manbasi", prompt)


if __name__ == "__main__":
    unittest.main(verbosity=2)
