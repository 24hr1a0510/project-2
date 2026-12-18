import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import db
from ai import QuizQuestion
from backend import submit_quiz


def make_questions():
    questions = []
    for position, correct_answer in enumerate(("A", "B", "C", "D"), start=1):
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
                topic_label="Keys" if position <= 2 else "SQL",
            )
        )
    return tuple(questions)


class QuizGradingTests(unittest.TestCase):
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

    def test_all_answers_correct(self):
        answers = dict(zip(self.question_ids, ("A", "B", "C", "D")))

        result = submit_quiz(self.quiz_id, answers, db_path=self.db_path)

        self.assertEqual(result.correct_answers, 4)
        self.assertEqual(result.total_questions, 4)
        self.assertEqual(result.percentage, 100.0)
        self.assertTrue(all(answer.is_correct for answer in result.answers))
        self.assertEqual(result.weak_topics, ())

    def test_all_answers_incorrect(self):
        answers = dict(zip(self.question_ids, ("B", "C", "D", "A")))

        result = submit_quiz(self.quiz_id, answers, db_path=self.db_path)

        self.assertEqual(result.correct_answers, 0)
        self.assertEqual(result.total_questions, 4)
        self.assertEqual(result.percentage, 0.0)
        self.assertEqual(
            [(topic.topic_label, topic.missed_count) for topic in result.weak_topics],
            [("Keys", 2), ("SQL", 2)],
        )
        self.assertEqual(
            len(result.weak_topics[0].missed_questions),
            2,
        )
        self.assertTrue(all(not answer.is_correct for answer in result.answers))

    def test_half_the_answers_correct(self):
        answers = dict(zip(self.question_ids, ("A", "B", "D", "A")))

        result = submit_quiz(self.quiz_id, answers, db_path=self.db_path)

        self.assertEqual(result.correct_answers, 2)
        self.assertEqual(result.total_questions, 4)
        self.assertEqual(result.percentage, 50.0)
        self.assertEqual(
            [(topic.topic_label, topic.missed_count) for topic in result.weak_topics],
            [("SQL", 2)],
        )
        incorrect = next(answer for answer in result.answers if not answer.is_correct)
        self.assertEqual(incorrect.selected_option, "D")
        self.assertEqual(incorrect.correct_option, "C")
        self.assertEqual(incorrect.correct_text, "Question 3 option C")
        self.assertEqual(incorrect.explanation, "Sample explanation.")

    def test_timed_submission_records_unanswered_questions_and_duration(self):
        attempt = db.create_quiz_attempt(
            self.quiz_id,
            "student",
            db_path=self.db_path,
        )
        result = submit_quiz(
            self.quiz_id,
            {self.question_ids[0]: "A"},
            db_path=self.db_path,
            allow_unanswered=True,
            time_taken_seconds=95,
            attempt_id=attempt.attempt_id,
        )

        self.assertEqual(result.correct_answers, 1)
        self.assertEqual(result.unanswered_questions, 3)
        self.assertEqual(result.time_taken_seconds, 95)
        self.assertEqual(result.percentage, 25.0)
        self.assertTrue(result.answers[0].is_answered)
        self.assertTrue(result.answers[0].is_correct)
        self.assertFalse(result.answers[1].is_answered)
        self.assertIsNone(result.answers[1].selected_option)
        stored_result = db.get_quiz_results(db_path=self.db_path)[0]
        self.assertEqual(stored_result.unanswered_questions, 3)
        self.assertEqual(stored_result.time_taken_seconds, 95)


if __name__ == "__main__":
    unittest.main()
