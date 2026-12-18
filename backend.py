from dataclasses import dataclass
from pathlib import Path
import re
from typing import Literal

import ai
import db


DOCUMENTS_DIR = Path(__file__).parent / "documents"
CHUNK_WORDS = 500
CHUNK_OVERLAP_WORDS = 50
TOP_CONTEXT_CHUNKS = 3
QUESTION_TIME_LIMIT_SECONDS = db.QUESTION_TIME_LIMIT_SECONDS
STOPWORDS = frozenset(
    {
        "a", "an", "and", "are", "as", "at", "be", "been", "but", "by",
        "for", "from", "had", "has", "have", "he", "her", "hers", "him",
        "his", "i", "in", "into", "is", "it", "its", "me", "my", "of",
        "on", "or", "our", "ours", "she", "that", "the", "their", "them",
        "they", "this", "those", "to", "us", "was", "we", "were", "what",
        "when", "where", "which", "who", "will", "with", "you", "your",
    }
)


@dataclass(frozen=True)
class QuizInput:
    source_type: Literal["topic", "notes"]
    source_text: str
    topic: str | None
    notes: str | None
    question_count: int


@dataclass(frozen=True)
class GeneratedQuiz:
    quiz_id: int
    source_type: Literal["topic", "notes"]
    title: str
    question_count: int
    question_ids: tuple[int, ...]
    questions: tuple[ai.QuizQuestion, ...]


@dataclass(frozen=True)
class SharedQuizQuestion:
    question_id: int
    prompt: str
    options: dict[str, str]
    topic_label: str


@dataclass(frozen=True)
class SharedQuiz:
    quiz_id: int
    title: str
    questions: tuple[SharedQuizQuestion, ...]


@dataclass(frozen=True)
class SharedQuizSubmission:
    result_id: int


@dataclass(frozen=True)
class GradedAnswer:
    question_id: int
    prompt: str
    selected_option: str | None
    selected_text: str | None
    correct_option: str
    correct_text: str
    is_correct: bool
    explanation: str
    topic_label: str
    is_answered: bool = True


@dataclass(frozen=True)
class WeakTopic:
    topic_label: str
    missed_count: int
    missed_questions: tuple[str, ...]


@dataclass(frozen=True)
class QuizGradingResult:
    quiz_id: int
    result_id: int
    correct_answers: int
    total_questions: int
    percentage: float
    answers: tuple[GradedAnswer, ...]
    weak_topics: tuple[WeakTopic, ...]
    unanswered_questions: int = 0
    time_taken_seconds: int = 0


@dataclass(frozen=True)
class QuizHistoryEntry:
    result_id: int
    topic: str
    score: int
    total_questions: int
    percentage: float
    created_at: str


@dataclass(frozen=True)
class StudyAnswer:
    answer: str
    source_titles: tuple[str, ...]
    notes_sufficient: bool | None = None
    general_answer: str | None = None


def tokenize_words(text: str) -> tuple[str, ...]:
    words = re.findall(r"\b\w+\b", text.lower())
    return tuple(word for word in words if word not in STOPWORDS)


def chunk_text(
    text: str,
    chunk_words: int = CHUNK_WORDS,
    overlap_words: int = CHUNK_OVERLAP_WORDS,
) -> tuple[str, ...]:
    if chunk_words <= 0 or overlap_words < 0 or overlap_words >= chunk_words:
        raise ValueError("Chunk size must be positive and overlap smaller than the chunk.")

    words = text.split()
    chunks = []
    start = 0
    while start < len(words):
        end = min(start + chunk_words, len(words))
        chunks.append(" ".join(words[start:end]))
        if end == len(words):
            break
        start = end - overlap_words
    return tuple(chunks)


def _document_title(path: Path, text: str) -> str:
    for line in text.splitlines():
        title_line = line.strip()
        if title_line:
            if title_line.startswith("#"):
                return title_line.lstrip("#").strip()
            return path.stem.replace("_", " ").title()
    return path.stem.replace("_", " ").title()


def _document_chunks(title: str, text: str) -> tuple[ai.RetrievedChunk, ...]:
    return tuple(
        ai.RetrievedChunk(
            source_title=title,
            chunk_order=chunk_order,
            text=chunk,
            score=0,
        )
        for chunk_order, chunk in enumerate(chunk_text(text), start=1)
    )


