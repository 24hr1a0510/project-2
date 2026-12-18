import json
import hashlib
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import ai
import db
from backend import generate_quiz


def make_question(number, subject="DBMS"):
    concept = " ".join(
        hashlib.sha256(f"{number}:{part}".encode()).hexdigest()
        for part in range(3)
    )
    return {
        "question": f"{subject} question {number}? Analyze {concept} study concepts.",
        "options": {
            "A": f"Answer {number} A",
            "B": f"Answer {number} B",
            "C": f"Answer {number} C",
            "D": f"Answer {number} D",
        },
        "correct_answer": "A",
        "explanation": "A is correct.",
        "topic_label": subject,
    }


def make_response(questions):
    content = json.dumps({"questions": questions})
    return SimpleNamespace(
        choices=[
            SimpleNamespace(message=SimpleNamespace(content=content))
        ]
    )


class FakeOpenAI:
    def __init__(self, response):
        self.responses = response if isinstance(response, list) else [response]
        self.chat = SimpleNamespace(
            completions=SimpleNamespace(create=self.create)
        )
        self.request = None
        self.requests = []

    def create(self, **kwargs):
        self.request = kwargs
        self.requests.append(kwargs)
        return self.responses.pop(0)


class QuizGenerationTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.temp_dir = TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.db_path = Path(self.temp_dir.name) / "test_quizforge.db"

    def test_generates_exactly_ten_dbms_questions(self):
        client = FakeOpenAI(make_response([make_question(i) for i in range(1, 11)]))
        with patch.object(ai, "OpenAI", return_value=client) as openai_client:
            quiz = generate_quiz("DBMS", "", 10, db_path=self.db_path)

        openai_client.assert_called_once_with(
            api_key="test-key",
            base_url=ai.GEMINI_BASE_URL,
        )
        self.assertEqual(quiz.question_count, 10)
        self.assertEqual(len(quiz.questions), 10)
        self.assertEqual(len(quiz.question_ids), 10)
        self.assertEqual(
            len(db.get_question_answers(quiz.quiz_id, db_path=self.db_path)),
            10,
        )
        self.assertEqual(client.request["response_format"], {"type": "json_object"})

    def test_passes_pasted_notes_and_selected_count_to_ai(self):
        client = FakeOpenAI(make_response([make_question(i) for i in range(1, 6)]))
        with patch.object(ai, "OpenAI", return_value=client):
            with patch.object(ai, "generate_questions", wraps=ai.generate_questions) as generate:
                quiz = generate_quiz(
                    "",
                    "Notes about database keys.",
                    5,
                    db_path=self.db_path,
                )

        generate.assert_called_once()
        call = generate.call_args.kwargs
        self.assertIsNone(call["topic"])
        self.assertEqual(call["notes"], "Notes about database keys.")
        self.assertEqual(call["question_count"], 5)
        self.assertTrue(call["context_chunks"])
        self.assertEqual(quiz.source_type, "notes")
        self.assertEqual(quiz.question_count, 5)

    def test_passes_selected_difficulty_to_generation_prompt(self):
        client = FakeOpenAI(make_response([make_question(1, "Java")]))
        with patch.object(ai, "OpenAI", return_value=client):
            generate_quiz(
                "Java",
                "",
                1,
                db_path=self.db_path,
                difficulty="Advanced",
            )

        self.assertIn(
            "Requested difficulty: Advanced",
            client.request["messages"][1]["content"],
        )

    def test_rejects_unknown_difficulty_before_generation(self):
        with patch.object(ai, "OpenAI") as openai_client:
            with self.assertRaisesRegex(ValueError, "Choose Beginner"):
                generate_quiz(
                    "Java",
                    "",
                    1,
                    db_path=self.db_path,
                    difficulty="Expert",
                )

        openai_client.assert_not_called()

    def test_generates_requested_counts_for_multiple_academic_subjects(self):
        cases = (
            ("Java", 5),
            ("Python", 10),
            ("DBMS", 20),
            ("Computer Networks", 5),
            ("Operating Systems", 10),
            ("Astronomy", 20),
        )

        for subject, question_count in cases:
            with self.subTest(subject=subject, question_count=question_count):
                client = FakeOpenAI(
                    make_response(
                        [
                            make_question(number, subject)
                            for number in range(1, question_count + 1)
                        ]
                    )
                )
                with patch.object(ai, "OpenAI", return_value=client):
                    quiz = generate_quiz(
                        subject,
                        "",
                        question_count,
                        db_path=self.db_path,
                    )

                self.assertEqual(len(quiz.questions), question_count)
                self.assertEqual(len(quiz.question_ids), question_count)
                for question in quiz.questions:
                    self.assertEqual(set(question.options), {"A", "B", "C", "D"})
                    self.assertEqual(len(set(question.options.values())), 4)
                    self.assertIn(question.correct_answer, {"A", "B", "C", "D"})
                self.assertIn(
                    "all academic subjects",
                    client.request["messages"][0]["content"],
                )

    def test_splits_large_requests_into_api_batches_and_combines_results(self):
        client = FakeOpenAI(
            [
                make_response(
                    [make_question(number, "Physics") for number in range(1, 21)]
                ),
                make_response(
                    [make_question(number, "Physics") for number in range(21, 26)]
                ),
            ]
        )

        with patch.object(ai, "OpenAI", return_value=client):
            questions = ai.generate_questions("Physics", None, 25)

        self.assertEqual(len(questions), 25)
        self.assertEqual(len(client.requests), 2)
        self.assertIn(
            "Create exactly 20 multiple-choice questions",
            client.requests[0]["messages"][1]["content"],
        )
        self.assertIn(
            "exactly 5 additional multiple-choice questions",
            client.requests[1]["messages"][1]["content"],
        )

    def test_saves_all_questions_for_a_large_requested_quiz(self):
        responses = [
            make_response(
                [
                    make_question(number, "Physics")
                    for number in range(start, min(start + 20, 201))
                ]
            )
            for start in range(1, 201, 20)
        ]
        client = FakeOpenAI(responses)

        with patch.object(ai, "OpenAI", return_value=client):
            quiz = generate_quiz("Physics", "", 200, db_path=self.db_path)

        self.assertEqual(quiz.question_count, 200)
        self.assertEqual(len(quiz.questions), 200)
        self.assertEqual(len(quiz.question_ids), 200)
        self.assertEqual(
            len(db.get_question_answers(quiz.quiz_id, db_path=self.db_path)),
            200,
        )
        self.assertEqual(len(client.requests), 10)

    def test_partial_generation_can_resume_without_repeating_questions(self):
        first_batch = json.dumps(
            {
                "questions": [
                    make_question(number, "Python") for number in range(1, 21)
                ]
            }
        )
        remaining_batch = json.dumps(
            {
                "questions": [
                    make_question(number, "Python") for number in range(21, 26)
                ]
            }
        )
        with patch.object(
            ai,
            "_request_completion",
            side_effect=[
                first_batch,
                ai.QuizGenerationError("Gemini is busy."),
                ai.QuizGenerationError("Gemini is busy."),
            ],
        ):
            with self.assertRaisesRegex(ai.QuizGenerationError, "Gemini is busy") as raised:
                ai.generate_questions("Python", None, 25)

        partial_questions = raised.exception.partial_questions
        self.assertEqual(len(partial_questions), 20)
        with patch.object(ai, "_request_completion", return_value=remaining_batch):
            questions = ai.generate_questions(
                "Python",
                None,
                25,
                existing_questions=partial_questions,
            )

        self.assertEqual(len(questions), 25)
        self.assertEqual(len({question.prompt for question in questions}), 25)

    def test_requests_only_missing_questions_after_a_short_response(self):
        client = FakeOpenAI(
            [
                make_response([make_question(number, "Java") for number in range(1, 4)]),
                make_response([make_question(number, "Java") for number in range(4, 6)]),
            ]
        )

        with patch.object(ai, "OpenAI", return_value=client):
            questions = ai.generate_questions("Java", None, 5)

        self.assertEqual(len(questions), 5)
        self.assertEqual(len(client.requests), 2)
        refill_prompt = client.requests[1]["messages"][1]["content"]
        self.assertIn("exactly 2 additional multiple-choice questions", refill_prompt)
        self.assertIn("Java question 1?", refill_prompt)
        self.assertIn("Java question 3?", refill_prompt)

    def test_invalid_options_in_a_refill_batch_are_regenerated_individually(self):
        invalid_question = make_question(4, "Python")
        invalid_question["options"]["D"] = invalid_question["options"]["A"]
        client = FakeOpenAI(
            [
                make_response([make_question(number, "Python") for number in range(1, 4)]),
                make_response(
                    [invalid_question, make_question(5, "Python")]
                ),
                make_response(
                    [make_question(4, "Python")]
                ),
            ]
        )

        with patch.object(ai, "OpenAI", return_value=client):
            questions = ai.generate_questions("Python", None, 5)

        self.assertEqual(len(questions), 5)
        self.assertEqual(len(client.requests), 3)
        self.assertIn(
            "exactly 1 additional multiple-choice questions",
            client.requests[2]["messages"][1]["content"],
        )
        self.assertTrue(
            all(len(set(question.options.values())) == 4 for question in questions)
        )

    def test_refills_questions_that_are_too_similar_to_existing_prompts(self):
        first_question = make_question(1, "Python")
        similar_question = make_question(2, "Python")
        similar_question["question"] = make_question(1, "Python")["question"].replace(
            "question 1?", "question 2?"
        )
        client = FakeOpenAI(
            [
                make_response([first_question, similar_question]),
                make_response([make_question(2, "Python")]),
            ]
        )

        with patch.object(ai, "OpenAI", return_value=client):
            questions = ai.generate_questions("Python", None, 2)

        self.assertEqual(len(questions), 2)
        self.assertEqual(len(client.requests), 2)
        self.assertIn("Python question 1?", client.requests[1]["messages"][1]["content"])
        self.assertFalse(
            ai._questions_are_similar(questions[0].prompt, questions[1].prompt)
        )

    def test_generation_avoids_prompts_from_prior_attempts(self):
        prior_question = ai._parse_question(make_question(1, "Python"), 1)
        db.save_quiz(
            "Python",
            "topic",
            (prior_question,),
            db_path=self.db_path,
        )
        client = FakeOpenAI(
            [
                make_response([make_question(1, "Python")]),
                make_response([make_question(2, "Python")]),
            ]
        )

        with patch.object(ai, "OpenAI", return_value=client):
            quiz = generate_quiz("Python", "", 1, db_path=self.db_path)

        self.assertEqual(quiz.questions[0].prompt, make_question(2, "Python")["question"])
        self.assertIn(
            "Python question 1?",
            client.requests[0]["messages"][1]["content"],
        )

    def test_incomplete_generation_fails_without_saving_a_partial_quiz(self):
        client = FakeOpenAI(
            [
                make_response([make_question(1, "Python")]),
                make_response([make_question(2, "Python")]),
                make_response([make_question(3, "Python")]),
                make_response([make_question(4, "Python")]),
            ]
        )

        with patch.object(ai, "OpenAI", return_value=client):
            with patch.object(db, "save_quiz") as save_quiz:
                with self.assertRaisesRegex(
                    ai.QuizGenerationError,
                    "only 4 of 5 valid questions",
                ) as raised:
                    generate_quiz(
                        "Python",
                        "",
                        5,
                        db_path=self.db_path,
                    )

        self.assertEqual(len(client.requests), 4)
        self.assertEqual(len(raised.exception.partial_questions), 4)
        save_quiz.assert_not_called()
        self.assertFalse(self.db_path.exists())

    def test_rejects_wrong_question_count(self):
        with self.assertRaisesRegex(ai.QuizGenerationError, "exactly 2 questions"):
            ai._parse_questions(json.dumps({"questions": [make_question(1)]}), 2)

    def test_rejects_duplicate_options(self):
        question = make_question(1)
        question["options"]["D"] = question["options"]["A"]

        with self.assertRaisesRegex(ai.QuizGenerationError, "four distinct options"):
            ai._parse_questions(json.dumps({"questions": [question]}), 1)

    def test_rejects_a_missing_option_in_question_two(self):
        question = make_question(2)
        question["options"].pop("D")

        with self.assertRaisesRegex(
            ai.QuizGenerationError,
            "Question 2 must have options A, B, C, and D",
        ):
            ai._parse_questions(
                json.dumps({"questions": [make_question(1), question]}),
                2,
            )

    def test_rejects_duplicate_options_in_question_one_two_and_every_later_question(self):
        question_count = 5
        for invalid_position in range(question_count):
            with self.subTest(question=invalid_position + 1):
                questions = [
                    make_question(number)
                    for number in range(1, question_count + 1)
                ]
                questions[invalid_position]["options"]["D"] = (
                    questions[invalid_position]["options"]["A"]
                )

                with self.assertRaisesRegex(
                    ai.QuizGenerationError,
                    f"Question {invalid_position + 1} must have four distinct options",
                ):
                    ai._parse_questions(
                        json.dumps({"questions": questions}),
                        question_count,
                    )

    def test_rejects_duplicates_that_only_differ_by_case_or_punctuation(self):
        question = make_question(2)
        question["options"]["B"] = question["options"]["A"].lower() + "."

        with self.assertRaisesRegex(
            ai.QuizGenerationError,
            "Question 2 must have four distinct options",
        ):
            ai._parse_questions(
                json.dumps({"questions": [make_question(1), question]}),
                2,
            )

    def test_regenerates_the_quiz_when_question_two_has_duplicate_options(self):
        invalid_questions = [make_question(1), make_question(2)]
        invalid_questions[1]["options"]["D"] = invalid_questions[1]["options"]["A"]
        valid_questions = [make_question(2)]
        client = FakeOpenAI(
            [
                make_response(invalid_questions),
                make_response(valid_questions),
            ]
        )

        with patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}):
            with patch.object(ai, "load_dotenv"):
                with patch.object(ai, "OpenAI", return_value=client):
                    questions = ai.generate_questions("DBMS", None, 2)

        self.assertEqual(len(questions), 2)
        self.assertEqual(len(client.requests), 2)
        self.assertIn(
            "exactly 1 additional multiple-choice questions",
            client.requests[1]["messages"][1]["content"],
        )

    def test_persistently_invalid_second_question_is_not_saved(self):
        invalid_questions = [make_question(1), make_question(2)]
        invalid_questions[1]["options"]["D"] = invalid_questions[1]["options"]["A"]
        invalid_response = make_response(invalid_questions)
        client = FakeOpenAI(
            [
                invalid_response,
                make_response([invalid_questions[1]]),
                make_response([invalid_questions[1]]),
                make_response([invalid_questions[1]]),
            ]
        )

        with patch.object(ai, "load_dotenv"):
            with patch.object(ai, "OpenAI", return_value=client):
                with patch.object(db, "save_quiz") as save_quiz:
                    with self.assertRaisesRegex(
                        ai.QuizGenerationError,
                        "only 1 of 2 valid questions",
                    ):
                        generate_quiz(
                            "DBMS",
                            "",
                            2,
                            db_path=self.db_path,
                        )

        self.assertEqual(len(client.requests), 4)
        save_quiz.assert_not_called()
        self.assertFalse(self.db_path.exists())

    def test_rejects_missing_correct_answer(self):
        question = make_question(1)
        question["correct_answer"] = ""

        with self.assertRaisesRegex(ai.QuizGenerationError, "valid correct answer"):
            ai._parse_questions(json.dumps({"questions": [question]}), 1)

    def test_rejects_malformed_question(self):
        question = make_question(1)
        question["question"] = "   "

        with self.assertRaisesRegex(ai.QuizGenerationError, "missing its prompt"):
            ai._parse_questions(json.dumps({"questions": [question]}), 1)

    def test_rejects_missing_explanation_and_topic_label(self):
        for field in ("explanation", "topic_label"):
            question = make_question(1)
            question[field] = ""
            with self.subTest(field=field):
                with self.assertRaises(ai.QuizGenerationError):
                    ai._parse_questions(json.dumps({"questions": [question]}), 1)

    def test_reports_missing_api_key_clearly(self):
        with patch.dict(os.environ, {}, clear=True):
            with patch.object(ai, "load_dotenv"):
                with self.assertRaisesRegex(ai.QuizGenerationError, "Configure GEMINI_API_KEY"):
                    ai.generate_questions("DBMS", None, 10)


if __name__ == "__main__":
    unittest.main()
