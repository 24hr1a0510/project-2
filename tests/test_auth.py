import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

import create_user
import db
import auth
from auth import PasswordResetMailSettings


APP_PATH = Path(__file__).resolve().parents[1] / "app.py"


class UserAuthenticationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.db_path = Path(self.temp_dir.name) / "auth.db"

    @staticmethod
    def input_field(app, label):
        return next(item for item in app.text_input if item.label.endswith(label))

    def open_registration_form(self):
        app = AppTest.from_file(str(APP_PATH)).run()
        next(item for item in app.button if item.label == "Create Account").click().run()
        self.input_field(app, "Gmail Address").set_value("new.student@gmail.com")
        return app

    def test_password_is_salted_and_never_stored_as_plain_text(self):
        db.create_user("student", "correct12345", db_path=self.db_path)

        with closing(sqlite3.connect(self.db_path)) as connection:
            row = connection.execute(
                """
                SELECT password_salt, password_hash
                FROM users WHERE username = ?
                """,
                ("student",),
            ).fetchone()

        self.assertNotEqual(row[0], row[1])
        self.assertNotIn(b"correct12345", row[1])
        self.assertEqual(
            db.authenticate_user("student", "correct12345", self.db_path),
            "authenticated",
        )
        self.assertEqual(
            db.authenticate_user("student", "wrong12345", self.db_path),
            "invalid_password",
        )
        self.assertEqual(
            db.authenticate_user("unknown", "wrong12345", self.db_path),
            "invalid_credentials",
        )

    def test_duplicate_usernames_are_rejected_case_insensitively(self):
        db.create_user("student", "correct12345", db_path=self.db_path)

        with self.assertRaisesRegex(ValueError, "already exists"):
            db.create_user("STUDENT", "another12345", db_path=self.db_path)

    def test_password_requires_five_ascii_digits_and_eight_characters(self):
        with self.assertRaisesRegex(ValueError, "at least 5 digits"):
            db.create_user("student", "secure1234", db_path=self.db_path)

        with self.assertRaisesRegex(ValueError, "at least 8 characters"):
            db.create_user("student", "12345", db_path=self.db_path)

        db.create_user("student", "secure12345", db_path=self.db_path)

    def test_registration_validates_unique_gmail_and_gmail_aliases(self):
        db.create_user(
            "student",
            "correct12345",
            db_path=self.db_path,
            gmail="New.Student+quiz@gmail.com",
        )
        self.assertEqual(
            db.normalize_gmail("newstudent@gmail.com"),
            ("newstudent@gmail.com", "newstudent@gmail.com"),
        )

        with self.assertRaisesRegex(ValueError, "valid Gmail"):
            db.create_user(
                "other",
                "correct12345",
                db_path=self.db_path,
                gmail="student@example.com",
            )
        with self.assertRaisesRegex(ValueError, "already registered"):
            db.create_user(
                "other",
                "correct12345",
                db_path=self.db_path,
                gmail="newstudent@gmail.com",
            )

    def test_password_reset_code_expiry_attempts_and_single_use(self):
        reset_secret = "a" * 40
        db.create_user(
            "student",
            "oldpass12345",
            db_path=self.db_path,
            gmail="student@gmail.com",
        )
        request = db.issue_password_reset(
            "student@gmail.com",
            reset_secret,
            db_path=self.db_path,
            now=1000,
        )
        self.assertIsNotNone(request)

        with closing(sqlite3.connect(self.db_path)) as connection:
            row = connection.execute(
                """
                SELECT code_digest, expires_at, attempts
                FROM password_reset_challenges WHERE challenge_id = ?
                """,
                (request.challenge_id,),
            ).fetchone()
        self.assertNotIn(request.code.encode("utf-8"), row[0])
        self.assertEqual(row[1], 1000 + db.PASSWORD_RESET_TTL_SECONDS)
        self.assertEqual(row[2], 0)

        self.assertFalse(
            db.verify_password_reset_code(
                request.challenge_id,
                "000000" if request.code != "000000" else "000001",
                reset_secret,
                db_path=self.db_path,
                now=1001,
            )
        )
        self.assertTrue(
            db.verify_password_reset_code(
                request.challenge_id,
                request.code,
                reset_secret,
                db_path=self.db_path,
                now=1001,
            )
        )
        self.assertFalse(
            db.verify_password_reset_code(
                request.challenge_id,
                request.code,
                reset_secret,
                db_path=self.db_path,
                now=1001,
            )
        )
        db.reset_user_password(
            request.challenge_id,
            "newpass12345",
            reset_secret,
            db_path=self.db_path,
            now=1002,
        )
        self.assertEqual(
            db.authenticate_user(
                "student",
                "newpass12345",
                db_path=self.db_path,
            ),
            "authenticated",
        )
        self.assertEqual(
            db.authenticate_user(
                "student",
                "oldpass12345",
                db_path=self.db_path,
            ),
            "invalid_password",
        )
        with self.assertRaisesRegex(ValueError, "Verify a current"):
            db.reset_user_password(
                request.challenge_id,
                "thirdpass12345",
                reset_secret,
                db_path=self.db_path,
                now=1003,
            )
        self.assertFalse(
            db.verify_password_reset_code(
                request.challenge_id,
                request.code,
                reset_secret,
                db_path=self.db_path,
                now=1003,
            )
        )

    def test_password_reset_attempt_and_resend_limits_and_expiration(self):
        reset_secret = "b" * 40
        db.create_user(
            "student",
            "oldpass12345",
            db_path=self.db_path,
            gmail="student@gmail.com",
        )
        request = db.issue_password_reset(
            "student@gmail.com",
            reset_secret,
            db_path=self.db_path,
            now=2000,
        )
        self.assertIsNone(
            db.issue_password_reset(
                "student@gmail.com",
                reset_secret,
                db_path=self.db_path,
                now=2000 + db.PASSWORD_RESET_RESEND_SECONDS - 1,
            )
        )
        for attempt in range(db.PASSWORD_RESET_MAX_ATTEMPTS):
            self.assertFalse(
                db.verify_password_reset_code(
                    request.challenge_id,
                    "000000" if request.code != "000000" else "000001",
                    reset_secret,
                    db_path=self.db_path,
                    now=2001 + attempt,
                )
            )
        self.assertFalse(
            db.verify_password_reset_code(
                request.challenge_id,
                request.code,
                reset_secret,
                db_path=self.db_path,
                now=2010,
            )
        )

        expired = db.issue_password_reset(
            "student@gmail.com",
            reset_secret,
            db_path=self.db_path,
            now=2061,
        )
        self.assertIsNotNone(expired)
        self.assertFalse(
            db.verify_password_reset_code(
                expired.challenge_id,
                expired.code,
                reset_secret,
                db_path=self.db_path,
                now=2061 + db.PASSWORD_RESET_TTL_SECONDS,
            )
        )
        self.assertIsNotNone(
            db.issue_password_reset(
                "student@gmail.com",
                reset_secret,
                db_path=self.db_path,
                now=2122,
            )
        )
        self.assertIsNone(
            db.issue_password_reset(
                "student@gmail.com",
                reset_secret,
                db_path=self.db_path,
                now=2183,
            )
        )

    def test_registration_creates_account_then_allows_login(self):
        save_user = db.create_user
        authenticate = db.authenticate_user
        with (
            patch(
                "db.create_user",
                side_effect=lambda username, password, gmail=None: save_user(
                    username,
                    password,
                    db_path=self.db_path,
                    gmail=gmail,
                ),
            ),
            patch(
                "db.authenticate_user",
                side_effect=lambda username, password: authenticate(
                    username,
                    password,
                    db_path=self.db_path,
                ),
            ),
        ):
            app = self.open_registration_form()
            self.input_field(app, "Username").set_value("new-student")
            self.input_field(app, "Create Password").set_value("secure12345")
            self.input_field(app, "Confirm Password").set_value("secure12345")
            next(
                item for item in app.button if item.label == "Create Account"
            ).click().run(
                timeout=30
            )

            self.assertTrue(
                any(
                    "Account created successfully. Please sign in." in item.value
                    for item in app.success
                )
            )
            self.assertNotIn(
                "Create Password",
                [item.label for item in app.text_input],
            )
            self.assertIn("Sign In", [item.label for item in app.button])
            self.input_field(app, "Password").set_value("secure12345")
            next(item for item in app.button if item.label == "Sign In").click().run(
                timeout=30
            )

        self.assertEqual(
            app.session_state["authenticated_username"],
            "new-student",
        )

    def test_registration_rejects_missing_fields_and_password_mismatch(self):
        app = self.open_registration_form()
        self.input_field(app, "Username").set_value("new-student")
        self.input_field(app, "Create Password").set_value("secure12345")
        self.input_field(app, "Confirm Password").set_value("different12345")
        next(
            item for item in app.button if item.label == "Create Account"
        ).click().run()
        self.assertTrue(
            any("Passwords do not match." in item.value for item in app.error)
        )

        self.input_field(app, "Confirm Password").set_value("")
        next(
            item for item in app.button if item.label == "Create Account"
        ).click().run()
        self.assertTrue(any("All fields are required." in item.value for item in app.error))

    def test_registration_displays_five_digit_password_error(self):
        app = self.open_registration_form()
        self.input_field(app, "Username").set_value("new-student")
        self.input_field(app, "Create Password").set_value("secure1234")
        self.input_field(app, "Confirm Password").set_value("secure1234")
        next(
            item for item in app.button if item.label == "Create Account"
        ).click().run()

        self.assertTrue(
            any("Password must contain at least 5 digits." in item.value for item in app.error)
        )

    def test_registration_displays_duplicate_username_error(self):
        db.create_user("existing-student", "secure12345", db_path=self.db_path)
        save_user = db.create_user
        with patch(
            "db.create_user",
            side_effect=lambda username, password, gmail=None: save_user(
                username,
                password,
                db_path=self.db_path,
                gmail=gmail,
            ),
        ):
            app = self.open_registration_form()
            self.input_field(app, "Username").set_value("existing-student")
            self.input_field(app, "Create Password").set_value("another12345")
            self.input_field(app, "Confirm Password").set_value("another12345")
            next(
                item for item in app.button if item.label == "Create Account"
            ).click().run(
                timeout=30
            )

        self.assertTrue(
            any(
                "An account with that username already exists." in item.value
                for item in app.error
            )
        )

    def test_registration_displays_duplicate_gmail_error(self):
        db.create_user(
            "existing-student",
            "secure12345",
            db_path=self.db_path,
            gmail="new.student@gmail.com",
        )
        save_user = db.create_user
        with patch(
            "db.create_user",
            side_effect=lambda username, password, gmail=None: save_user(
                username,
                password,
                db_path=self.db_path,
                gmail=gmail,
            ),
        ):
            app = self.open_registration_form()
            self.input_field(app, "Username").set_value("another-student")
            self.input_field(app, "Gmail Address").set_value("newstudent@gmail.com")
            self.input_field(app, "Create Password").set_value("another12345")
            self.input_field(app, "Confirm Password").set_value("another12345")
            next(
                item for item in app.button if item.label == "Create Account"
            ).click().run(timeout=30)

        self.assertTrue(
            any("That Gmail address is already registered." in item.value for item in app.error)
        )

    def test_login_requires_both_fields(self):
        for username, password, expected in (
            ("", "", "Enter your username and password."),
            ("student", "", "Enter your password."),
            ("", "correct12345", "Enter your username."),
        ):
            with self.subTest(username=username, password=bool(password)):
                app = AppTest.from_file(str(APP_PATH)).run()
                self.input_field(app, "Username").set_value(username)
                self.input_field(app, "Password").set_value(password)
                next(item for item in app.button if item.label == "Sign In").click().run()
                self.assertTrue(any(expected in item.value for item in app.error))
                self.assertNotIn("authenticated_username", app.session_state)

    def test_login_distinguishes_wrong_password_and_generic_unknown_user(self):
        for result in ("invalid_password", "invalid_credentials"):
            with self.subTest(result=result):
                with patch("db.authenticate_user", return_value=result):
                    app = AppTest.from_file(str(APP_PATH)).run()
                    self.input_field(app, "Username").set_value("student")
                    self.input_field(app, "Password").set_value("incorrect12345")
                    next(
                        item for item in app.button if item.label == "Sign In"
                    ).click().run()

                self.assertTrue(
                    any("Invalid username or password." in item.value for item in app.error)
                )
                self.assertNotIn("authenticated_username", app.session_state)

    def test_successful_login_opens_dashboard_and_logout_returns_to_login(self):
        db.create_user("student", "correct12345", db_path=self.db_path)
        authenticate = db.authenticate_user
        with patch(
            "db.authenticate_user",
            side_effect=lambda username, password: authenticate(
                username,
                password,
                db_path=self.db_path,
            ),
        ):
            app = AppTest.from_file(str(APP_PATH)).run()
            self.input_field(app, "Username").set_value("student")
            self.input_field(app, "Password").set_value("correct12345")
            next(item for item in app.button if item.label == "Sign In").click().run()

        self.assertEqual(app.session_state["authenticated_username"], "student")
        self.assertTrue(any("Login successful." in item.value for item in app.success))
        navigation = next(item for item in app.radio if item.label == "Navigation")
        self.assertEqual(
            list(navigation.options),
            [
                "Create Quiz",
                "Take Quiz",
                "Results",
                "History",
                "Study Assistant",
            ],
        )
        for page_name in navigation.options:
            next(
                item for item in app.radio if item.label == "Navigation"
            ).set_value(page_name).run(timeout=30)
            self.assertFalse(app.exception, f"Could not open {page_name}")

        next(item for item in app.button if item.label == "Log out").click().run()
        self.assertNotIn("authenticated_username", app.session_state)
        self.assertTrue(any(item.label == "Sign In" for item in app.button))
        with patch(
            "db.authenticate_user",
            side_effect=lambda username, password: authenticate(
                username,
                password,
                db_path=self.db_path,
            ),
        ):
            self.input_field(app, "Username").set_value("student")
            self.input_field(app, "Password").set_value("correct12345")
            next(item for item in app.button if item.label == "Sign In").click().run(
                timeout=30
            )
        self.assertEqual(app.session_state["authenticated_username"], "student")

    def test_account_cli_prompts_for_password_without_echoing_it(self):
        with (
            patch("builtins.input", side_effect=["student", "student@gmail.com"]),
            patch(
                "create_user.getpass.getpass",
                side_effect=["correct12345", "correct12345"],
            ),
            patch("create_user.create_user") as save_user,
            patch("builtins.print") as print_message,
        ):
            result = create_user.main()

        self.assertEqual(result, 0)
        save_user.assert_called_once_with(
            "student",
            "correct12345",
            gmail="student@gmail.com",
        )
        self.assertEqual(
            [call.args[0] for call in print_message.call_args_list],
            ["User account created."],
        )

    def test_login_page_has_show_password_control_and_protects_shared_route(self):
        app = AppTest.from_file(str(APP_PATH))
        app.query_params["page"] = "take_quiz"
        app.query_params["token"] = "private-token"
        app.run()

        self.assertTrue(
            any(item.label.endswith("Show password") for item in app.checkbox)
        )
        self.assertTrue(any(item.label == "Sign In" for item in app.button))
        self.assertNotIn("Navigation", [item.label for item in app.radio])
        self.assertNotIn("private-token", str(app.markdown))

    def test_both_auth_modes_render_the_same_teal_promotional_panel(self):
        promotional_text = (
            "Welcome to QuizForge.",
            "Turn your study material into interactive quizzes with AI!",
            "Create Quizzes",
            "Track Progress",
            "Study Smarter",
            "#064E50",
            "#0B5556",
        )
        for mode in ("login", "register"):
            with self.subTest(mode=mode):
                app = AppTest.from_file(str(APP_PATH)).run(timeout=30)
                if mode == "register":
                    next(
                        item for item in app.button if item.label == "Create Account"
                    ).click().run(timeout=30)

                rendered = "\n".join(item.value for item in app.markdown)
                for expected in promotional_text:
                    self.assertIn(expected, rendered)

    def test_forgot_password_sends_verifies_and_resets_without_displaying_code(self):
        request = db.PasswordResetRequest(
            challenge_id="challenge-test",
            code="482913",
            delivery_email="student@gmail.com",
        )
        settings = PasswordResetMailSettings(
            host="smtp.gmail.com",
            port=465,
            username="mailer@gmail.com",
            password="secret-app-password",
            sender="mailer@gmail.com",
            reset_secret="r" * 40,
        )
        with (
            patch("auth.get_password_reset_mail_settings", return_value=settings),
            patch("auth.send_password_reset_code") as send_code,
            patch("db.issue_password_reset", return_value=request),
            patch("db.verify_password_reset_code", return_value=True),
            patch("db.reset_user_password") as reset_password,
        ):
            app = AppTest.from_file(str(APP_PATH)).run()
            next(
                item for item in app.button if item.label == "Forgot Password?"
            ).click().run()
            self.assertTrue(
                any(
                    "Forgot Password?" in item.value
                    for item in app.markdown
                )
            )
            self.input_field(app, "Gmail Address").set_value("student@gmail.com")
            next(
                item
                for item in app.button
                if item.label == "Send Verification Code"
            ).click().run(timeout=30)
            send_code.assert_called_once_with(
                "student@gmail.com",
                "482913",
                settings,
            )
            self.assertNotIn(
                "482913",
                "\n".join(
                    [item.value for item in app.markdown]
                    + [item.value for item in app.info]
                    + [item.value for item in app.success]
                    + [item.value for item in app.error]
                ),
            )

            self.input_field(app, "Verification Code").set_value("482913")
            next(item for item in app.button if item.label == "Verify Code").click().run(
                timeout=30
            )
            self.input_field(app, "New Password").set_value("newpass12345")
            self.input_field(app, "Confirm New Password").set_value("newpass12345")
            next(item for item in app.button if item.label == "Reset Password").click().run(
                timeout=30
            )

        reset_password.assert_called_once_with(
            "challenge-test",
            "newpass12345",
            "r" * 40,
        )
        self.assertTrue(
            any(
                "Password reset successfully. Please sign in." in item.value
                for item in app.success
            )
        )
        self.assertTrue(any(item.label == "Sign In" for item in app.button))

    def test_password_reset_mail_uses_configured_smtp_without_logging_code(self):
        settings = PasswordResetMailSettings(
            host="smtp.gmail.com",
            port=465,
            username="mailer@gmail.com",
            password="secret-app-password",
            sender="mailer@gmail.com",
            reset_secret="s" * 40,
        )
        with patch("auth.smtplib.SMTP_SSL") as smtp_ssl:
            smtp_ssl.return_value.__enter__.return_value.send_message.return_value = None
            auth.send_password_reset_code(
                "student@gmail.com",
                "731904",
                settings,
            )

        smtp = smtp_ssl.return_value.__enter__.return_value
        smtp.login.assert_called_once_with("mailer@gmail.com", "secret-app-password")
        smtp.send_message.assert_called_once()
        message = smtp.send_message.call_args.args[0]
        self.assertIn("731904", message.get_content())
        self.assertEqual(message["To"], "student@gmail.com")

    def test_password_reset_mail_settings_require_secrets(self):
        with patch.dict(
            "os.environ",
            {
                "SMTP_USERNAME": "mailer@gmail.com",
                "SMTP_PASSWORD": "mail-app-password",
                "QUIZFORGE_RESET_SECRET": "k" * 40,
            },
            clear=True,
        ):
            settings = auth.get_password_reset_mail_settings()

        self.assertEqual(settings.host, "smtp.gmail.com")
        self.assertEqual(settings.port, 465)

        with patch.dict("os.environ", {}, clear=True):
            with self.assertRaises(auth.PasswordResetDeliveryError):
                auth.get_password_reset_mail_settings()

    def test_forgot_password_back_link_returns_to_login(self):
        app = AppTest.from_file(str(APP_PATH)).run()
        next(item for item in app.button if item.label == "Forgot Password?").click().run()
        next(item for item in app.button if item.label == "Back to Login").click().run()
        self.assertTrue(any(item.label == "Sign In" for item in app.button))
        self.assertNotIn(
            "Verification Code",
            [item.label for item in app.text_input],
        )

    def test_password_reset_request_ui_does_not_reveal_if_gmail_is_registered(self):
        settings = PasswordResetMailSettings(
            host="smtp.gmail.com",
            port=465,
            username="mailer@gmail.com",
            password="secret-app-password",
            sender="mailer@gmail.com",
            reset_secret="z" * 40,
        )
        observed = []
        for recipient in ("student@gmail.com", None):
            request = db.PasswordResetRequest(
                challenge_id="challenge-test",
                code="482913",
                delivery_email=recipient,
            )
            with (
                patch("auth.get_password_reset_mail_settings", return_value=settings),
                patch("auth.send_password_reset_code"),
                patch("db.issue_password_reset", return_value=request),
            ):
                app = AppTest.from_file(str(APP_PATH)).run(timeout=30)
                next(
                    item for item in app.button if item.label == "Forgot Password?"
                ).click().run(timeout=30)
                self.input_field(app, "Gmail Address").set_value("student@gmail.com")
                next(
                    item
                    for item in app.button
                    if item.label == "Send Verification Code"
                ).click().run(timeout=30)

            observed.append(
                (
                    [item.value for item in app.info],
                    [item.label for item in app.text_input],
                )
            )

        self.assertEqual(observed[0], observed[1])
        self.assertIn("Verification Code", observed[0][1])


if __name__ == "__main__":
    unittest.main()
