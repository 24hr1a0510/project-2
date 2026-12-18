from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from ai import QuizGenerationError, QuizQuestion
from backend import prepare_quiz_input
from streamlit.testing.v1 import AppTest


APP_PATH = Path(__file__).resolve().parents[1] / "app.py"


class QuestionCountTests(unittest.TestCase):
    def test_accepts_demo_question_counts(self):
        for count in (5, 10, 20, 50, 100, 200, 500):
            with self.subTest(count=count):
                result = prepare_quiz_input("DBMS", "", count)

                self.assertEqual(result.question_count, count)

    def test_accepts_question_count_with_pasted_notes(self):
        result = prepare_quiz_input("", "Study notes", 10)

        self.assertEqual(result.source_type, "notes")
        self.assertEqual(result.question_count, 10)

    def test_rejects_counts_outside_allowed_range(self):
        for count in (0, -1, 501):
            with self.subTest(count=count):
                with self.assertRaisesRegex(ValueError, "between 1 and 500"):
                    prepare_quiz_input("DBMS", "", count)

    def test_rejects_non_integer_question_counts(self):
        for count in (True, 1.5, "10"):
            with self.subTest(count=count):
                with self.assertRaisesRegex(ValueError, "between 1 and 500"):
                    prepare_quiz_input("DBMS", "", count)

    def test_create_quiz_form_passes_the_user_selected_count(self):
        generated_quiz = SimpleNamespace(
            questions=tuple(range(50)),
            title="Java",
            quiz_id=1,
        )
        with patch(
            "backend.generate_quiz",
            return_value=generated_quiz,
        ) as generate:
            app = AppTest.from_file(str(APP_PATH))
            app.session_state["authenticated_username"] = "student"
            app.run()
            next(
                item for item in app.text_input if item.label == "Subject"
            ).set_value("Java")
            next(
                item
                for item in app.number_input
                if item.label == "Number of questions"
            ).set_value(50)
            next(
                item for item in app.button if item.label == "Generate Quiz"
            ).click().run()

        self.assertEqual(generate.call_args.args[:3], ("Java", "", 50))
        self.assertEqual(len(app.session_state["generated_quiz"].questions), 50)

    def test_partial_generation_can_continue_from_the_remaining_questions(self):
        partial_questions = tuple(
            QuizQuestion(
                prompt=f"Java question {number}",
                options={
                    "A": f"Option {number} A",
                    "B": f"Option {number} B",
                    "C": f"Option {number} C",
                    "D": f"Option {number} D",
                },
                correct_answer="A",
                explanation="Option A is correct.",
                topic_label="Java",
            )
            for number in range(1, 4)
        )
        generated_quiz = SimpleNamespace(
            questions=tuple(range(50)),
            title="Java",
            quiz_id=1,
        )
        with patch(
            "backend.generate_quiz",
            side_effect=[
                QuizGenerationError(
                    "Gemini could not complete the request.",
                    partial_questions=partial_questions,
                ),
                generated_quiz,
            ],
        ) as generate:
            app = AppTest.from_file(str(APP_PATH))
            app.session_state["authenticated_username"] = "student"
            app.run()
            next(
                item for item in app.text_input if item.label == "Subject"
            ).set_value("Java")
            next(
                item
                for item in app.number_input
                if item.label == "Number of questions"
            ).set_value(50)
            next(
                item for item in app.button if item.label == "Generate Quiz"
            ).click().run()

            self.assertTrue(
                any(
                    "Generated 3 of 50 questions" in item.value
                    for item in app.error
                )
            )
            next(
                item
                for item in app.button
                if item.label == "Continue generating remaining 47 questions"
            ).click().run()

        self.assertEqual(generate.call_count, 2)
        self.assertEqual(
            generate.call_args.kwargs["existing_questions"],
            partial_questions,
        )
        self.assertEqual(len(app.session_state["generated_quiz"].questions), 50)


if __name__ == "__main__":
    unittest.main()
