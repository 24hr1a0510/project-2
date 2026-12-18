import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import backend
import db
from ai import QuizQuestion


def make_questions():
    return (
        QuizQuestion(
            prompt="What does a primary key identify?",
            options={
                "A": "A unique row",
                "B": "A query",
                "C": "A database file",
                "D": "A network connection",
            },
            correct_answer="A",
            explanation="A primary key uniquely identifies a row.",
            topic_label="Keys",
        ),
    )


class QuizSharingTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.db_path = Path(self.temp_dir.name) / "quizforge.db"
        self.quiz_id, self.question_ids = db.save_quiz(
            "DBMS",
            "topic",
            make_questions(),
            db_path=self.db_path,
            review_required=True,
        )

    def test_approval_is_persisted_and_reapproval_returns_same_token(self):
        pending = backend.get_quiz_review_state(
            self.quiz_id,
            db_path=self.db_path,
        )
        self.assertEqual(pending.status, "pending")
        self.assertIsNone(pending.token)

        token = backend.approve_quiz(self.quiz_id, db_path=self.db_path)
        repeated_token = backend.approve_quiz(
            self.quiz_id,
            db_path=self.db_path,
        )
        approved = backend.get_quiz_review_state(
            self.quiz_id,
            db_path=self.db_path,
        )

        self.assertEqual(len(token), 43)
        self.assertEqual(token, repeated_token)
        self.assertEqual(approved.status, "approved")
        self.assertEqual(approved.token, token)
        self.assertEqual(
            db.get_approved_quiz_id(token, db_path=self.db_path),
            self.quiz_id,
        )

    def test_each_approved_quiz_gets_a_different_token(self):
        first_token = backend.approve_quiz(self.quiz_id, db_path=self.db_path)
        second_quiz_id, _ = db.save_quiz(
            "Operating Systems",
            "topic",
            make_questions(),
            db_path=self.db_path,
            review_required=True,
        )

        second_token = backend.approve_quiz(
            second_quiz_id,
            db_path=self.db_path,
        )

        self.assertNotEqual(first_token, second_token)
        self.assertEqual(
            db.get_approved_quiz_id(second_token, db_path=self.db_path),
            second_quiz_id,
        )

    def test_backend_generation_persists_review_required_as_pending(self):
        with patch.object(
            backend.ai,
            "generate_questions",
            return_value=make_questions(),
        ):
            generated = backend.generate_quiz(
                "DBMS",
                "",
                1,
                db_path=self.db_path,
                review_required=True,
            )

        state = backend.get_quiz_review_state(
            generated.quiz_id,
            db_path=self.db_path,
        )
        self.assertEqual(state.status, "pending")
        self.assertIsNone(state.token)

    def test_student_view_contains_no_answer_key_or_explanation(self):
        token = backend.approve_quiz(self.quiz_id, db_path=self.db_path)

        shared_quiz = backend.get_shared_quiz(token, db_path=self.db_path)
        question = shared_quiz.questions[0]

        self.assertEqual(shared_quiz.quiz_id, self.quiz_id)
        self.assertEqual(shared_quiz.title, "DBMS")
        self.assertEqual(question.options["A"], "A unique row")
        self.assertFalse(hasattr(question, "correct_option"))
        self.assertFalse(hasattr(question, "correct_answer"))
        self.assertFalse(hasattr(question, "explanation"))

    def test_pending_and_rejected_quizzes_cannot_be_opened(self):
        pending_token = "A" * 43
        with self.assertRaises(db.QuizNotFoundError):
            backend.get_shared_quiz(pending_token, db_path=self.db_path)

        token = backend.approve_quiz(self.quiz_id, db_path=self.db_path)
        backend.reject_quiz(self.quiz_id, db_path=self.db_path)
        rejected = backend.get_quiz_review_state(
            self.quiz_id,
            db_path=self.db_path,
        )

        self.assertEqual(rejected.status, "rejected")
        self.assertIsNone(rejected.token)
        with self.assertRaises(db.QuizNotFoundError):
            backend.get_shared_quiz(token, db_path=self.db_path)

    def test_rejecting_pending_quiz_never_creates_a_link(self):
        backend.reject_quiz(self.quiz_id, db_path=self.db_path)
        state = backend.get_quiz_review_state(
            self.quiz_id,
            db_path=self.db_path,
        )

        self.assertEqual(state.status, "rejected")
        self.assertIsNone(state.token)
        with self.assertRaises(ValueError):
            backend.approve_quiz(self.quiz_id, db_path=self.db_path)

    def test_shared_submission_rechecks_token_and_saves_result(self):
        token = backend.approve_quiz(self.quiz_id, db_path=self.db_path)
        shared_quiz = backend.get_shared_quiz(token, db_path=self.db_path)
        result = backend.submit_shared_quiz(
            token,
            {shared_quiz.questions[0].question_id: "A"},
            db_path=self.db_path,
        )

        self.assertGreater(result.result_id, 0)
        history = db.get_quiz_results(db_path=self.db_path)
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0].score, 1)

        backend.reject_quiz(self.quiz_id, db_path=self.db_path)
        with self.assertRaises(db.QuizNotFoundError):
            backend.submit_shared_quiz(
                token,
                {shared_quiz.questions[0].question_id: "A"},
                db_path=self.db_path,
            )

    def test_shared_submission_rejects_modified_answers(self):
        token = backend.approve_quiz(self.quiz_id, db_path=self.db_path)

        with self.assertRaisesRegex(ValueError, "answer every question"):
            backend.submit_shared_quiz(
                token,
                {999999: "A"},
                db_path=self.db_path,
            )
        with self.assertRaisesRegex(ValueError, "four options"):
            backend.submit_shared_quiz(
                token,
                {self.question_ids[0]: "E"},
                db_path=self.db_path,
            )

        self.assertEqual(db.get_quiz_results(db_path=self.db_path), ())


if __name__ == "__main__":
    unittest.main()
