import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

import db
from ai import QuizQuestion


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


class DatabasePersistenceTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.db_path = Path(self.temp_dir.name) / "quizforge.db"

    def create_quiz(self, topic="DBMS"):
        return db.save_quiz(
            topic,
            "topic",
            make_questions(),
            db_path=self.db_path,
        )

    def test_initialization_creates_five_tables_and_is_repeatable(self):
        db.initialize_database(self.db_path)
        db.initialize_database(self.db_path)

        with closing(sqlite3.connect(self.db_path)) as connection:
            tables = {
                row[0]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = ?",
                    ("table",),
                )
            }

        self.assertTrue(
            {
                "quizzes",
                "questions",
                "quiz_results",
                "student_answers",
                "weak_topics",
            }.issubset(tables)
        )

    def test_initialization_preserves_legacy_results_and_adds_timer_columns(self):
        with closing(sqlite3.connect(self.db_path)) as connection:
            connection.executescript(
                """
                CREATE TABLE quizzes (
                    id INTEGER PRIMARY KEY,
                    topic TEXT NOT NULL,
                    source_type TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE quiz_results (
                    id INTEGER PRIMARY KEY,
                    quiz_id INTEGER NOT NULL,
                    student_label TEXT,
                    score INTEGER NOT NULL,
                    total_questions INTEGER NOT NULL,
                    percentage REAL NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE student_answers (
                    id INTEGER PRIMARY KEY,
                    result_id INTEGER NOT NULL,
                    question_id INTEGER NOT NULL,
                    selected_option TEXT NOT NULL,
                    is_correct INTEGER NOT NULL
                );
                INSERT INTO quizzes (id, topic, source_type)
                VALUES (1, 'DBMS', 'topic');
                INSERT INTO quiz_results (
                    id, quiz_id, student_label, score, total_questions, percentage
                ) VALUES (7, 1, 'existing-student', 3, 5, 60.0);
                INSERT INTO student_answers (
                    id, result_id, question_id, selected_option, is_correct
                ) VALUES (11, 7, 1, 'A', 1);
                """
            )

        db.initialize_database(self.db_path)

        with closing(sqlite3.connect(self.db_path)) as connection:
            result = connection.execute(
                """
                SELECT id, student_label, score, total_questions, percentage,
                       unanswered_questions, time_taken_seconds
                FROM quiz_results WHERE id = ?
                """,
                (7,),
            ).fetchone()
            answered = connection.execute(
                """
                SELECT selected_option, is_correct, is_answered
                FROM student_answers WHERE id = ?
                """,
                (11,),
            ).fetchone()

        self.assertEqual(result, (7, "existing-student", 3, 5, 60.0, 0, 0))
        self.assertEqual(answered, ("A", 1, 1))

    def test_saves_quiz_and_result_details(self):
        quiz_id, question_ids = self.create_quiz()
        result_id = db.save_quiz_result(
            quiz_id,
            {question_ids[0]: "A", question_ids[1]: "A"},
            student_label="sample-student",
            db_path=self.db_path,
        )

        with closing(sqlite3.connect(self.db_path)) as connection:
            result = connection.execute(
                """
                SELECT score, total_questions, percentage, student_label
                FROM quiz_results WHERE id = ?
                """,
                (result_id,),
            ).fetchone()
            answers = connection.execute(
                """
                SELECT question_id, selected_option, is_correct
                FROM student_answers WHERE result_id = ? ORDER BY question_id
                """,
                (result_id,),
            ).fetchall()
            weak_topics = connection.execute(
                """
                SELECT topic_label, missed_count
                FROM weak_topics WHERE result_id = ?
                """,
                (result_id,),
            ).fetchall()

        self.assertEqual(result, (1, 2, 50.0, "sample-student"))
        self.assertEqual(
            answers,
            [(question_ids[0], "A", 1), (question_ids[1], "A", 0)],
        )
        self.assertEqual(weak_topics, [("SQL", 1)])

    def test_uses_parameterized_values_for_quiz_and_label(self):
        injected_text = "DBMS'); DROP TABLE quizzes;--"
        quiz_id, question_ids = self.create_quiz(injected_text)

        result_id = db.save_quiz_result(
            quiz_id,
            {question_ids[0]: "A", question_ids[1]: "B"},
            student_label=injected_text,
            db_path=self.db_path,
        )

        with closing(sqlite3.connect(self.db_path)) as connection:
            quiz = connection.execute(
                "SELECT topic FROM quizzes WHERE id = ?",
                (quiz_id,),
            ).fetchone()
            result = connection.execute(
                "SELECT student_label FROM quiz_results WHERE id = ?",
                (result_id,),
            ).fetchone()

        self.assertEqual(quiz, (injected_text,))
        self.assertEqual(result, (injected_text,))
        self.assertTrue(self.db_path.exists())

    def test_foreign_keys_are_enforced(self):
        db.initialize_database(self.db_path)

        with closing(sqlite3.connect(self.db_path)) as connection:
            connection.execute("PRAGMA foreign_keys = ON")
            with self.assertRaises(sqlite3.IntegrityError):
                connection.execute(
                    """
                    INSERT INTO quiz_results (
                        quiz_id, score, total_questions, percentage
                    ) VALUES (?, ?, ?, ?)
                    """,
                    (99999, 0, 1, 0.0),
                )

    def test_rejects_incomplete_answers_without_saving_a_result(self):
        quiz_id, question_ids = self.create_quiz()

        with self.assertRaisesRegex(ValueError, "answer every question"):
            db.save_quiz_result(
                quiz_id,
                {question_ids[0]: "A"},
                db_path=self.db_path,
            )

        with closing(sqlite3.connect(self.db_path)) as connection:
            count = connection.execute(
                "SELECT COUNT(*) FROM quiz_results"
            ).fetchone()[0]
        self.assertEqual(count, 0)

    def test_rolls_back_result_when_answer_insert_fails(self):
        quiz_id, question_ids = self.create_quiz()
        with closing(sqlite3.connect(self.db_path)) as connection:
            connection.execute(
                """
                CREATE TRIGGER fail_answer_insert
                BEFORE INSERT ON student_answers
                BEGIN
                    SELECT RAISE(ABORT, 'forced test failure');
                END
                """
            )

        with self.assertRaises(db.QuizDatabaseError):
            db.save_quiz_result(
                quiz_id,
                {question_ids[0]: "A", question_ids[1]: "B"},
                db_path=self.db_path,
            )

        with closing(sqlite3.connect(self.db_path)) as connection:
            results = connection.execute(
                "SELECT COUNT(*) FROM quiz_results"
            ).fetchone()[0]
            answers = connection.execute(
                "SELECT COUNT(*) FROM student_answers"
            ).fetchone()[0]
        self.assertEqual(results, 0)
        self.assertEqual(answers, 0)


if __name__ == "__main__":
    unittest.main()
