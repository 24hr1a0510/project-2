import unittest

from backend import prepare_quiz_input


class PrepareQuizInputTests(unittest.TestCase):
    def test_accepts_topic(self):
        result = prepare_quiz_input("  DBMS  ", "")

        self.assertEqual(result.source_type, "topic")
        self.assertEqual(result.source_text, "DBMS")
        self.assertIsNone(result.notes)

    def test_accepts_pasted_notes(self):
        result = prepare_quiz_input("", "  Keys organize database tables.  ")

        self.assertEqual(result.source_type, "notes")
        self.assertEqual(result.source_text, "Keys organize database tables.")
        self.assertIsNone(result.topic)

    def test_rejects_empty_and_whitespace_only_input(self):
        for topic, notes in [("", ""), ("   ", " \n\t ")]:
            with self.subTest(topic=topic, notes=notes):
                with self.assertRaisesRegex(ValueError, "Enter a topic or paste study notes"):
                    prepare_quiz_input(topic, notes)

    def test_notes_are_primary_when_both_inputs_are_provided(self):
        result = prepare_quiz_input("Normalization", "Notes about normal forms.")

        self.assertEqual(result.source_type, "notes")
        self.assertEqual(result.source_text, "Notes about normal forms.")
        self.assertEqual(result.topic, "Normalization")


if __name__ == "__main__":
    unittest.main()
