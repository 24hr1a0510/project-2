import hmac
import hashlib
import re
import secrets
import sqlite3
import time
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from ai import QuizQuestion


DEFAULT_DB_PATH = Path(__file__).with_name("quizforge.db")
MAX_STUDENT_LABEL_LENGTH = 80


class QuizDatabaseError(Exception):
    """A safe, user-facing quiz database error."""


class QuizNotFoundError(ValueError):
    """The requested quiz does not exist in the database."""


@dataclass(frozen=True)
class StoredQuestion:
    question_id: int
    prompt: str
    options: dict[str, str]
    correct_option: str
    explanation: str
    topic_label: str


@dataclass(frozen=True)
class StoredQuizResult:
    result_id: int
    topic: str
    score: int
    total_questions: int
    percentage: float
    created_at: str


@dataclass(frozen=True)
class QuizShareState:
    status: str
    token: str | None


@dataclass(frozen=True)
class PasswordResetRequest:
    challenge_id: str
    code: str
    delivery_email: str | None


@dataclass(frozen=True)
class UserProfile:
    username: str
    gmail: str | None
    created_at: str


PASSWORD_RESET_TTL_SECONDS = 600
PASSWORD_RESET_RESEND_SECONDS = 60
PASSWORD_RESET_MAX_REQUESTS_PER_HOUR = 3
PASSWORD_RESET_MAX_ATTEMPTS = 5


