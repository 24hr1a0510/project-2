import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import db
from ai import QuizQuestion
from backend import submit_quiz


def make_questions():
    questions = []
    for position, correct_answer in enumerate(("A", "B"), start=1):
        questions.append(
            QuizQuestion(
                prompt=f"DBMS question {position}?",
                options={
                    "A": f"Question {position} option A",
                    "B": f"Question {position} option B",
                    "C": f"Question {position} option C",
                    "D": f"Question {position} option D",
                },
                correct_answer=correct_answer,
                explanation="Sample explanation.",
                topic_label="DBMS",
            )
        )
    return tuple(questions)


class QuizSubmissionTests(unittest.TestCase):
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

    def test_rejects_submission_with_unanswered_question(self):
        with self.assertRaisesRegex(ValueError, "answer every question"):
            submit_quiz(
                self.quiz_id,
                {self.question_ids[0]: "A"},
                db_path=self.db_path,
            )

    def test_rejects_unknown_quiz_id(self):
        with self.assertRaisesRegex(ValueError, "Quiz was not found"):
            submit_quiz(99999, {}, db_path=self.db_path)

    def test_rejects_unknown_question_id_or_invalid_option(self):
        with self.assertRaisesRegex(ValueError, "answer every question"):
            submit_quiz(
                self.quiz_id,
                {self.question_ids[0]: "A", 99999: "B"},
                db_path=self.db_path,
            )

        with self.assertRaisesRegex(ValueError, "four options"):
            submit_quiz(
                self.quiz_id,
                {self.question_ids[0]: "A", self.question_ids[1]: "E"},
                db_path=self.db_path,
            )

    def test_rejects_non_integer_question_ids(self):
        with self.assertRaisesRegex(ValueError, "question IDs are invalid"):
            submit_quiz(
                self.quiz_id,
                {str(self.question_ids[0]): "A", self.question_ids[1]: "B"},
                db_path=self.db_path,
            )


if __name__ == "__main__":
    unittest.main()
