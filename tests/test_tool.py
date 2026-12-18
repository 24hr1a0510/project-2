import json
import os
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import ai
import db
from ai import QuizQuestion
from backend import save_quiz_result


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


class FakeOpenAI:
    def __init__(self, tool_calls):
        message = SimpleNamespace(content=None, tool_calls=tool_calls)
        self.response = SimpleNamespace(choices=[SimpleNamespace(message=message)])
        self.request = None
        self.chat = SimpleNamespace(
            completions=SimpleNamespace(create=self.create)
        )

    def create(self, **kwargs):
        self.request = kwargs
        return self.response


class SaveQuizResultTests(unittest.TestCase):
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

    def test_saves_valid_submission_and_returns_structured_success(self):
        response = save_quiz_result(
            self.quiz_id,
            {self.question_ids[0]: "A", self.question_ids[1]: "A"},
            student_label="sample-student",
            db_path=self.db_path,
        )

        self.assertTrue(response["ok"])
        self.assertEqual(response["correct_answers"], 1)
        self.assertEqual(response["total_questions"], 2)
        self.assertEqual(response["percentage"], 50.0)
        self.assertEqual(
            response["weak_topics"],
            [{"topic": "SQL", "missed_count": 1}],
        )

    def test_rejects_duplicate_question_ids(self):
        response = save_quiz_result(
            self.quiz_id,
            [
                {"question_id": self.question_ids[0], "selected_option": "A"},
                {"question_id": self.question_ids[0], "selected_option": "B"},
            ],
            db_path=self.db_path,
        )

        self.assertFalse(response["ok"])
        self.assertIn("Duplicate question IDs", response["error"])

    def test_rejects_unknown_incomplete_and_invalid_answers(self):
        cases = [
            (99999, {self.question_ids[0]: "A", self.question_ids[1]: "B"}),
            (self.quiz_id, {self.question_ids[0]: "A"}),
            (self.quiz_id, {self.question_ids[0]: "A", self.question_ids[1]: "E"}),
            (self.quiz_id, {99999: "A", self.question_ids[1]: "B"}),
        ]
        for quiz_id, answers in cases:
            with self.subTest(quiz_id=quiz_id, answers=answers):
                response = save_quiz_result(
                    quiz_id,
                    answers,
                    db_path=self.db_path,
                )
                self.assertFalse(response["ok"])
                self.assertIn("error", response)

        with closing(sqlite3.connect(self.db_path)) as connection:
            result_count = connection.execute(
                "SELECT COUNT(*) FROM quiz_results"
            ).fetchone()[0]
        self.assertEqual(result_count, 0)

    def test_database_failure_returns_failure_without_partial_result(self):
        with closing(sqlite3.connect(self.db_path)) as connection:
            connection.execute(
                """
                CREATE TRIGGER fail_tool_answer_insert
                BEFORE INSERT ON student_answers
                BEGIN
                    SELECT RAISE(ABORT, 'forced test failure');
                END
                """
            )

        response = save_quiz_result(
            self.quiz_id,
            {self.question_ids[0]: "A", self.question_ids[1]: "B"},
            db_path=self.db_path,
        )

        self.assertFalse(response["ok"])
        self.assertEqual(response["error"], "Could not save the quiz result.")
        with closing(sqlite3.connect(self.db_path)) as connection:
            result_count = connection.execute(
                "SELECT COUNT(*) FROM quiz_results"
            ).fetchone()[0]
        self.assertEqual(result_count, 0)

    def test_ai_can_request_only_allowlisted_save_tool_and_score_is_ignored(self):
        tool_arguments = {
            "quiz_id": self.quiz_id,
            "answers": [
                {
                    "question_id": self.question_ids[0],
                    "selected_option": "A",
                },
                {
                    "question_id": self.question_ids[1],
                    "selected_option": "A",
                },
            ],
            "score": 999,
        }
        tool_call = SimpleNamespace(
            function=SimpleNamespace(
                name="save_quiz_result",
                arguments=json.dumps(tool_arguments),
            )
        )
        client = FakeOpenAI([tool_call])
        expected_result = {
            "ok": True,
            "result_id": 41,
            "correct_answers": 1,
            "total_questions": 2,
            "percentage": 50.0,
            "weak_topics": [{"topic": "SQL", "missed_count": 1}],
        }

        with patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}):
            with patch.object(ai, "load_dotenv"):
                with patch.object(ai, "OpenAI", return_value=client):
                    with patch(
                        "backend.save_quiz_result",
                        return_value=expected_result,
                    ) as save_action:
                        response = ai.request_save_quiz_result(
                            "Please save my completed quiz.",
                            self.quiz_id,
                            {
                                self.question_ids[0]: "A",
                                self.question_ids[1]: "A",
                            },
                        )

        tools = client.request["tools"]
        self.assertEqual(len(tools), 1)
        self.assertEqual(
            tools[0]["function"]["name"],
            "save_quiz_result",
        )
        self.assertEqual(client.request["tool_choice"], "auto")
        self.assertTrue(response["ok"])
        self.assertEqual(response["correct_answers"], 1)
        self.assertEqual(response["percentage"], 50.0)
        self.assertEqual(
            save_action.call_args.args,
            (
                self.quiz_id,
                {
                    self.question_ids[0]: "A",
                    self.question_ids[1]: "A",
                },
            ),
        )
        self.assertNotIn("score", save_action.call_args.kwargs)

    def test_ai_cannot_dispatch_an_unlisted_tool(self):
        tool_call = SimpleNamespace(
            function=SimpleNamespace(
                name="run_sql",
                arguments="{}",
            )
        )
        client = FakeOpenAI([tool_call])

        with patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}):
            with patch.object(ai, "load_dotenv"):
                with patch.object(ai, "OpenAI", return_value=client):
                    response = ai.request_save_quiz_result(
                        "Save my completed quiz.",
                        self.quiz_id,
                        {
                            self.question_ids[0]: "A",
                            self.question_ids[1]: "B",
                        },
                    )

        self.assertFalse(response["ok"])
        self.assertIn("not allowed", response["error"])
        with closing(sqlite3.connect(self.db_path)) as connection:
            result_count = connection.execute(
                "SELECT COUNT(*) FROM quiz_results"
            ).fetchone()[0]
        self.assertEqual(result_count, 0)


if __name__ == "__main__":
    unittest.main()
