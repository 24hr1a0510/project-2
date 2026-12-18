import unittest

from backend import prepare_quiz_input


class QuestionCountTests(unittest.TestCase):
    def test_accepts_demo_question_counts(self):
        for count in (5, 10, 20):
            with self.subTest(count=count):
                result = prepare_quiz_input("DBMS", "", count)

                self.assertEqual(result.question_count, count)

    def test_accepts_question_count_with_pasted_notes(self):
        result = prepare_quiz_input("", "Study notes", 10)

        self.assertEqual(result.source_type, "notes")
        self.assertEqual(result.question_count, 10)

    def test_rejects_counts_outside_allowed_range(self):
        for count in (0, -1, 21):
            with self.subTest(count=count):
                with self.assertRaisesRegex(ValueError, "between 1 and 20"):
                    prepare_quiz_input("DBMS", "", count)

    def test_rejects_non_integer_question_counts(self):
        for count in (True, 1.5, "10"):
            with self.subTest(count=count):
                with self.assertRaisesRegex(ValueError, "between 1 and 20"):
                    prepare_quiz_input("DBMS", "", count)


if __name__ == "__main__":
    unittest.main()
