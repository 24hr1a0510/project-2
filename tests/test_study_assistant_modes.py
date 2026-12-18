import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import ai
import backend


class FakeOpenAI:
    def __init__(self, content):
        self.request = None
        self.response = SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content=content)
                )
            ]
        )
        self.chat = SimpleNamespace(
            completions=SimpleNamespace(create=self.create)
        )

    def create(self, **kwargs):
        self.request = kwargs
        return self.response


class StudyAssistantModeTests(unittest.TestCase):
    def test_general_mode_covers_the_requested_academic_subjects(self):
        subjects = (
            "Java",
            "Python",
            "DBMS",
            "Operating Systems",
            "Computer Networks",
            "Mathematics",
        )
        for subject in subjects:
            with self.subTest(subject=subject):
                client = FakeOpenAI(
                    f"Here is a beginner-friendly explanation of {subject}."
                )
                with patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}):
                    with patch.object(ai, "load_dotenv"):
                        with patch.object(ai, "OpenAI", return_value=client):
                            with patch.object(
                                backend,
                                "retrieve_relevant_chunks",
                                side_effect=AssertionError(
                                    "General mode must not depend on local documents."
                                ),
                            ):
                                result = backend.answer_study_question(
                                    "Explain an important concept.",
                                    answer_mode="general",
                                    subject=subject,
                                )

                self.assertIn(subject, client.request["messages"][1]["content"])
                self.assertIn(
                    "all academic subjects",
                    client.request["messages"][0]["content"],
                )
                self.assertEqual(result.source_titles, ())
                self.assertIsNone(result.general_answer)

    def test_notes_mode_uses_pasted_notes_and_keeps_source_names(self):
        content = json.dumps(
            {
                "supported_by_context": True,
                "answer": "The notes describe how a Python list stores ordered items.",
            }
        )
        client = FakeOpenAI(content)
        notes = "A Python list stores ordered items and supports indexing."
        with TemporaryDirectory() as temp_dir:
            with patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}):
                with patch.object(ai, "load_dotenv"):
                    with patch.object(ai, "OpenAI", return_value=client):
                        result = backend.answer_study_question(
                            "How does a Python list store items?",
                            pasted_notes=notes,
                            documents_dir=Path(temp_dir),
                            answer_mode="notes",
                            subject="Python",
                        )

        self.assertTrue(result.notes_sufficient)
        self.assertEqual(result.answer, json.loads(content)["answer"])
        self.assertEqual(result.source_titles, ("Pasted study notes",))
        self.assertIsNone(result.general_answer)
        self.assertIn(notes, client.request["messages"][1]["content"])
        self.assertEqual(
            client.request["response_format"],
            {"type": "json_object"},
        )

    def test_notes_mode_can_optionally_add_a_separate_general_answer(self):
        client = FakeOpenAI("A general explanation from Gemini.")
        with TemporaryDirectory() as temp_dir:
            with patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}):
                with patch.object(ai, "load_dotenv"):
                    with patch.object(ai, "OpenAI", return_value=client):
                        result = backend.answer_study_question(
                            "Explain eigenvalues.",
                            documents_dir=Path(temp_dir),
                            answer_mode="notes",
                            subject="Mathematics",
                            include_general_fallback=True,
                        )

        self.assertFalse(result.notes_sufficient)
        self.assertIn("do not contain enough information", result.answer)
        self.assertEqual(
            result.general_answer,
            "A general explanation from Gemini.",
        )
        self.assertEqual(result.source_titles, ())
        self.assertIn("Subject: Mathematics", client.request["messages"][1]["content"])

    def test_notes_mode_does_not_fall_back_to_general_by_default(self):
        with TemporaryDirectory() as temp_dir:
            with patch.object(
                backend.ai,
                "answer_general_study_question",
                side_effect=AssertionError("Fallback is off by default."),
            ):
                result = backend.answer_study_question(
                    "Explain eigenvalues.",
                    documents_dir=Path(temp_dir),
                    answer_mode="notes",
                    subject="Mathematics",
                )

        self.assertFalse(result.notes_sufficient)
        self.assertIsNone(result.general_answer)
        self.assertEqual(result.source_titles, ())

    def test_invalid_notes_response_is_rejected(self):
        client = FakeOpenAI(
            json.dumps(
                {
                    "supported_by_context": "yes",
                    "answer": "Unsupported response shape.",
                }
            )
        )
        context = (
            ai.RetrievedChunk(
                source_title="Study Notes",
                chunk_order=1,
                text="A local study excerpt.",
                score=1,
            ),
        )
        with patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}):
            with patch.object(ai, "load_dotenv"):
                with patch.object(ai, "OpenAI", return_value=client):
                    with self.assertRaisesRegex(
                        ai.QuizGenerationError,
                        "invalid notes-based answer",
                    ):
                        ai.answer_study_question_with_context(
                            "What do these notes say?",
                            context,
                        )


if __name__ == "__main__":
    unittest.main()
