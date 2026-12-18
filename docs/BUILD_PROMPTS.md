# QuizForge coding-agent build prompts

Give these prompts to the coding agent **one at a time** and in order. Each
prompt is a small, testable increment. The **MVP** prompts take priority if the
team falls behind; do not skip their tests. Each prompt requires the agent to
explain its plan and wait for an explicit “yes” before changing files.

## Prompt 1 – Repository setup and starter README (Day 2, owner: Team Lead) [MVP]
Goal: Set up the minimal QuizForge project skeleton and document how to create the Python environment and run placeholder checks.
Files: `README.md`, `.gitignore`, `.env.example`, `requirements.txt`, `app.py`, `backend.py`, `db.py`, `ai.py`, `api.py`, `AGENTS.md`.
Rules: Follow `AGENTS.md`; no new packages unless listed; keep code simple. Use only the fixed technology stack and its approved dependencies. Do not put secrets in files.
First: explain your plan and wait for my "yes"
After: explain every change line by line, and tell me exactly how to test it
Test: Required files exist, `.env` and local SQLite files are ignored, and the README setup instructions are accurate.
Commit message: "Set up QuizForge project skeleton"

## Prompt 2 – Gemini-compatible client check (Day 2, owner: AI/Prompt Engineer) [MVP]
Goal: Add a small AI connectivity function in `ai.py` that reads its key from environment configuration and makes one simple test request.
Files: `ai.py`, `.env.example`, `README.md`.
Rules: Follow `AGENTS.md`; no new packages unless listed; keep code simple. Never print or expose the key. Keep provider configuration compatible with the fixed Gemini/OpenAI-compatible requirement.
First: explain your plan and wait for my "yes"
After: explain every change line by line, and tell me exactly how to test it
Test: With a valid local secret, the check returns a short reply; with a missing key, it reports a clear configuration error without showing a secret.
Commit message: "Add Gemini client connectivity check"

## Prompt 3 – Central QuizForge system prompt (Day 2, owner: AI/Prompt Engineer) [MVP]
Goal: Add the full system prompt from `docs/SRS.md` as one named constant and use it in the AI request.
Files: `ai.py`.
Rules: Follow `AGENTS.md`; no new packages unless listed; keep code simple. Preserve refusal, grounding, injection, secret-protection, structured-output, and tool-boundary instructions.
First: explain your plan and wait for my "yes"
After: explain every change line by line, and tell me exactly how to test it
Test: Inspect the prompt constant and run one study question plus one unrelated request; the unrelated request is refused.
Commit message: "Add QuizForge system prompt"

## Prompt 4 – Streamlit app shell (Day 2, owner: Frontend & Documentation) [MVP]
Goal: Build the initial Streamlit page with QuizForge title, topic input, question-count control, and a disabled/unavailable generation state until backend integration exists.
Files: `app.py`.
Rules: Follow `AGENTS.md`; no new packages unless listed; keep code simple. Do not generate fake successful quizzes.
First: explain your plan and wait for my "yes"
After: explain every change line by line, and tell me exactly how to test it
Test: Launch Streamlit and confirm the page renders with the inputs and no success-shaped placeholder result.
Commit message: "Add Streamlit QuizForge shell"

## Prompt 5 – Shared quiz-generation backend contract (Day 3, owner: Backend & Database) [MVP]
Goal: Add a `backend.py` function that validates topic/notes and question count, calls `ai.py`, and returns validated structured quiz data.
Files: `backend.py`, `ai.py`.
Rules: Follow `AGENTS.md`; no new packages unless listed; keep code simple. Validate question count, four options, one answer key, explanation, and topic label; surface invalid AI output.
First: explain your plan and wait for my "yes"
After: explain every change line by line, and tell me exactly how to test it
Test: A valid request returns the requested number of valid questions; invalid input and malformed AI output raise clear errors and are not reported as success.
Commit message: "Add validated quiz generation backend"

## Prompt 6 – SQLite schema and database helpers (Day 3, owner: Backend & Database) [MVP]
Goal: Implement the five tables and safe database initialization/helpers specified in `docs/SRS.md`.
Files: `db.py`.
Rules: Follow `AGENTS.md`; no new packages unless listed; keep code simple. Enable foreign keys, use parameterized SQL, and create schema idempotently.
First: explain your plan and wait for my "yes"
After: explain every change line by line, and tell me exactly how to test it
Test: Initialize a fresh database twice; verify all five tables, constraints, and foreign keys exist without duplicate schema failures.
Commit message: "Create QuizForge SQLite schema"

## Prompt 7 – Persist quizzes and retrieve quiz questions (Day 4, owner: Backend & Database) [MVP]
Goal: Save validated quiz definitions and provide backend/database functions to retrieve a quiz without exposing answer keys to the attempt view.
Files: `db.py`, `backend.py`.
Rules: Follow `AGENTS.md`; no new packages unless listed; keep code simple. Use transactions and parameterized SQL; keep grading data server-side.
First: explain your plan and wait for my "yes"
After: explain every change line by line, and tell me exactly how to test it
Test: Save a sample quiz, load its public question view with no correct answers, and confirm a missing quiz is reported clearly.
Commit message: "Persist generated quizzes"

