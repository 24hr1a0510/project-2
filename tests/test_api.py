import unittest
from unittest.mock import patch

from fastapi import HTTPException
from pydantic import ValidationError

import ai
import api
import backend
import db


def sample_question():
    return ai.QuizQuestion(
        prompt="What does a primary key identify?",
        options={
            "A": "A unique row",
            "B": "A database file",
            "C": "A query plan",
            "D": "A network connection",
        },
        correct_answer="A",
        explanation="A primary key uniquely identifies each row.",
        topic_label="Keys",
    )


class QuizForgeAPITests(unittest.TestCase):
    def test_openapi_documents_routes_and_error_statuses(self):
        openapi = api.app.openapi()
        paths = openapi["paths"]

        self.assertIn("/api/quizzes", paths)
        self.assertIn("503", paths["/api/quizzes"]["post"]["responses"])
        self.assertIn(
            "404",
            paths["/api/quizzes/{quiz_id}"]["get"]["responses"],
        )
        self.assertIn(
            "/api/quizzes/{quiz_id}/results",
            paths,
        )

    def test_create_quiz_returns_public_questions_only(self):
        question = sample_question()
        generated = backend.GeneratedQuiz(
            quiz_id=12,
            source_type="topic",
            title="DBMS",
            question_count=1,
            question_ids=(41,),
            questions=(question,),
        )

        with patch.object(api.backend, "generate_quiz", return_value=generated):
            response = api.create_quiz(
                api.QuizCreateRequest(topic="DBMS", question_count=1)
            )

        self.assertEqual(response.quiz_id, 12)
        self.assertEqual(response.questions[0].options, question.options)
        self.assertFalse(hasattr(response.questions[0], "correct_answer"))
        self.assertFalse(hasattr(response.questions[0], "explanation"))

    def test_create_quiz_rejects_empty_source_and_invalid_count(self):
        with self.assertRaises(HTTPException) as empty_source:
            api.create_quiz(
                api.QuizCreateRequest(
                    topic="  ",
                    notes="  ",
                    question_count=10,
                )
            )
        with self.assertRaises(ValidationError):
            api.QuizCreateRequest(topic="DBMS", question_count=501)

        self.assertEqual(empty_source.exception.status_code, 422)

    def test_create_quiz_request_accepts_large_question_counts(self):
        request = api.QuizCreateRequest(topic="Physics", question_count=200)

        self.assertEqual(request.question_count, 200)

    def test_create_quiz_reports_ai_unavailable_safely(self):
        with patch.object(
            api.backend,
            "generate_quiz",
            side_effect=ai.QuizGenerationError("private provider details"),
        ):
            with self.assertRaises(HTTPException) as error:
                api.create_quiz(
                    api.QuizCreateRequest(topic="DBMS", question_count=10)
                )

        self.assertEqual(error.exception.status_code, 503)
        self.assertNotIn("private provider details", error.exception.detail)

    def test_get_quiz_returns_questions_without_answer_key(self):
        question = sample_question()
        stored_question = db.StoredQuestion(
            question_id=41,
            prompt=question.prompt,
            options=question.options,
            correct_option="A",
            explanation="Private explanation",
            topic_label="Keys",
        )

        with patch.object(
            api.backend,
            "get_quiz_questions",
            return_value=(stored_question,),
        ):
            response = api.get_quiz(12)

        self.assertEqual(response.quiz_id, 12)
        self.assertEqual(response.questions[0].options, question.options)
        self.assertFalse(hasattr(response.questions[0], "correct_option"))
        self.assertFalse(hasattr(response.questions[0], "explanation"))

    def test_get_quiz_maps_missing_quiz_to_404(self):
        with patch.object(
            api.backend,
            "get_quiz_questions",
            side_effect=db.QuizNotFoundError("Quiz was not found."),
        ):
            with self.assertRaises(HTTPException) as error:
                api.get_quiz(99999)

        self.assertEqual(error.exception.status_code, 404)

    def test_submit_results_uses_backend_score_and_returns_weak_topics(self):
        saved_result = {
            "ok": True,
            "result_id": 77,
            "correct_answers": 1,
            "total_questions": 2,
            "percentage": 50.0,
            "weak_topics": [{"topic": "Keys", "missed_count": 1}],
        }
        request = api.QuizResultRequest(
            student_label="Demo Student",
            answers=[
                api.AnswerRequest(question_id=41, selected_option="A"),
                api.AnswerRequest(question_id=42, selected_option="B"),
            ],
        )

        with patch.object(
            api.backend,
            "save_quiz_result",
            return_value=saved_result,
        ) as save_result:
            response = api.submit_quiz_result(request, 12)

        self.assertEqual(response.score, 1)
        self.assertEqual(response.percentage, 50.0)
        self.assertEqual(response.weak_topics[0].topic, "Keys")
        self.assertEqual(save_result.call_args.args[0], 12)
        self.assertEqual(save_result.call_args.kwargs["student_label"], "Demo Student")

    def test_submit_results_rejects_duplicates_and_client_supplied_score(self):
        request = api.QuizResultRequest(
            answers=[
                api.AnswerRequest(question_id=41, selected_option="A"),
                api.AnswerRequest(question_id=41, selected_option="B"),
            ]
        )
        with patch.object(
            api.backend,
            "save_quiz_result",
            return_value={
                "ok": False,
                "error": "Duplicate question IDs are not allowed.",
                "error_type": "invalid_request",
            },
        ):
            with self.assertRaises(HTTPException) as duplicate:
                api.submit_quiz_result(request, 12)

        with self.assertRaises(ValidationError):
            api.QuizResultRequest(
                score=100,
                answers=[api.AnswerRequest(question_id=41, selected_option="A")],
            )
        self.assertEqual(duplicate.exception.status_code, 422)

    def test_submit_results_maps_missing_and_database_failures_safely(self):
        request = api.QuizResultRequest(
            answers=[api.AnswerRequest(question_id=41, selected_option="A")]
        )
        with patch.object(
            api.backend,
            "save_quiz_result",
            return_value={"ok": False, "error_type": "not_found"},
        ):
            with self.assertRaises(HTTPException) as missing:
                api.submit_quiz_result(request, 99)

        with patch.object(
            api.backend,
            "save_quiz_result",
            return_value={"ok": False, "error_type": "database_error"},
        ):
            with self.assertRaises(HTTPException) as failed:
                api.submit_quiz_result(request, 12)

        self.assertEqual(missing.exception.status_code, 404)
        self.assertEqual(failed.exception.status_code, 500)
        self.assertNotIn("database_error", failed.exception.detail)


if __name__ == "__main__":
    unittest.main()