def retrieve_relevant_chunks(
    query: str,
    pasted_notes: str | None = None,
    documents_dir: str | Path = DOCUMENTS_DIR,
) -> tuple[ai.RetrievedChunk, ...]:
    candidates = []
    directory = Path(documents_dir)
    if directory.exists():
        for path in sorted(directory.glob("*.txt")):
            try:
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeError) as error:
                raise ValueError(
                    f"Could not read study document {path.name}."
                ) from error
            candidates.extend(
                _document_chunks(_document_title(path, text), text)
            )

    notes_text = pasted_notes.strip() if pasted_notes else ""
    if notes_text:
        candidates.extend(_document_chunks("Pasted study notes", notes_text))

    query_terms = set(tokenize_words(query))
    if not query_terms:
        return ()

    scored_chunks = []
    for order, chunk in enumerate(candidates):
        chunk_terms = set(tokenize_words(chunk.text))
        score = len(query_terms.intersection(chunk_terms))
        if score > 0:
            scored_chunks.append(
                (
                    score,
                    order,
                    ai.RetrievedChunk(
                        source_title=chunk.source_title,
                        chunk_order=chunk.chunk_order,
                        text=chunk.text,
                        score=score,
                    ),
                )
            )

    scored_chunks.sort(key=lambda result: (-result[0], result[1]))
    return tuple(
        result[2]
        for result in scored_chunks[:TOP_CONTEXT_CHUNKS]
    )


def prepare_quiz_input(
    topic: str,
    notes: str,
    question_count: int = 10,
) -> QuizInput:
    """Validate quiz input and identify its primary source and question count."""
    topic_text = topic.strip()
    notes_text = notes.strip()

    if not topic_text and not notes_text:
        raise ValueError("Enter a topic or paste study notes to continue.")

    if (
        isinstance(question_count, bool)
        or not isinstance(question_count, int)
        or not 1 <= question_count <= ai.MAX_QUIZ_QUESTION_COUNT
    ):
        raise ValueError(
            "Choose a question count between 1 and "
            f"{ai.MAX_QUIZ_QUESTION_COUNT}."
        )

    if notes_text:
        return QuizInput(
            source_type="notes",
            source_text=notes_text,
            topic=topic_text or None,
            notes=notes_text,
            question_count=question_count,
        )

    return QuizInput(
        source_type="topic",
        source_text=topic_text,
        topic=topic_text,
        notes=None,
        question_count=question_count,
    )


def generate_quiz(
    topic: str,
    notes: str,
    question_count: int = 10,
    db_path: str | Path = db.DEFAULT_DB_PATH,
    review_required: bool = False,
    difficulty: str | None = None,
    existing_questions: tuple[ai.QuizQuestion, ...] = (),
) -> GeneratedQuiz:
    if difficulty is not None and difficulty not in ai.QUIZ_DIFFICULTY_LEVELS:
        raise ValueError(
            "Choose Beginner, Intermediate, or Advanced difficulty."
        )

    quiz_input = prepare_quiz_input(topic, notes, question_count)
    retrieval_query = quiz_input.topic or quiz_input.source_text
    context_chunks = retrieve_relevant_chunks(
        retrieval_query,
        pasted_notes=quiz_input.notes,
    )
    title = quiz_input.topic or "Quiz from pasted notes"
    avoid_prompts = (
        db.get_recent_question_prompts(title, db_path=db_path)
        if quiz_input.topic
        else ()
    )
    questions = ai.generate_questions(
        topic=quiz_input.topic,
        notes=quiz_input.notes,
        question_count=quiz_input.question_count,
        context_chunks=context_chunks,
        difficulty=difficulty,
        existing_questions=existing_questions,
        avoid_prompts=avoid_prompts,
    )
    if len(questions) != quiz_input.question_count:
        raise ai.QuizGenerationError(
            f"Generated {len(questions)} of {quiz_input.question_count} "
            "requested questions.",
            partial_questions=questions,
        )
    quiz_id, question_ids = db.save_quiz(
        title,
        quiz_input.source_type,
        questions,
        db_path=db_path,
        review_required=review_required,
    )
    return GeneratedQuiz(
        quiz_id=quiz_id,
        source_type=quiz_input.source_type,
        title=title,
        question_count=len(questions),
        question_ids=question_ids,
        questions=questions,
    )


