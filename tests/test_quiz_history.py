import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import db
from ai import QuizQuestion
from backend import get_quiz_history


def make_questions():
    return (
        QuizQuestion(
            prompt="DBMS question 1?",
            options={
                "A": "First answer A",
                "B": "First answer B",
                "C": "First answer C",
                "D": "First answer D",
            },
            correct_answer="A",
            explanation="A is correct.",
            topic_label="Keys",
        ),
        QuizQuestion(
            prompt="DBMS question 2?",
            options={
                "A": "Second answer A",
                "B": "Second answer B",
                "C": "Second answer C",
                "D": "Second answer D",
            },
            correct_answer="B",
            explanation="B is correct.",
            topic_label="SQL",
        ),
    )


class QuizHistoryTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.db_path = Path(self.temp_dir.name) / "quizforge.db"

    def save_attempt(self, topic, choices, owner_username=None):
        quiz_id, question_ids = db.save_quiz(
            topic,
            "topic",
            make_questions(),
            db_path=self.db_path,
        )
        return db.save_quiz_result(
            quiz_id,
            dict(zip(question_ids, choices)),
            db_path=self.db_path,
            owner_username=owner_username,
        )

    def test_empty_database_returns_no_history(self):
        self.assertEqual(get_quiz_history(db_path=self.db_path), ())

    def test_one_saved_result_includes_history_fields(self):
        result_id = self.save_attempt("DBMS", ("A", "A"))

        history = get_quiz_history(db_path=self.db_path)

        self.assertEqual(len(history), 1)
        self.assertEqual(history[0].result_id, result_id)
        self.assertEqual(history[0].topic, "DBMS")
        self.assertEqual(history[0].score, 1)
        self.assertEqual(history[0].total_questions, 2)
        self.assertEqual(history[0].percentage, 50.0)
        self.assertTrue(history[0].created_at)

    def test_multiple_saved_results_keep_chart_percentages_in_order(self):
        self.save_attempt("DBMS", ("A", "B"))
        self.save_attempt("Java", ("B", "A"))
        self.save_attempt("Python", ("A", "A"))

        history = get_quiz_history(db_path=self.db_path)

        self.assertEqual(
            [(attempt.topic, attempt.percentage) for attempt in history],
            [("DBMS", 100.0), ("Java", 0.0), ("Python", 50.0)],
        )
        self.assertEqual(
            [attempt.percentage for attempt in history],
            [100.0, 0.0, 50.0],
        )

    def test_history_is_filtered_by_authenticated_username(self):
        self.save_attempt("DBMS", ("A", "B"), owner_username="UserA")
        self.save_attempt("Java", ("B", "A"), owner_username="UserB")

        history_a = get_quiz_history(
            db_path=self.db_path,
            owner_username="UserA",
        )
        history_b = get_quiz_history(
            db_path=self.db_path,
            owner_username="UserB",
        )

        self.assertEqual([attempt.topic for attempt in history_a], ["DBMS"])
        self.assertEqual([attempt.topic for attempt in history_b], ["Java"])


if __name__ == "__main__":
    unittest.main()