def initialize_database(db_path: str | Path = DEFAULT_DB_PATH) -> None:
    try:
        with closing(sqlite3.connect(str(db_path))) as connection:
            connection.execute("PRAGMA foreign_keys = ON")
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS quizzes (
                    id INTEGER PRIMARY KEY,
                    topic TEXT NOT NULL,
                    source_type TEXT NOT NULL
                        CHECK (source_type IN ('topic', 'notes', 'documents')),
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS questions (
                    id INTEGER PRIMARY KEY,
                    quiz_id INTEGER NOT NULL
                        REFERENCES quizzes(id) ON DELETE CASCADE,
                    question_text TEXT NOT NULL,
                    option_a TEXT NOT NULL,
                    option_b TEXT NOT NULL,
                    option_c TEXT NOT NULL,
                    option_d TEXT NOT NULL,
                    correct_option TEXT NOT NULL
                        CHECK (correct_option IN ('A', 'B', 'C', 'D')),
                    explanation TEXT NOT NULL,
                    topic_label TEXT NOT NULL,
                    position INTEGER NOT NULL,
                    UNIQUE (quiz_id, position)
                );

                CREATE TABLE IF NOT EXISTS quiz_results (
                    id INTEGER PRIMARY KEY,
                    quiz_id INTEGER NOT NULL REFERENCES quizzes(id),
                    student_label TEXT,
                    score INTEGER NOT NULL CHECK (score >= 0),
                    total_questions INTEGER NOT NULL CHECK (total_questions > 0),
                    percentage REAL NOT NULL
                        CHECK (percentage >= 0 AND percentage <= 100),
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS student_answers (
                    id INTEGER PRIMARY KEY,
                    result_id INTEGER NOT NULL
                        REFERENCES quiz_results(id) ON DELETE CASCADE,
                    question_id INTEGER NOT NULL REFERENCES questions(id),
                    selected_option TEXT NOT NULL
                        CHECK (selected_option IN ('A', 'B', 'C', 'D')),
                    is_correct INTEGER NOT NULL CHECK (is_correct IN (0, 1)),
                    UNIQUE (result_id, question_id)
                );

                CREATE TABLE IF NOT EXISTS weak_topics (
                    id INTEGER PRIMARY KEY,
                    result_id INTEGER NOT NULL
                        REFERENCES quiz_results(id) ON DELETE CASCADE,
                    topic_label TEXT NOT NULL,
                    missed_count INTEGER NOT NULL CHECK (missed_count > 0),
                    UNIQUE (result_id, topic_label)
                );

                CREATE TABLE IF NOT EXISTS quiz_sharing (
                    quiz_id INTEGER PRIMARY KEY
                        REFERENCES quizzes(id) ON DELETE CASCADE,
                    status TEXT NOT NULL CHECK (
                        status IN ('not_required', 'pending', 'approved', 'rejected')
                    ),
                    share_token TEXT UNIQUE,
                    CHECK (
                        (status = 'approved' AND share_token IS NOT NULL)
                        OR (status != 'approved' AND share_token IS NULL)
                    )
                );

                CREATE TABLE IF NOT EXISTS users (
                    username TEXT PRIMARY KEY COLLATE NOCASE,
                    password_salt BLOB NOT NULL,
                    password_hash BLOB NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS password_reset_challenges (
                    challenge_id TEXT PRIMARY KEY,
                    gmail_key TEXT NOT NULL,
                    code_digest BLOB NOT NULL,
                    created_at INTEGER NOT NULL,
                    expires_at INTEGER NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    verified INTEGER NOT NULL DEFAULT 0,
                    consumed INTEGER NOT NULL DEFAULT 0
                );

                CREATE INDEX IF NOT EXISTS ix_password_reset_gmail_created
                    ON password_reset_challenges (gmail_key, created_at);
                """
            )
            user_columns = {
                row[1]
                for row in connection.execute("PRAGMA table_info(users)")
            }
            if "gmail" not in user_columns:
                connection.execute("ALTER TABLE users ADD COLUMN gmail TEXT")
            if "gmail_key" not in user_columns:
                connection.execute("ALTER TABLE users ADD COLUMN gmail_key TEXT")
            connection.execute(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS ux_users_gmail_key
                ON users (gmail_key)
                WHERE gmail_key IS NOT NULL
                """
            )
            connection.commit()
    except sqlite3.Error as error:
        raise QuizDatabaseError("Could not initialize the quiz database.") from error


def create_user(
    username: str,
    password: str,
    db_path: str | Path = DEFAULT_DB_PATH,
    gmail: str | None = None,
) -> None:
    normalized_username = username.strip()
    if not normalized_username or len(normalized_username) > 80:
        raise ValueError("Username must contain between 1 and 80 characters.")
    if len(password) < 8:
        raise ValueError("Password must contain at least 8 characters.")
    if sum(character in "0123456789" for character in password) < 5:
        raise ValueError("Password must contain at least 5 digits.")
    normalized_gmail = None
    gmail_key = None
    if gmail is not None:
        normalized_gmail, gmail_key = normalize_gmail(gmail)

    salt = secrets.token_bytes(16)
    password_hash = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=2**14,
        r=8,
        p=1,
        dklen=64,
    )
    initialize_database(db_path)

    try:
        with closing(sqlite3.connect(str(db_path))) as connection:
            with connection:
                connection.execute(
                    """
                    INSERT INTO users (
                        username, password_salt, password_hash, gmail, gmail_key
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        normalized_username,
                        salt,
                        password_hash,
                        normalized_gmail,
                        gmail_key,
                    ),
                )
    except sqlite3.IntegrityError as error:
        if "gmail_key" in str(error):
            raise ValueError("That Gmail address is already registered.") from error
        raise ValueError("An account with that username already exists.") from error
    except sqlite3.Error as error:
        raise QuizDatabaseError("Could not save the user account.") from error


def get_user_profile(
    username: str,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> UserProfile | None:
    initialize_database(db_path)
    try:
        with closing(sqlite3.connect(str(db_path))) as connection:
            row = connection.execute(
                """
                SELECT username, gmail, created_at
                FROM users
                WHERE username = ?
                """,
                (username.strip(),),
            ).fetchone()
    except sqlite3.Error as error:
        raise QuizDatabaseError("Could not retrieve account details.") from error

    if row is None:
        return None
    return UserProfile(username=row[0], gmail=row[1], created_at=row[2])


def normalize_gmail(gmail: str) -> tuple[str, str]:
    normalized = gmail.strip().lower()
    match = re.fullmatch(
        r"([a-z0-9.]+)(?:\+([a-z0-9.-]+))?@gmail\.com",
        normalized,
    )
    if not match:
        raise ValueError("Enter a valid Gmail address.")

    local_part = match.group(1)
    if (
        not any(character.isalnum() for character in local_part)
        or local_part.startswith(".")
        or local_part.endswith(".")
        or ".." in local_part
    ):
        raise ValueError("Enter a valid Gmail address.")

    canonical_local = local_part.replace(".", "")
    return normalized, f"{canonical_local}@gmail.com"


def _password_reset_digest(
    challenge_id: str,
    code: str,
    reset_secret: str,
) -> bytes:
    if len(reset_secret.encode("utf-8")) < 32:
        raise ValueError("Password recovery is not configured.")
    message = f"{challenge_id}:{code}".encode("utf-8")
    return hmac.new(reset_secret.encode("utf-8"), message, hashlib.sha256).digest()


def issue_password_reset(
    gmail: str,
    reset_secret: str,
    db_path: str | Path = DEFAULT_DB_PATH,
    now: int | None = None,
) -> PasswordResetRequest | None:
    normalized_gmail, gmail_key = normalize_gmail(gmail)
    current_time = int(time.time()) if now is None else now
    initialize_database(db_path)

    try:
        with closing(sqlite3.connect(str(db_path))) as connection:
            with connection:
                recent = connection.execute(
                    """
                    SELECT COUNT(*), MAX(created_at)
                    FROM password_reset_challenges
                    WHERE gmail_key = ? AND created_at >= ?
                    """,
                    (gmail_key, current_time - 3600),
                ).fetchone()
                if recent[0] >= PASSWORD_RESET_MAX_REQUESTS_PER_HOUR or (
                    recent[1] is not None
                    and current_time - recent[1] < PASSWORD_RESET_RESEND_SECONDS
                ):
                    return None

                user = connection.execute(
                    """
                    SELECT gmail
                    FROM users
                    WHERE gmail_key = ?
                    """,
                    (gmail_key,),
                ).fetchone()

                challenge_id = secrets.token_urlsafe(24)
                code = f"{secrets.randbelow(1_000_000):06d}"
                digest = _password_reset_digest(
                    challenge_id,
                    code,
                    reset_secret,
                )
                connection.execute(
                    """
                    UPDATE password_reset_challenges
                    SET consumed = 1
                    WHERE gmail_key = ? AND consumed = 0
                    """,
                    (gmail_key,),
                )
                connection.execute(
                    """
                    INSERT INTO password_reset_challenges (
                        challenge_id, gmail_key, code_digest, created_at, expires_at
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        challenge_id,
                        gmail_key,
                        digest,
                        current_time,
                        current_time + PASSWORD_RESET_TTL_SECONDS,
                    ),
                )
    except sqlite3.Error as error:
        raise QuizDatabaseError("Could not create the password reset request.") from error

    return PasswordResetRequest(
        challenge_id=challenge_id,
        code=code,
        delivery_email=user[0] if user else None,
    )


def verify_password_reset_code(
    challenge_id: str,
    code: str,
    reset_secret: str,
    db_path: str | Path = DEFAULT_DB_PATH,
    now: int | None = None,
) -> bool:
    current_time = int(time.time()) if now is None else now
    initialize_database(db_path)
    try:
        with closing(sqlite3.connect(str(db_path))) as connection:
            with connection:
                row = connection.execute(
                    """
                    SELECT gmail_key, code_digest, expires_at, attempts, verified,
                           consumed
                    FROM password_reset_challenges
                    WHERE challenge_id = ?
                    """,
                    (challenge_id,),
                ).fetchone()
                if (
                    row is None
                    or row[5]
                    or row[2] <= current_time
                    or row[3] >= PASSWORD_RESET_MAX_ATTEMPTS
                ):
                    if row is not None and row[2] <= current_time:
                        connection.execute(
                            """
                            UPDATE password_reset_challenges
                            SET consumed = 1
                            WHERE challenge_id = ?
                            """,
                            (challenge_id,),
                        )
                    return False
                if row[4]:
                    return False

                expected_digest = _password_reset_digest(
                    challenge_id,
                    code,
                    reset_secret,
                )
                if not secrets.compare_digest(expected_digest, row[1]):
                    next_attempt = row[3] + 1
                    connection.execute(
                        """
                        UPDATE password_reset_challenges
                        SET attempts = ?, consumed = ?
                        WHERE challenge_id = ?
                        """,
                        (
                            next_attempt,
                            int(next_attempt >= PASSWORD_RESET_MAX_ATTEMPTS),
                            challenge_id,
                        ),
                    )
                    return False

                connection.execute(
                    """
                    UPDATE password_reset_challenges
                    SET verified = 1, code_digest = ?
                    WHERE challenge_id = ?
                    """,
                    (secrets.token_bytes(32), challenge_id),
                )
                return True
    except sqlite3.Error as error:
        raise QuizDatabaseError("Could not verify the password reset code.") from error


def reset_user_password(
    challenge_id: str,
    password: str,
    reset_secret: str,
    db_path: str | Path = DEFAULT_DB_PATH,
    now: int | None = None,
) -> None:
    if len(password) < 8:
        raise ValueError("Password must contain at least 8 characters.")
    if sum(character in "0123456789" for character in password) < 5:
        raise ValueError("Password must contain at least 5 digits.")

    current_time = int(time.time()) if now is None else now
    salt = secrets.token_bytes(16)
    password_hash = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=2**14,
        r=8,
        p=1,
        dklen=64,
    )
    initialize_database(db_path)

    try:
        with closing(sqlite3.connect(str(db_path))) as connection:
            with connection:
                challenge = connection.execute(
                    """
                    SELECT gmail_key, expires_at, verified, consumed
                    FROM password_reset_challenges
                    WHERE challenge_id = ?
                    """,
                    (challenge_id,),
                ).fetchone()
                if (
                    challenge is None
                    or not challenge[2]
                    or challenge[3]
                    or challenge[1] <= current_time
                ):
                    raise ValueError(
                        "Verify a current password reset code before resetting."
                    )

                cursor = connection.execute(
                    """
                    UPDATE users
                    SET password_salt = ?, password_hash = ?
                    WHERE gmail_key = ?
                    """,
                    (salt, password_hash, challenge[0]),
                )
                if cursor.rowcount != 1:
                    raise ValueError("This password reset request is no longer valid.")

                connection.execute(
                    """
                    UPDATE password_reset_challenges
                    SET consumed = 1
                    WHERE challenge_id = ?
                    """,
                    (challenge_id,),
                )
    except sqlite3.Error as error:
        raise QuizDatabaseError("Could not reset the password.") from error