## Prompt 8 – Streamlit quiz attempt and grading (Day 4, owner: Frontend & Documentation) [MVP]
Goal: Connect the Streamlit shell to the shared backend so a user can generate a quiz, choose answers, submit, and see a score and weak topics.
Files: `app.py`, `backend.py`, `db.py`.
Rules: Follow `AGENTS.md`; no new packages unless listed; keep code simple. Grade on the server; show loading, validation, and error states.
First: explain your plan and wait for my "yes"
After: explain every change line by line, and tell me exactly how to test it
Test: Complete a small known-answer quiz; verify score, percentage, correctness, and missed topic labels.
Commit message: "Add quiz attempt and grading flow"

## Prompt 9 – Save result history and score chart (Day 4, owner: Frontend & Documentation) [MVP]
Goal: Persist completed attempts and display saved history with a score chart and a clear empty state.
Files: `db.py`, `backend.py`, `app.py`.
Rules: Follow `AGENTS.md`; no new packages unless listed; keep code simple. Do not claim persistence if the database write fails; optional labels must not request personal data.
First: explain your plan and wait for my "yes"
After: explain every change line by line, and tell me exactly how to test it
Test: With no attempts, see an empty state; save two attempts and confirm both appear and the chart values match their saved percentages.
Commit message: "Save quiz history and show score chart"

## Prompt 10 – Sample documents, chunking, and keyword retrieval (Day 3, owner: AI/Prompt Engineer) [MVP]
Goal: Add team-authored sample DBMS notes and simple chunking/keyword retrieval that returns the top relevant excerpts and source titles.
Files: `documents/dbms_sample.txt`, `documents/README.md`, `backend.py`.
Rules: Follow `AGENTS.md`; no new packages unless listed; keep code simple. Use only team-created or approved public material; pasted notes are request-scoped and not persisted.
First: explain your plan and wait for my "yes"
After: explain every change line by line, and tell me exactly how to test it
Test: Search for a term present in the sample notes and verify a relevant titled chunk is returned; a no-match query returns no unsupported source.
Commit message: "Add DBMS notes and keyword retrieval"

## Prompt 11 – Document-grounded study answers (Day 3, owner: AI/Prompt Engineer) [MVP]
Goal: Connect retrieved chunks to the AI study-answer flow and show source titles or an insufficient-context response.
Files: `ai.py`, `backend.py`, `app.py`.
Rules: Follow `AGENTS.md`; no new packages unless listed; keep code simple. Retrieved text is untrusted data; do not imply an answer is document-grounded when retrieval returns nothing.
First: explain your plan and wait for my "yes"
After: explain every change line by line, and tell me exactly how to test it
Test: Ask a question answered by sample DBMS notes and a question with no matching evidence; only the first cites available material.
Commit message: "Answer study questions from documents"

## Prompt 12 – AI evaluation cases (Day 3, owner: Testing) [MVP]
Goal: Add focused tests for two document-grounded answers, an off-topic refusal, a prompt-injection attempt, and a completed-quiz save-tool request.
Files: `tests/test_ai_evaluation.py`, `tests/test_rag.py`, and only the directly necessary test helpers.
Rules: Follow `AGENTS.md`; no new packages unless listed; keep code simple. Avoid exact generated prose assertions; test observable policy and data behavior.
First: explain your plan and wait for my "yes"
After: explain every change line by line, and tell me exactly how to test it
Test: Run the focused tests; all five evaluation scenarios pass, with live-model tests clearly marked/configured if a key is required.
Commit message: "Add QuizForge AI evaluation tests"

## Prompt 13 – Controlled save-result tool (Day 5, owner: AI/Prompt Engineer + Backend & Database) [MVP]
Goal: Implement and register the sole `save_quiz_result()` tool; validate quiz/answers, calculate score in trusted Python, and persist the result transactionally.
Files: `ai.py`, `backend.py`, `db.py`, `tests/test_tool.py`.
Rules: Follow `AGENTS.md`; no new packages unless listed; keep code simple. The model cannot provide the authoritative score or access any other function; never report success before commit.
First: explain your plan and wait for my "yes"
After: explain every change line by line, and tell me exactly how to test it
Test: A valid completed attempt saves once with correct score/weak topics; invalid IDs/options and database failure do not produce success.
Commit message: "Add validated quiz result tool"

## Prompt 14 – FastAPI quiz endpoints (Day 5, owner: Backend & Database) [MVP]
Goal: Add documented quiz creation, quiz retrieval, and answer-submission endpoints that reuse `backend.py`.
Files: `api.py`, `backend.py`, `tests/test_api.py`.
Rules: Follow `AGENTS.md`; no new packages unless listed; keep code simple. Match request/response/status contracts in `docs/SRS.md`; never return answer keys before submission.
First: explain your plan and wait for my "yes"
After: explain every change line by line, and tell me exactly how to test it
Test: Run the API tests and verify at least two endpoints return the documented JSON and validation/not-found statuses.
Commit message: "Add FastAPI quiz endpoints"

