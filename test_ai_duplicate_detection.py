import unittest

import ai_engine


def question(concept, text):
    return {
        "concept": concept,
        "question": text,
    }


class TestDuplicateDetection(unittest.TestCase):

    def test_identical_question_is_duplicate(self):
        first = question(
            "Yurak tuzilishi",
            "Inson yuragi nechta kameradan iborat?",
        )
        second = question(
            "Boshqa concept",
            "Inson yuragi nechta kameradan iborat?",
        )
        self.assertTrue(ai_engine._is_duplicate(second, [first]))

    def test_case_and_punctuation_are_ignored(self):
        first = question(
            "Hujayra tuzilishi",
            "Hujayra qanday tuzilgan?",
        )
        second = question(
            "Boshqa mavzu",
            "HUJAYRA QANDAY TUZILGAN!",
        )
        self.assertTrue(ai_engine._is_duplicate(second, [first]))

    def test_similar_concepts_are_duplicates(self):
        first = question(
            "Hujayra membranasi vazifalari",
            "Membrananing vazifasi nima?",
        )
        second = question(
            "Hujayra membranasi vazifasi",
            "Membrana qanday vazifalarni bajaradi?",
        )
        self.assertTrue(ai_engine._is_duplicate(second, [first]))

    def test_strong_word_overlap_is_duplicate(self):
        first = question(
            "A",
            "Fotosintez jarayonida quyosh energiyasi kimyoviy energiyaga aylanadi",
        )
        second = question(
            "B",
            "Fotosintez jarayonida quyosh energiyasi kimyoviy energiyaga qanday aylanadi",
        )
        self.assertTrue(ai_engine._is_duplicate(second, [first]))

    def test_different_questions_are_not_duplicates(self):
        first = question(
            "Hujayra yadrosi",
            "Hujayra yadrosining asosiy vazifasi nima?",
        )
        second = question(
            "Fotosintez",
            "Fotosintez jarayoni qaysi organoidda amalga oshadi?",
        )
        self.assertFalse(ai_engine._is_duplicate(second, [first]))

    def test_shared_generic_words_are_not_enough(self):
        first = question(
            "Biologiya",
            "O'simlik hujayrasida suv qanday harakatlanadi?",
        )
        second = question(
            "Biologiya",
            "Hayvon hujayrasida energiya qanday hosil bo'ladi?",
        )
        self.assertFalse(ai_engine._is_duplicate(second, [first]))

    def test_empty_pool_is_not_duplicate(self):
        item = question("Yurak", "Yurak qanday ishlaydi?")
        self.assertFalse(ai_engine._is_duplicate(item, []))

    def test_non_dictionary_previous_item_is_ignored(self):
        item = question("Yurak", "Yurak qanday ishlaydi?")
        self.assertFalse(ai_engine._is_duplicate(item, [None, "invalid"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
