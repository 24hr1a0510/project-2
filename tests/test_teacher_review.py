import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from ai import QuizQuestion
from backend import GeneratedQuiz
from streamlit.testing.v1 import AppTest


def make_quiz():
    return GeneratedQuiz(
        quiz_id=41,
        source_type="topic",
        title="DBMS",
        question_count=1,
        question_ids=(101,),
        questions=(
            QuizQuestion(
                prompt="What does a primary key identify?",
                options={
                    "A": "A row",
                    "B": "A table",
                    "C": "A database",
                    "D": "A query",
                },
                correct_answer="A",
                explanation="A primary key uniquely identifies a row.",
                topic_label="Keys",
            ),
        ),
    )


class TeacherReviewTests(unittest.TestCase):
    def generate_quiz_in_app(self, review_mode):
        app_path = Path(__file__).resolve().parents[1] / "app.py"
        with (
            patch("backend.generate_quiz", return_value=make_quiz()),
            patch("backend.get_quiz_history", return_value=()),
            patch(
                "backend.get_quiz_review_state",
                return_value=SimpleNamespace(
                    status="pending" if review_mode else "not_required",
                    token=None,
                ),
            ),
        ):
            app = AppTest.from_file(str(app_path))
            app.session_state["authenticated_username"] = "test-teacher"
            app.run()
            next(
                item for item in app.text_input if item.label == "Subject"
            ).set_value("DBMS")
            next(
                item
                for item in app.checkbox
                if item.label
                == "Require teacher review before students can attempt this quiz"
            ).set_value(review_mode)
            next(
                item for item in app.button if item.label == "Generate Quiz"
            ).click().run()
            next(
                item for item in app.radio if item.label == "Navigation"
            ).set_value("Take Quiz").run()
            if review_mode:
                app.query_params["page"] = "teacher_review"
                app.run()
        return app

    def test_normal_generation_allows_student_attempt_without_review(self):
        app = self.generate_quiz_in_app(review_mode=False)

        self.assertIn(
            "Choose one answer",
            [radio.label for radio in app.radio],
        )
        self.assertFalse(
            any("Correct answer:" in item.value for item in app.markdown)
        )

    def test_review_mode_blocks_attempt_until_approved(self):
        app = self.generate_quiz_in_app(review_mode=True)

        self.assertNotIn(
            "Choose one answer",
            [radio.label for radio in app.radio],
        )
        rendered_text = [
            item.value
            for item in (
                list(app.markdown)
                + list(app.subheader)
                + list(app.text)
                + list(app.caption)
                + list(app.info)
            )
        ]
        self.assertTrue(
            any("DBMS (Quiz ID: 41)" in text for text in rendered_text)
        )
        self.assertFalse(any("What does a primary key identify?" in text for text in rendered_text))
        self.assertFalse(any("Correct answer" in text for text in rendered_text))
        self.assertFalse(any("A. A row" in text for text in rendered_text))
        self.assertFalse(any("Explanation:" in text for text in rendered_text))
        button_labels = [button.label for button in app.button]
        self.assertIn("Approve quiz", button_labels)
        self.assertIn("Reject quiz", button_labels)
        self.assertTrue(
            any("awaiting teacher approval" in item.value for item in app.info)
        )


if __name__ == "__main__":
    unittest.main()
