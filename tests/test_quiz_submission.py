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

    def test_question_deadline_and_answer_survive_reruns(self):
        attempt = db.create_quiz_attempt(
            self.quiz_id,
            "student",
            db_path=self.db_path,
            now=100,
        )
        first_deadline = db.start_quiz_attempt_question(
            attempt.attempt_id,
            self.question_ids[0],
            db_path=self.db_path,
            now=100,
        )
        second_deadline = db.start_quiz_attempt_question(
            attempt.attempt_id,
            self.question_ids[0],
            db_path=self.db_path,
            now=130,
        )

        self.assertEqual(first_deadline, 100 + db.QUESTION_TIME_LIMIT_SECONDS)
        self.assertEqual(second_deadline, first_deadline)
        self.assertTrue(
            db.save_quiz_attempt_answer(
                attempt.attempt_id,
                self.question_ids[0],
                "A",
                db_path=self.db_path,
                now=159,
            )
        )
        self.assertFalse(
            db.save_quiz_attempt_answer(
                attempt.attempt_id,
                self.question_ids[0],
                "B",
                db_path=self.db_path,
                now=160,
            )
        )
        restored = db.get_quiz_attempt(
            attempt.attempt_id,
            self.quiz_id,
            "student",
            db_path=self.db_path,
        )
        self.assertIsNotNone(restored)
        self.assertEqual(restored.deadlines[self.question_ids[0]], first_deadline)
        self.assertEqual(restored.answers, {self.question_ids[0]: "A"})

    def test_attempt_cannot_save_a_result_twice(self):
        attempt = db.create_quiz_attempt(
            self.quiz_id,
            "student",
            db_path=self.db_path,
        )
        answers = dict(zip(self.question_ids, ("A", "B")))
        result = submit_quiz(
            self.quiz_id,
            answers,
            db_path=self.db_path,
            attempt_id=attempt.attempt_id,
        )

        self.assertIsNotNone(result.result_id)
        with self.assertRaisesRegex(ValueError, "already been submitted"):
            submit_quiz(
                self.quiz_id,
                answers,
                db_path=self.db_path,
                attempt_id=attempt.attempt_id,
            )


if __name__ == "__main__":
    unittest.main()