def authenticate_user(
    username: str,
    password: str,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> str:
    initialize_database(db_path)
    try:
        with closing(sqlite3.connect(str(db_path))) as connection:
            row = connection.execute(
                """
                SELECT password_salt, password_hash
                FROM users
                WHERE username = ?
                """,
                (username.strip(),),
            ).fetchone()
    except sqlite3.Error as error:
        raise QuizDatabaseError("Could not check the user account.") from error

    if row is None:
        # Keep unknown usernames close in cost to wrong-password checks.
        hashlib.scrypt(
            password.encode("utf-8"),
            salt=b"\0" * 16,
            n=2**14,
            r=8,
            p=1,
            dklen=64,
        )
        return "invalid_credentials"

    password_hash = hashlib.scrypt(
        password.encode("utf-8"),
        salt=row[0],
        n=2**14,
        r=8,
        p=1,
        dklen=64,
    )
    if not secrets.compare_digest(password_hash, row[1]):
        return "invalid_password"
    return "authenticated"


def save_quiz(
    topic: str,
    source_type: str,
    questions: tuple[QuizQuestion, ...],
    db_path: str | Path = DEFAULT_DB_PATH,
    review_required: bool = False,
) -> tuple[int, tuple[int, ...]]:
    if not isinstance(review_required, bool):
        raise ValueError("The review setting must be enabled or disabled.")

    initialize_database(db_path)
    question_ids = []

    try:
        with closing(sqlite3.connect(str(db_path))) as connection:
            connection.execute("PRAGMA foreign_keys = ON")
            with connection:
                cursor = connection.execute(
                    "INSERT INTO quizzes (topic, source_type) VALUES (?, ?)",
                    (topic, source_type),
                )
                quiz_id = cursor.lastrowid

                connection.execute(
                    """
                    INSERT INTO quiz_sharing (quiz_id, status)
                    VALUES (?, ?)
                    """,
                    (
                        quiz_id,
                        "pending" if review_required else "not_required",
                    ),
                )

                for position, question in enumerate(questions, start=1):
                    cursor = connection.execute(
                        """
                        INSERT INTO questions (
                            quiz_id, question_text, option_a, option_b,
                            option_c, option_d, correct_option, explanation,
                            topic_label, position
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            quiz_id,
                            question.prompt,
                            question.options["A"],
                            question.options["B"],
                            question.options["C"],
                            question.options["D"],
                            question.correct_answer,
                            question.explanation,
                            question.topic_label,
                            position,
                        ),
                    )
                    question_ids.append(cursor.lastrowid)

        return int(quiz_id), tuple(int(question_id) for question_id in question_ids)
    except sqlite3.Error as error:
        raise QuizDatabaseError("Could not save the generated quiz.") from error


def get_quiz_share_state(
    quiz_id: int,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> QuizShareState:
    if isinstance(quiz_id, bool) or not isinstance(quiz_id, int) or quiz_id <= 0:
        raise ValueError("The quiz ID is invalid.")

    initialize_database(db_path)
    try:
        with closing(sqlite3.connect(str(db_path))) as connection:
            row = connection.execute(
                """
                SELECT status, share_token
                FROM quiz_sharing
                WHERE quiz_id = ?
                """,
                (quiz_id,),
            ).fetchone()
            if row is not None:
                return QuizShareState(
                    status=str(row[0]),
                    token=str(row[1]) if row[1] is not None else None,
                )

            quiz = connection.execute(
                "SELECT id FROM quizzes WHERE id = ?",
                (quiz_id,),
            ).fetchone()
            if quiz is None:
                raise QuizNotFoundError("Quiz was not found.")
            return QuizShareState(status="not_required", token=None)
    except sqlite3.Error as error:
        raise QuizDatabaseError("Could not load quiz review status.") from error


def get_quiz_title(
    quiz_id: int,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> str:
    if isinstance(quiz_id, bool) or not isinstance(quiz_id, int) or quiz_id <= 0:
        raise ValueError("The quiz ID is invalid.")

    initialize_database(db_path)
    try:
        with closing(sqlite3.connect(str(db_path))) as connection:
            row = connection.execute(
                "SELECT topic FROM quizzes WHERE id = ?",
                (quiz_id,),
            ).fetchone()
    except sqlite3.Error as error:
        raise QuizDatabaseError("Could not load the quiz.") from error

    if row is None:
        raise QuizNotFoundError("Quiz was not found.")
    return str(row[0])


def approve_quiz(
    quiz_id: int,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> str:
    if isinstance(quiz_id, bool) or not isinstance(quiz_id, int) or quiz_id <= 0:
        raise ValueError("The quiz ID is invalid.")

    initialize_database(db_path)
    try:
        with closing(sqlite3.connect(str(db_path))) as connection:
            with connection:
                state = connection.execute(
                    """
                    SELECT status, share_token
                    FROM quiz_sharing
                    WHERE quiz_id = ?
                    """,
                    (quiz_id,),
                ).fetchone()
                if state is None:
                    quiz = connection.execute(
                        "SELECT id FROM quizzes WHERE id = ?",
                        (quiz_id,),
                    ).fetchone()
                    if quiz is None:
                        raise QuizNotFoundError("Quiz was not found.")
                    raise ValueError("This quiz is not awaiting teacher review.")

                status = str(state[0])
                existing_token = str(state[1]) if state[1] is not None else None
                if status == "approved" and existing_token:
                    return existing_token
                if status == "rejected":
                    raise ValueError("A rejected quiz cannot be approved.")
                if status != "pending":
                    raise ValueError("This quiz is not awaiting teacher review.")

                token = secrets.token_urlsafe(32)
                update = connection.execute(
                    """
                    UPDATE quiz_sharing
                    SET status = ?, share_token = ?
                    WHERE quiz_id = ? AND status = ?
                    """,
                    ("approved", token, quiz_id, "pending"),
                )
                if update.rowcount != 1:
                    updated_state = connection.execute(
                        """
                        SELECT status, share_token
                        FROM quiz_sharing
                        WHERE quiz_id = ?
                        """,
                        (quiz_id,),
                    ).fetchone()
                    if (
                        updated_state is not None
                        and str(updated_state[0]) == "approved"
                        and updated_state[1] is not None
                    ):
                        return str(updated_state[1])
                    raise ValueError("This quiz is no longer awaiting approval.")
                return token
    except sqlite3.Error as error:
        raise QuizDatabaseError("Could not approve the quiz.") from error


def reject_quiz(
    quiz_id: int,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> None:
    if isinstance(quiz_id, bool) or not isinstance(quiz_id, int) or quiz_id <= 0:
        raise ValueError("The quiz ID is invalid.")

    initialize_database(db_path)
    try:
        with closing(sqlite3.connect(str(db_path))) as connection:
            with connection:
                state = connection.execute(
                    """
                    SELECT status
                    FROM quiz_sharing
                    WHERE quiz_id = ?
                    """,
                    (quiz_id,),
                ).fetchone()
                if state is None:
                    quiz = connection.execute(
                        "SELECT id FROM quizzes WHERE id = ?",
                        (quiz_id,),
                    ).fetchone()
                    if quiz is None:
                        raise QuizNotFoundError("Quiz was not found.")
                    raise ValueError("This quiz is not awaiting teacher review.")

                if str(state[0]) != "rejected":
                    connection.execute(
                        """
                        UPDATE quiz_sharing
                        SET status = ?, share_token = NULL
                        WHERE quiz_id = ?
                        """,
                        ("rejected", quiz_id),
                    )
    except sqlite3.Error as error:
        raise QuizDatabaseError("Could not reject the quiz.") from error


def get_approved_quiz_id(
    token: str,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> int:
    if not isinstance(token, str) or re.fullmatch(r"[A-Za-z0-9_-]{43}", token) is None:
        raise QuizNotFoundError("Shared quiz was not found or is unavailable.")

    initialize_database(db_path)
    try:
        with closing(sqlite3.connect(str(db_path))) as connection:
            row = connection.execute(
                """
                SELECT quiz_id, share_token
                FROM quiz_sharing
                WHERE share_token = ? AND status = ?
                """,
                (token, "approved"),
            ).fetchone()
    except sqlite3.Error as error:
        raise QuizDatabaseError("Could not load the shared quiz.") from error

    if row is None or not secrets.compare_digest(str(row[1]), token):
        raise QuizNotFoundError("Shared quiz was not found or is unavailable.")
    return int(row[0])


def get_question_answers(
    quiz_id: int,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> tuple[tuple[int, str], ...]:
    questions = get_quiz_questions(quiz_id, db_path)
    return tuple(
        (question.question_id, question.correct_option)
        for question in questions
    )


def get_quiz_questions(
    quiz_id: int,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> tuple[StoredQuestion, ...]:
    initialize_database(db_path)

    try:
        with closing(sqlite3.connect(str(db_path))) as connection:
            connection.execute("PRAGMA foreign_keys = ON")
            quiz = connection.execute(
                "SELECT id FROM quizzes WHERE id = ?",
                (quiz_id,),
            ).fetchone()
            if quiz is None:
                raise QuizNotFoundError("Quiz was not found.")

            rows = connection.execute(
                """
                SELECT
                    id, question_text, option_a, option_b, option_c, option_d,
                    correct_option, explanation, topic_label
                FROM questions
                WHERE quiz_id = ?
                ORDER BY position
                """,
                (quiz_id,),
            ).fetchall()
    except sqlite3.Error as error:
        raise QuizDatabaseError("Could not load the quiz answer key.") from error

    return tuple(
        StoredQuestion(
            question_id=int(row[0]),
            prompt=str(row[1]),
            options={
                "A": str(row[2]),
                "B": str(row[3]),
                "C": str(row[4]),
                "D": str(row[5]),
            },
            correct_option=str(row[6]),
            explanation=str(row[7]),
            topic_label=str(row[8]),
        )
        for row in rows
    )


def save_quiz_result(
    quiz_id: int,
    answers: dict[int, str],
    student_label: str | None = None,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> int:
    if isinstance(quiz_id, bool) or not isinstance(quiz_id, int):
        raise ValueError("The quiz ID is invalid.")

    if not isinstance(answers, dict):
        raise ValueError("Submit one answer for every question.")

    if any(
        isinstance(question_id, bool) or not isinstance(question_id, int)
        for question_id in answers
    ):
        raise ValueError("The submitted question IDs are invalid.")

    if any(
        not isinstance(answer, str) or answer not in {"A", "B", "C", "D"}
        for answer in answers.values()
    ):
        raise ValueError("Choose one of the four options for every question.")

    if student_label is not None and not isinstance(student_label, str):
        raise ValueError("The student label must be text.")
    if student_label is not None:
        student_label = student_label.strip() or None
        if (
            student_label is not None
            and len(student_label) > MAX_STUDENT_LABEL_LENGTH
        ):
            raise ValueError(
                f"The nickname must be {MAX_STUDENT_LABEL_LENGTH} "
                "characters or fewer."
            )

    initialize_database(db_path)

    try:
        with closing(sqlite3.connect(str(db_path))) as connection:
            connection.execute("PRAGMA foreign_keys = ON")
            with connection:
                quiz = connection.execute(
                    "SELECT id FROM quizzes WHERE id = ?",
                    (quiz_id,),
                ).fetchone()
                if quiz is None:
                    raise QuizNotFoundError("Quiz was not found.")

                questions = connection.execute(
                    """
                    SELECT id, correct_option, topic_label
                    FROM questions
                    WHERE quiz_id = ?
                    ORDER BY position
                    """,
                    (quiz_id,),
                ).fetchall()
                if not questions:
                    raise ValueError("This quiz has no questions to save.")

                question_ids = {int(row[0]) for row in questions}
                if set(answers) != question_ids:
                    raise ValueError("Please answer every question before submitting.")

                score = sum(
                    answers[int(row[0])] == str(row[1])
                    for row in questions
                )
                total_questions = len(questions)
                percentage = (score / total_questions) * 100

                result_cursor = connection.execute(
                    """
                    INSERT INTO quiz_results (
                        quiz_id, student_label, score, total_questions, percentage
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        quiz_id,
                        student_label,
                        score,
                        total_questions,
                        percentage,
                    ),
                )
                result_id = result_cursor.lastrowid
                missed_by_topic = {}

                for question in questions:
                    question_id = int(question[0])
                    correct_option = str(question[1])
                    selected_option = answers[question_id]
                    is_correct = selected_option == correct_option
                    connection.execute(
                        """
                        INSERT INTO student_answers (
                            result_id, question_id, selected_option, is_correct
                        ) VALUES (?, ?, ?, ?)
                        """,
                        (
                            result_id,
                            question_id,
                            selected_option,
                            int(is_correct),
                        ),
                    )
                    if not is_correct:
                        topic_label = str(question[2])
                        missed_by_topic[topic_label] = (
                            missed_by_topic.get(topic_label, 0) + 1
                        )

                for topic_label, missed_count in missed_by_topic.items():
                    connection.execute(
                        """
                        INSERT INTO weak_topics (result_id, topic_label, missed_count)
                        VALUES (?, ?, ?)
                        """,
                        (result_id, topic_label, missed_count),
                    )

        return int(result_id)
    except sqlite3.Error as error:
        raise QuizDatabaseError("Could not save the quiz result.") from error


def get_quiz_results(
    db_path: str | Path = DEFAULT_DB_PATH,
) -> tuple[StoredQuizResult, ...]:
    initialize_database(db_path)

    try:
        with closing(sqlite3.connect(str(db_path))) as connection:
            rows = connection.execute(
                """
                SELECT
                    quiz_results.id,
                    quizzes.topic,
                    quiz_results.score,
                    quiz_results.total_questions,
                    quiz_results.percentage,
                    quiz_results.created_at
                FROM quiz_results
                JOIN quizzes ON quizzes.id = quiz_results.quiz_id
                ORDER BY quiz_results.created_at, quiz_results.id
                """
            ).fetchall()
    except sqlite3.Error as error:
        raise QuizDatabaseError("Could not load quiz history.") from error

    return tuple(
        StoredQuizResult(
            result_id=int(row[0]),
            topic=str(row[1]),
            score=int(row[2]),
            total_questions=int(row[3]),
            percentage=float(row[4]),
            created_at=str(row[5]),
        )
        for row in rows
    )
