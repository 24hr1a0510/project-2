from typing import Literal

from fastapi import FastAPI, HTTPException, Path
from pydantic import BaseModel, Field, conint

import ai
import backend
import db


class APIRequest(BaseModel):
    class Config:
        extra = "forbid"


class QuizCreateRequest(APIRequest):
    topic: str | None = None
    question_count: conint(
        strict=True,
        ge=1,
        le=ai.MAX_QUIZ_QUESTION_COUNT,
    ) = 10
    notes: str | None = None


class AnswerRequest(APIRequest):
    question_id: conint(strict=True, gt=0)
    selected_option: Literal["A", "B", "C", "D"]


class QuizResultRequest(APIRequest):
    student_label: str | None = Field(default=None, max_length=80)
    answers: list[AnswerRequest]


class PublicQuestion(BaseModel):
    question_id: int
    question: str
    options: dict[str, str]
    topic: str


class CreatedQuizResponse(BaseModel):
    quiz_id: int
    topic: str
    questions: list[PublicQuestion]


class QuizResponse(BaseModel):
    quiz_id: int
    questions: list[PublicQuestion]


class WeakTopicResponse(BaseModel):
    topic: str
    missed_count: int


class QuizResultResponse(BaseModel):
    result_id: int
    score: int
    total_questions: int
    percentage: float
    weak_topics: list[WeakTopicResponse]


app = FastAPI(title="QuizForge API", version="1.0.0")


@app.post(
    "/api/quizzes",
    response_model=CreatedQuizResponse,
    status_code=201,
    responses={
        422: {"description": "Invalid quiz request."},
        500: {"description": "Could not create the quiz."},
        503: {"description": "The AI service is unavailable."},
    },
)
def create_quiz(request: QuizCreateRequest) -> CreatedQuizResponse:
    if not (request.topic and request.topic.strip()) and not (
        request.notes and request.notes.strip()
    ):
        raise HTTPException(
            status_code=422,
            detail="Provide a non-empty topic or study notes.",
        )

    try:
        generated = backend.generate_quiz(
            topic=request.topic or "",
            notes=request.notes or "",
            question_count=request.question_count,
        )
    except ai.QuizGenerationError as error:
        raise HTTPException(
            status_code=503,
            detail="The AI service is unavailable. Please try again later.",
        ) from error
    except db.QuizDatabaseError as error:
        raise HTTPException(
            status_code=500,
            detail="Could not create the quiz.",
        ) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error

    questions = [
        PublicQuestion(
            question_id=question_id,
            question=question.prompt,
            options=question.options,
            topic=question.topic_label,
        )
        for question_id, question in zip(
            generated.question_ids,
            generated.questions,
            strict=True,
        )
    ]
    return CreatedQuizResponse(
        quiz_id=generated.quiz_id,
        topic=generated.title,
        questions=questions,
    )


@app.get(
    "/api/quizzes/{quiz_id}",
    response_model=QuizResponse,
    responses={
        404: {"description": "Quiz was not found."},
        422: {"description": "Invalid quiz ID."},
        500: {"description": "Could not load the quiz."},
    },
)
def get_quiz(
    quiz_id: int = Path(gt=0),
) -> QuizResponse:
    try:
        questions = backend.get_quiz_questions(quiz_id)
    except db.QuizNotFoundError as error:
        raise HTTPException(
            status_code=404,
            detail="Quiz was not found.",
        ) from error
    except db.QuizDatabaseError as error:
        raise HTTPException(
            status_code=500,
            detail="Could not load the quiz.",
        ) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error

    return QuizResponse(
        quiz_id=quiz_id,
        questions=[
            PublicQuestion(
                question_id=question.question_id,
                question=question.prompt,
                options=question.options,
                topic=question.topic_label,
            )
            for question in questions
        ],
    )


@app.post(
    "/api/quizzes/{quiz_id}/results",
    response_model=QuizResultResponse,
    status_code=201,
    responses={
        404: {"description": "Quiz was not found."},
        422: {"description": "Invalid or incomplete answers."},
        500: {"description": "Could not save the quiz result."},
    },
)
def submit_quiz_result(
    request: QuizResultRequest,
    quiz_id: int = Path(gt=0),
) -> QuizResultResponse:
    answers = [
        {
            "question_id": answer.question_id,
            "selected_option": answer.selected_option,
        }
        for answer in request.answers
    ]
    result = backend.save_quiz_result(
        quiz_id,
        answers,
        student_label=request.student_label,
    )
    if not result["ok"]:
        error_type = result.get("error_type")
        if error_type == "not_found":
            raise HTTPException(status_code=404, detail="Quiz was not found.")
        if error_type == "invalid_request":
            raise HTTPException(
                status_code=422,
                detail=str(result["error"]),
            )
        raise HTTPException(
            status_code=500,
            detail="Could not save the quiz result.",
        )

    return QuizResultResponse(
        result_id=int(result["result_id"]),
        score=int(result["correct_answers"]),
        total_questions=int(result["total_questions"]),
        percentage=float(result["percentage"]),
        weak_topics=[
            WeakTopicResponse(
                topic=str(topic["topic"]),
                missed_count=int(topic["missed_count"]),
            )
            for topic in result["weak_topics"]
        ],
    )