def load_generated_quiz(
    quiz_id: int,
    db_path: str | Path = db.DEFAULT_DB_PATH,
) -> GeneratedQuiz:
    metadata = db.get_quiz_metadata(quiz_id, db_path=db_path)
    if metadata is None:
        raise db.QuizNotFoundError("Quiz was not found.")

    title, source_type = metadata
    stored_questions = db.get_quiz_questions(quiz_id, db_path=db_path)
    questions = tuple(
        ai.QuizQuestion(
            prompt=question.prompt,
            options=question.options,
            correct_answer=question.correct_option,
            explanation=question.explanation,
            topic_label=question.topic_label,
        )
        for question in stored_questions
    )
    return GeneratedQuiz(
        quiz_id=quiz_id,
        source_type="topic" if source_type == "topic" else "notes",
        title=title,
        question_count=len(questions),
        question_ids=tuple(question.question_id for question in stored_questions),
        questions=questions,
    )


def submit_quiz(
    quiz_id: int,
    answers: dict[int, str],
    db_path: str | Path = db.DEFAULT_DB_PATH,
    student_label: str | None = None,
    *,
    allow_unanswered: bool = False,
    time_taken_seconds: int = 0,
    attempt_id: str | None = None,
    owner_username: str | None = None,
) -> QuizGradingResult:
    if isinstance(quiz_id, bool) or not isinstance(quiz_id, int):
        raise ValueError("The quiz ID is invalid.")

    normalized_answers = _normalize_answers(answers)

    questions = db.get_quiz_questions(quiz_id, db_path=db_path)
    expected_ids = {question.question_id for question in questions}
    if not expected_ids:
        raise ValueError("This quiz has no questions to grade.")

    if (
        (not allow_unanswered and set(normalized_answers) != expected_ids)
        or not set(normalized_answers).issubset(expected_ids)
    ):
        raise ValueError("Please answer every question before submitting.")

    graded_answers = []
    weak_questions: dict[str, list[str]] = {}
    for question in questions:
        selected_option = normalized_answers.get(question.question_id)
        is_answered = selected_option is not None
        is_correct = is_answered and selected_option == question.correct_option
        graded_answers.append(
            GradedAnswer(
                question_id=question.question_id,
                prompt=question.prompt,
                selected_option=selected_option,
                selected_text=(
                    question.options[selected_option]
                    if selected_option is not None
                    else None
                ),
                correct_option=question.correct_option,
                correct_text=question.options[question.correct_option],
                is_correct=is_correct,
                explanation=question.explanation,
                topic_label=question.topic_label,
                is_answered=is_answered,
            )
        )
        if not is_correct:
            weak_questions.setdefault(question.topic_label, []).append(question.prompt)

    correct_answers = sum(answer.is_correct for answer in graded_answers)
    total_questions = len(questions)
    weak_topics = tuple(
        WeakTopic(
            topic_label=topic_label,
            missed_count=len(missed_questions),
            missed_questions=tuple(missed_questions),
        )
        for topic_label, missed_questions in weak_questions.items()
    )
    save_response = save_quiz_result(
        quiz_id,
        normalized_answers,
        student_label=student_label,
        db_path=db_path,
        allow_unanswered=allow_unanswered,
        time_taken_seconds=time_taken_seconds,
        attempt_id=attempt_id,
        owner_username=owner_username,
    )
    if not save_response["ok"]:
        raise ValueError(str(save_response["error"]))
    result_id = int(save_response["result_id"])

    return QuizGradingResult(
        quiz_id=quiz_id,
        result_id=result_id,
        correct_answers=correct_answers,
        total_questions=total_questions,
        percentage=(correct_answers / total_questions) * 100,
        answers=tuple(graded_answers),
        weak_topics=weak_topics,
        unanswered_questions=total_questions - len(normalized_answers),
        time_taken_seconds=time_taken_seconds,
    )


def get_quiz_review_state(
    quiz_id: int,
    db_path: str | Path = db.DEFAULT_DB_PATH,
) -> db.QuizShareState:
    return db.get_quiz_share_state(quiz_id, db_path=db_path)


