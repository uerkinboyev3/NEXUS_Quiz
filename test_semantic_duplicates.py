import unittest
import ai_engine


def question(
    text,
    concept,
    subject="Dasturlash",
    topic="Python",
    answer="",
):
    return {
        "subject": subject,
        "topic": topic,
        "question": text,
        "concept": concept,
        "options": [answer, "Wrong A", "Wrong B", "Wrong C"],
        "correct_index": 0,
    }


class TestSemanticDuplicates(unittest.TestCase):

    def test_exact_duplicate(self):
        first = question("Python nima?", "Python")
        second = question("Python nima?", "Python")
        self.assertTrue(ai_engine._is_duplicate(second, [first]))

    def test_similar_question(self):
        first = question(
            "Python qanday dasturlash tili?",
            "Python dasturlash tili",
        )
        second = question(
            "Python nima turdagi dasturlash tili hisoblanadi?",
            "Python dasturlash tili",
        )
        self.assertTrue(ai_engine._is_duplicate(second, [first]))

    def test_different_concepts_are_not_duplicates(self):
        first = question("Python nima?", "Python")
        second = question("Funksiya nima?", "Funksiyalar")
        self.assertFalse(ai_engine._is_duplicate(second, [first]))


class TestSemanticDuplicateEdgeCases(unittest.TestCase):

    def test_same_knowledge_different_wording_and_concept(self):
        answer = "Yuqori darajali, umumiy maqsadli dasturlash tili"
        first = question(
            "Python qanday dasturlash tili?",
            "Python xususiyatlari",
            answer=answer,
        )
        second = question(
            "Python qaysi toifadagi til hisoblanadi?",
            "Python tasnifi",
            answer=answer,
        )
        self.assertTrue(ai_engine._is_duplicate(second, [first]))

    def test_different_knowledge_same_topic(self):
        first = question(
            "Python qanday dasturlash tili?",
            "Python tasnifi",
            answer="Yuqori darajali dasturlash tili",
        )
        second = question(
            "Python sintaksisi qanday xususiyatga ega?",
            "Python sintaksisi",
            answer="Sodda va o'qilishi oson",
        )
        self.assertFalse(ai_engine._is_duplicate(second, [first]))


if __name__ == "__main__":
    unittest.main()