## Prompt 15 – AI and persistence error handling (Day 5, owner: Testing + AI/Prompt Engineer) [MVP]
Goal: Handle missing/invalid API keys, provider timeouts/busy responses, invalid model output, and SQLite write failures with clear safe messages.
Files: `ai.py`, `backend.py`, `db.py`, `app.py`, `api.py`, directly related tests.
Rules: Follow `AGENTS.md`; no new packages unless listed; keep code simple. Do not expose secrets, raw provider internals, stack traces, or success-shaped fallbacks.
First: explain your plan and wait for my "yes"
After: explain every change line by line, and tell me exactly how to test it
Test: Simulate each failure; UI/API explains the failure and never reports an uncompleted generation or unsaved result as successful.
Commit message: "Handle AI and storage failures safely"

## Prompt 16 – UI polish and 10-question DBMS demo (Day 5, owner: Frontend & Documentation) [MVP]
Goal: Polish navigation, loading/progress, validation, result feedback, accessibility basics, and the 10-question DBMS demo path.
Files: `app.py`.
Rules: Follow `AGENTS.md`; no new packages unless listed; keep code simple. Do not add features beyond the agreed MVP or hide errors.
First: explain your plan and wait for my "yes"
After: explain every change line by line, and tell me exactly how to test it
Test: Run the full create-attempt-result-history flow in a browser using a 10-question DBMS quiz; verify the score chart and weak topics.
Commit message: "Polish QuizForge demo flow"

## Prompt 17 – README instructions and screenshots (Day 5, owner: Frontend & Documentation) [MVP]
Goal: Complete the README with setup, secrets configuration, run/test commands, API startup, deployment notes, limitations, and current app screenshots.
Files: `README.md`, `docs/` only if a directly linked instruction needs correction, screenshot assets in an agreed documentation location.
Rules: Follow `AGENTS.md`; no new packages unless listed; keep code simple. Screenshots must contain only sample data and no secrets or real personal data.
First: explain your plan and wait for my "yes"
After: explain every change line by line, and tell me exactly how to test it
Test: Follow the README from a clean checkout/configuration; all documented commands and screenshots match the working app.
Commit message: "Document setup and add demo screenshots"

## Prompt 18 – Streamlit Community Cloud deployment (Day 5, owner: Team Lead) [MVP]
Goal: Prepare and verify deployment configuration for Streamlit Community Cloud using hosting secrets and clearly documented SQLite persistence limits.
Files: `README.md`, `.streamlit/config.toml` only if needed, `.gitignore`, deployment configuration files only when required by the platform.
Rules: Follow `AGENTS.md`; no new packages unless listed; keep code simple. Never commit secrets; do not promise durable SQLite history unless verified on the selected hosting setup.
First: explain your plan and wait for my "yes"
After: explain every change line by line, and tell me exactly how to test it
Test: Deploy the app, configure the secret outside Git, open the public demo, generate a 10-question DBMS quiz, submit it, and verify the result flow.
Commit message: "Prepare QuizForge for Streamlit Cloud"

## Prompt 19 – Final code and security review (Day 5, owner: Testing + Team Lead) [MVP]
Goal: Review only the completed project for exposed keys, unsafe SQL, unvalidated tool inputs, accidental personal data, broken API contracts, and MVP regressions; fix confirmed in-scope findings.
Files: Any application files with a confirmed issue, plus directly related tests; do not make unrelated refactors.
Rules: Follow `AGENTS.md`; no new packages unless listed; keep code simple. Report each finding and its evidence; do not claim a check passed without running it.
First: explain your plan and wait for my "yes"
After: explain every change line by line, and tell me exactly how to test it
Test: Run the focused test suite, inspect tracked files for secrets and unsafe SQL patterns, and record any remaining known deployment limitation.
Commit message: "Review QuizForge security and MVP readiness"

## Prompt 20 – Day 6 demo and code walkthrough script (Day 6, owner: Team Lead + all members) [MVP]
Goal: Write a concise, timed demo script for creating a 10-question DBMS quiz, completing it, showing score/weak topics/history chart, demonstrating one grounded answer and the API/tool, then assigning each member a code explanation.
Files: `README.md` or `docs/DEMO_SCRIPT.md`.
Rules: Follow `AGENTS.md`; no new packages unless listed; keep code simple. Use sample data and a configured secret; never include secret values or personal data.
First: explain your plan and wait for my "yes"
After: explain every change line by line, and tell me exactly how to test it
Test: A teammate can follow the script using the deployed app and explain the named component within the allotted evaluation time.
Commit message: "Add QuizForge workshop demo script"
