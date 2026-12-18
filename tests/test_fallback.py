import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import ai
import backend
from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AuthenticationError,
    RateLimitError,
)


def valid_ai_response():
    question = {
        "question": "What does a primary key identify?",
        "options": {
            "A": "One row",
            "B": "A table",
            "C": "A query",
            "D": "A database",
        },
        "correct_answer": "A",
        "explanation": "A primary key identifies one row.",
        "topic_label": "Keys",
    }
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(
                    content=json.dumps({"questions": [question]})
                )
            )
        ]
    )


class FakeOpenAI:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.request = None
        self.chat = SimpleNamespace(
            completions=SimpleNamespace(create=self.create)
        )

    def create(self, **kwargs):
        self.request = kwargs
        if self.error is not None:
            raise self.error
        return self.response


class AIFallbackTests(unittest.TestCase):
    def test_missing_key_explains_configuration_and_does_not_call_gemini(self):
        with patch.dict(os.environ, {}, clear=True):
            with patch.object(ai, "load_dotenv"):
                with patch.object(ai, "OpenAI") as openai_client:
                    with self.assertRaises(ai.QuizGenerationError) as error:
                        ai.generate_questions("DBMS", None, 1)

        message = str(error.exception)
        self.assertIn("AI features are unavailable", message)
        self.assertIn("local .env file or deployment secrets", message)
        openai_client.assert_not_called()

    def test_provider_failures_are_safe_and_recommend_retry(self):
        request = httpx.Request("POST", "https://example.test/chat")
        unauthorized = httpx.Response(401, request=request)
        rate_limited = httpx.Response(429, request=request)
        server_error = httpx.Response(500, request=request)
        failures = [
            (
                AuthenticationError(
                    "provider-secret",
                    response=unauthorized,
                    body={"detail": "provider-secret"},
                ),
                "rejected the API key",
            ),
            (
                APIConnectionError(message="provider-secret", request=request),
                "check the connection and try again",
            ),
            (
                APITimeoutError(request=request),
                "restore the service or connection and try again",
            ),
            (
                RateLimitError(
                    "provider-secret",
                    response=rate_limited,
                    body={"detail": "provider-secret"},
                ),
                "please try again later",
            ),
            (
                APIStatusError(
                    "provider-secret",
                    response=server_error,
                    body={"detail": "provider-secret"},
                ),
                "temporarily unavailable",
            ),
        ]

        for provider_error, expected_message in failures:
            with self.subTest(error=type(provider_error).__name__):
                client = FakeOpenAI(error=provider_error)
                with patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}):
                    with patch.object(ai, "load_dotenv"):
                        with patch.object(ai, "OpenAI", return_value=client):
                            with self.assertRaises(ai.QuizGenerationError) as error:
                                ai.generate_questions("DBMS", None, 1)

                message = str(error.exception)
                self.assertIn(expected_message, message)
                self.assertNotIn("provider-secret", message)

    def test_malformed_ai_response_fails_without_fabricating_questions(self):
        client = FakeOpenAI(
            response=SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(content="not valid JSON")
                    )
                ]
            )
        )
        with patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}):
            with patch.object(ai, "load_dotenv"):
                with patch.object(ai, "OpenAI", return_value=client):
                    with self.assertRaisesRegex(
                        ai.QuizGenerationError,
                        "invalid JSON",
                    ):
                        ai.generate_questions("DBMS", None, 1)

    def test_ai_failure_does_not_save_a_partial_quiz(self):
        with TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "quizforge.db"
            with patch.object(
                ai,
                "generate_questions",
                side_effect=ai.QuizGenerationError(
                    "AI features are unavailable."
                ),
            ):
                with patch.object(backend.db, "save_quiz") as save_quiz:
                    with self.assertRaises(ai.QuizGenerationError):
                        backend.generate_quiz(
                            "DBMS",
                            "",
                            1,
                            db_path=db_path,
                        )

            save_quiz.assert_not_called()
            self.assertFalse(db_path.exists())

    def test_configured_key_can_generate_a_valid_quiz(self):
        client = FakeOpenAI(response=valid_ai_response())
        with patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}):
            with patch.object(ai, "load_dotenv"):
                with patch.object(ai, "OpenAI", return_value=client) as factory:
                    questions = ai.generate_questions("DBMS", None, 1)

        factory.assert_called_once_with(
            api_key="test-key",
            base_url=ai.GEMINI_BASE_URL,
        )
        self.assertEqual(len(questions), 1)
        self.assertEqual(questions[0].correct_answer, "A")


if __name__ == "__main__":
    unittest.main()