def approve_quiz(
    quiz_id: int,
    db_path: str | Path = db.DEFAULT_DB_PATH,
) -> str:
    return db.approve_quiz(quiz_id, db_path=db_path)


def reject_quiz(
    quiz_id: int,
    db_path: str | Path = db.DEFAULT_DB_PATH,
) -> None:
    db.reject_quiz(quiz_id, db_path=db_path)


def get_shared_quiz(
    token: str,
    db_path: str | Path = db.DEFAULT_DB_PATH,
) -> SharedQuiz:
    quiz_id = db.get_approved_quiz_id(token, db_path=db_path)
    title = db.get_quiz_title(quiz_id, db_path=db_path)
    stored_questions = db.get_quiz_questions(quiz_id, db_path=db_path)
    return SharedQuiz(
        quiz_id=quiz_id,
        title=title,
        questions=tuple(
            SharedQuizQuestion(
                question_id=question.question_id,
                prompt=question.prompt,
                options=question.options,
                topic_label=question.topic_label,
            )
            for question in stored_questions
        ),
    )


def submit_shared_quiz(
    token: str,
    answers: dict[int, str],
    student_label: str | None = None,
    db_path: str | Path = db.DEFAULT_DB_PATH,
    *,
    allow_unanswered: bool = False,
    time_taken_seconds: int = 0,
    attempt_id: str | None = None,
    owner_username: str | None = None,
) -> SharedQuizSubmission:
    quiz_id = db.get_approved_quiz_id(token, db_path=db_path)
    result = submit_quiz(
        quiz_id,
        answers,
        db_path=db_path,
        student_label=student_label,
        allow_unanswered=allow_unanswered,
        time_taken_seconds=time_taken_seconds,
        attempt_id=attempt_id,
        owner_username=owner_username,
    )
    return SharedQuizSubmission(result_id=result.result_id)


def get_quiz_questions(
    quiz_id: int,
    db_path: str | Path = db.DEFAULT_DB_PATH,
) -> tuple[db.StoredQuestion, ...]:
    if isinstance(quiz_id, bool) or not isinstance(quiz_id, int) or quiz_id <= 0:
        raise ValueError("The quiz ID is invalid.")
    return db.get_quiz_questions(quiz_id, db_path=db_path)


def _normalize_answers(answers: object) -> dict[int, str]:
    if isinstance(answers, dict):
        answer_items = list(answers.items())
    elif isinstance(answers, list):
        answer_items = []
        seen_question_ids = set()
        for answer in answers:
            if (
                not isinstance(answer, dict)
                or set(answer) != {"question_id", "selected_option"}
            ):
                raise ValueError("Each answer must include a question ID and option.")
            question_id = answer["question_id"]
            if (
                isinstance(question_id, bool)
                or not isinstance(question_id, int)
                or question_id <= 0
            ):
                raise ValueError("The submitted question IDs are invalid.")
            if question_id in seen_question_ids:
                raise ValueError("Duplicate question IDs are not allowed.")
            seen_question_ids.add(question_id)
            answer_items.append((question_id, answer["selected_option"]))
    else:
        raise ValueError("Submit one answer for every question.")

    normalized = {}
    for question_id, selected_option in answer_items:
        if (
            isinstance(question_id, bool)
            or not isinstance(question_id, int)
            or question_id <= 0
        ):
            raise ValueError("The submitted question IDs are invalid.")
        if question_id in normalized:
            raise ValueError("Duplicate question IDs are not allowed.")
        if (
            not isinstance(selected_option, str)
            or selected_option not in {"A", "B", "C", "D"}
        ):
            raise ValueError("Choose one of the four options for every question.")
        normalized[question_id] = selected_option
    return normalized


