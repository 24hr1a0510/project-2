import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

import db
from ai import QuizQuestion
from backend import submit_quiz


def make_questions():
    return (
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
    )


class LearnerLabelTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.db_path = Path(self.temp_dir.name) / "quizforge.db"
        self.quiz_id, self.question_ids = db.save_quiz(
            "DBMS",
            "topic",
            make_questions(),
            db_path=self.db_path,
        )
        self.answers = {self.question_ids[0]: "A"}

    def get_saved_label(self):
        with closing(sqlite3.connect(self.db_path)) as connection:
            return connection.execute(
                "SELECT student_label FROM quiz_results ORDER BY id DESC LIMIT 1"
            ).fetchone()[0]

    def test_submission_without_label_stores_null(self):
        submit_quiz(
            self.quiz_id,
            self.answers,
            db_path=self.db_path,
            student_label="",
        )

        self.assertIsNone(self.get_saved_label())

    def test_submission_trims_and_saves_optional_nickname(self):
        submit_quiz(
            self.quiz_id,
            self.answers,
            db_path=self.db_path,
            student_label="  StudyBuddy  ",
        )

        self.assertEqual(self.get_saved_label(), "StudyBuddy")

    def test_submission_accepts_exactly_80_characters(self):
        label = "n" * db.MAX_STUDENT_LABEL_LENGTH

        submit_quiz(
            self.quiz_id,
            self.answers,
            db_path=self.db_path,
            student_label=label,
        )

        self.assertEqual(self.get_saved_label(), label)

    def test_submission_rejects_labels_over_80_characters_without_saving(self):
        with self.assertRaisesRegex(ValueError, "80 characters or fewer"):
            submit_quiz(
                self.quiz_id,
                self.answers,
                db_path=self.db_path,
                student_label="n" * (db.MAX_STUDENT_LABEL_LENGTH + 1),
            )

        with closing(sqlite3.connect(self.db_path)) as connection:
            result_count = connection.execute(
                "SELECT COUNT(*) FROM quiz_results"
            ).fetchone()[0]
        self.assertEqual(result_count, 0)


if __name__ == "__main__":
    unittest.main()