def save_quiz_result(
    quiz_id: int,
    answers: dict[int, str] | list[dict[str, object]],
    student_label: str | None = None,
    db_path: str | Path = db.DEFAULT_DB_PATH,
    *,
    allow_unanswered: bool = False,
    time_taken_seconds: int = 0,
    attempt_id: str | None = None,
    owner_username: str | None = None,
) -> dict[str, object]:
    try:
        if isinstance(quiz_id, bool) or not isinstance(quiz_id, int) or quiz_id <= 0:
            raise ValueError("The quiz ID is invalid.")

        normalized_answers = _normalize_answers(answers)
        questions = db.get_quiz_questions(quiz_id, db_path=db_path)
        expected_ids = {question.question_id for question in questions}
        if not expected_ids:
            raise ValueError("This quiz has no questions to save.")
        if (
            (not allow_unanswered and set(normalized_answers) != expected_ids)
            or not set(normalized_answers).issubset(expected_ids)
        ):
            raise ValueError("Please answer every question before submitting.")

        correct_answers = sum(
            normalized_answers.get(question.question_id) == question.correct_option
            for question in questions
        )
        total_questions = len(questions)
        percentage = (correct_answers / total_questions) * 100
        weak_topics: dict[str, int] = {}
        for question in questions:
            if normalized_answers.get(question.question_id) != question.correct_option:
                weak_topics[question.topic_label] = (
                    weak_topics.get(question.topic_label, 0) + 1
                )

        result_id = db.save_quiz_result(
            quiz_id,
            normalized_answers,
            student_label=student_label,
            db_path=db_path,
            allow_unanswered=allow_unanswered,
            time_taken_seconds=time_taken_seconds,
            attempt_id=attempt_id,
            owner_username=owner_username,
        )
        return {
            "ok": True,
            "result_id": result_id,
            "correct_answers": correct_answers,
            "total_questions": total_questions,
            "percentage": percentage,
            "unanswered_questions": total_questions - len(normalized_answers),
            "time_taken_seconds": time_taken_seconds,
            "weak_topics": [
                {"topic": topic, "missed_count": count}
                for topic, count in weak_topics.items()
            ],
        }
    except db.QuizNotFoundError as error:
        return {
            "ok": False,
            "error": str(error),
            "error_type": "not_found",
        }
    except db.QuizDatabaseError:
        return {
            "ok": False,
            "error": "Could not save the quiz result.",
            "error_type": "database_error",
        }
    except ValueError as error:
        return {
            "ok": False,
            "error": str(error),
            "error_type": "invalid_request",
        }


def get_quiz_history(
    db_path: str | Path = db.DEFAULT_DB_PATH,
    *,
    owner_username: str | None = None,
) -> tuple[QuizHistoryEntry, ...]:
    results = db.get_quiz_results(
        db_path=db_path,
        owner_username=owner_username,
    )
    return tuple(
        QuizHistoryEntry(
            result_id=result.result_id,
            topic=result.topic,
            score=result.score,
            total_questions=result.total_questions,
            percentage=result.percentage,
            created_at=result.created_at,
        )
        for result in results
    )


def answer_study_question(
    question: str,
    pasted_notes: str | None = None,
    documents_dir: str | Path = DOCUMENTS_DIR,
    answer_mode: Literal["general", "notes"] | None = None,
    subject: str | None = None,
    include_general_fallback: bool = False,
) -> StudyAnswer:
    question_text = question.strip()
    if not question_text:
        raise ValueError("Enter a study question.")

    if answer_mode not in {None, "general", "notes"}:
        raise ValueError("Choose General AI Answer or Answer Using Study Notes.")
    if not isinstance(include_general_fallback, bool):
        raise ValueError("The general-answer option must be enabled or disabled.")

    if answer_mode == "general":
        answer = ai.answer_general_study_question(
            question_text,
            subject=subject,
        )
        return StudyAnswer(answer=answer, source_titles=())

    context_chunks = retrieve_relevant_chunks(
        f"{subject or ''} {question_text}".strip(),
        pasted_notes=pasted_notes,
        documents_dir=documents_dir,
    )

    if answer_mode == "notes":
        context_answer = ai.answer_study_question_with_context(
            question_text,
            context_chunks,
            subject=subject,
        )
        source_titles = tuple(
            dict.fromkeys(chunk.source_title for chunk in context_chunks)
        )
        general_answer = None
        if not context_answer.supported_by_context and include_general_fallback:
            general_answer = ai.answer_general_study_question(
                question_text,
                subject=subject,
            )
        return StudyAnswer(
            answer=context_answer.answer,
            source_titles=source_titles,
            notes_sufficient=context_answer.supported_by_context,
            general_answer=general_answer,
        )

    answer = ai.answer_study_question(question_text, context_chunks)
    source_titles = tuple(
        dict.fromkeys(chunk.source_title for chunk in context_chunks)
    )
    return StudyAnswer(answer=answer, source_titles=source_titles)
