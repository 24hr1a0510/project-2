import html
import logging
import re
import time
from datetime import date
from urllib.parse import urlencode, urlsplit, urlunsplit

import streamlit as st
import streamlit.components.v1 as components

from auth import (
    PasswordResetDeliveryError,
    get_password_reset_mail_settings,
    send_password_reset_code,
)
import backend
import db
from ai import MAX_QUIZ_QUESTION_COUNT, QuizGenerationError, QuizQuestion
from backend import (
    answer_study_question,
    generate_quiz,
    get_quiz_history,
    submit_quiz,
)
from db import (
    MAX_STUDENT_LABEL_LENGTH,
    QuizDatabaseError,
    UserProfile,
    authenticate_user,
    create_user,
    get_user_profile,
    issue_password_reset,
    normalize_gmail,
    reset_user_password,
    verify_password_reset_code,
)


st.set_page_config(page_title="QuizForge", layout="wide")

PAGE_NAMES = (
    "Create Quiz",
    "Take Quiz",
    "Results",
    "History",
    "Study Assistant",
)
PROFILE_MENU_OPTIONS = ("My Profile", "Account Details", "Settings", "Logout")


def _render_auth_promotional_panel() -> None:
    st.markdown(
        """
        <div class="auth-promo">
          <div class="promo-orbit promo-orbit-one"></div>
          <div class="promo-orbit promo-orbit-two"></div>
          <div class="promo-content">
            <div class="promo-illustration" aria-label="Graduation cap, books, and glowing lightbulb">
              <svg viewBox="0 0 360 180" role="img">
                <defs>
                  <linearGradient id="bookFill" x1="0" x2="1">
                    <stop offset="0" stop-color="#28B5F0"/>
                    <stop offset="1" stop-color="#087CC1"/>
                  </linearGradient>
                  <linearGradient id="bulbFill" x1="0" x2="1">
                    <stop offset="0" stop-color="#D9F1FF"/>
                    <stop offset="1" stop-color="#28B5F0"/>
                  </linearGradient>
                  <filter id="bulbGlow" x="-60%" y="-60%" width="220%" height="220%">
                    <feGaussianBlur stdDeviation="8" result="blur"/>
                    <feMerge><feMergeNode in="blur"/><feMergeNode in="SourceGraphic"/></feMerge>
                  </filter>
                </defs>
                <g opacity=".15" fill="none" stroke="#D9F1FF">
                  <circle cx="270" cy="58" r="43"/>
                  <circle cx="270" cy="58" r="70"/>
                </g>
                <g filter="url(#bulbGlow)">
                  <path d="M247 20c-21 0-38 17-38 38 0 14 8 27 20 34v15h36V92c12-7 20-20 20-34 0-21-17-38-38-38z" fill="url(#bulbFill)" stroke="#D9F1FF" stroke-width="3"/>
                  <path d="M230 107h40v16c0 11-9 20-20 20s-20-9-20-20z" fill="#087CC1"/>
                  <path d="M239 145h22M243 153h14" stroke="#D9F1FF" stroke-width="4" stroke-linecap="round"/>
                  <path d="M270 58h16M254 31l10-11M226 31l-10-11M218 58h-16" stroke="#D9F1FF" stroke-width="4" stroke-linecap="round"/>
                </g>
                <g>
                  <path d="M40 120h175l-20 22H21z" fill="#087CC1"/>
                  <path d="M30 112h174l-20 20H21z" fill="#28B5F0"/>
                  <path d="M45 104h174l-20 19H35z" fill="#D9F1FF"/>
                  <path d="M21 132h174v16H21z" fill="#07365D"/>
                  <path d="M35 123h160v9H35z" fill="#087CC1"/>
                  <path d="M90 38l76 28-76 28-76-28z" fill="#28B5F0"/>
                  <path d="M38 74v24c29 22 76 22 104 0V74l-52 20z" fill="#087CC1"/>
                  <path d="M166 66v43" stroke="#D9F1FF" stroke-width="5"/>
                  <circle cx="166" cy="111" r="7" fill="#D9F1FF"/>
                </g>
              </svg>
            </div>
            <h2>Welcome to QuizForge</h2>
            <p class="promo-intro">
              Turn your study material into interactive quizzes with AI!
            </p>
            <div class="promo-feature">
              <span class="promo-feature-icon">✎</span>
              <div><strong>Create Quizzes</strong><span>From any topic, instantly.</span></div>
            </div>
            <div class="promo-feature">
              <span class="promo-feature-icon">↗</span>
              <div><strong>Track Progress</strong><span>Know your strengths.</span></div>
            </div>
            <div class="promo-feature">
              <span class="promo-feature-icon">✦</span>
              <div><strong>Study Smarter</strong><span>With AI assistance.</span></div>
            </div>
          </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _render_login_page() -> None:
    next_auth_mode = st.session_state.pop("next_auth_mode", None)
    if next_auth_mode:
        st.session_state["auth_mode"] = next_auth_mode
        if next_auth_mode != "register":
            st.session_state.pop("register_username", None)
            st.session_state.pop("register_gmail", None)
            st.session_state.pop("register_password", None)
            st.session_state.pop("register_password_confirmation", None)
        if next_auth_mode != "login":
            st.session_state.pop("login_password", None)
        if next_auth_mode != "forgot":
            st.session_state.pop("password_reset_challenge_id", None)
            st.session_state.pop("password_reset_verified", None)
            st.session_state.pop("reset_code", None)
            st.session_state.pop("new_password", None)
            st.session_state.pop("confirm_new_password", None)
    elif "auth_mode" not in st.session_state:
        st.session_state["auth_mode"] = "login"

    st.markdown(
        """
        <style>
        [data-testid="stSidebar"] {display: none;}
        [data-testid="stAppViewContainer"] {
            background:
                radial-gradient(circle at 92% 8%, rgba(8, 169, 213, .12) 0 80px, transparent 81px),
                radial-gradient(circle at 76% 92%, rgba(8, 125, 186, .10) 0 150px, transparent 151px),
                #DDF2FF;
        }
        [data-testid="stMainBlockContainer"] {
            max-width: 1320px;
            padding: clamp(18px, 4vw, 54px);
        }
        div[data-testid="stHorizontalBlock"]:has(.auth-left-marker) {
            align-items: stretch;
            gap: 0;
            min-height: 680px;
            overflow: hidden;
            border-radius: 26px;
            background: #FFFFFF;
            box-shadow: 0 24px 70px rgba(9, 43, 80, .16);
        }
        div[data-testid="stColumn"]:has(.auth-left-marker) {
            padding: 40px clamp(28px, 5vw, 68px);
            background: #FFFFFF;
        }
        div[data-testid="stColumn"]:has(.auth-promo) {
            padding: 0;
            background:
                radial-gradient(ellipse at 92% 6%, rgba(40, 181, 240, .22), transparent 35%),
                linear-gradient(145deg, #07365D 0%, #092B50 58%, #087CC1 100%);
        }
        div[data-testid="stColumn"]:has(.auth-promo) > div[data-testid="stVerticalBlock"] > div[data-testid="stElementContainer"] {
            display: flex;
            flex: 1;
        }
        div[data-testid="stColumn"]:has(.auth-promo) [data-testid="stMarkdown"],
        div[data-testid="stColumn"]:has(.auth-promo) [data-testid="stMarkdownContainer"] {
            display: flex;
            flex: 1;
        }
        .auth-left-marker {display: none;}
        .auth-brand {
            display: flex;
            align-items: center;
            gap: 12px;
            margin: 0 0 42px;
            color: #092B50;
            font-size: 23px;
            font-weight: 750;
        }
        .auth-brand-icon {
            display: inline-flex;
            width: 44px;
            height: 44px;
            align-items: center;
            justify-content: center;
            border-radius: 13px;
            background: #D9F1FF;
            color: #087CC1;
            font-size: 25px;
        }
        .auth-heading {
            margin: 0 0 8px;
            color: #0B1F3A;
            font-size: clamp(27px, 3vw, 34px);
            font-weight: 750;
            letter-spacing: -.5px;
        }
        .auth-subheading {
            margin: 0 0 28px;
            color: #526987;
            font-size: 15px;
            line-height: 1.55;
        }
        div[data-testid="stTextInput"] input {
            min-height: 47px;
            border: 1px solid #D9F1FF;
            border-radius: 10px;
            background: #FFFFFF;
            color: #0B1F3A;
        }
        div[data-testid="stTextInput"] label {color: #526987;}
        div[data-testid="stTextInput"] input:focus {
            border-color: #087CC1;
            box-shadow: 0 0 0 1px #087CC1;
        }
        button[data-testid="stBaseButton-primaryFormSubmit"] {
            min-height: 48px;
            border: 1px solid #087CC1;
            border-radius: 10px;
            background: #087CC1;
            color: #FFFFFF !important;
            font-weight: 650;
        }
        button[data-testid="stBaseButton-primary"] {
            min-height: 48px;
            border: 1px solid #087CC1;
            border-radius: 10px;
            background: #087CC1;
            color: #FFFFFF !important;
            font-weight: 650;
        }
        button[data-testid="stBaseButton-primaryFormSubmit"]:hover {
            border-color: #092B50;
            background: #092B50;
        }
        button[data-testid="stBaseButton-secondary"] {
            border-color: transparent !important;
            background: transparent !important;
            color: #087CC1 !important;
            font-weight: 650;
        }
        .auth-divider {
            display: flex;
            align-items: center;
            gap: 14px;
            margin: 18px 0;
            color: #526987;
            font-size: 12px;
        }
        .auth-divider::before, .auth-divider::after {
            height: 1px;
            flex: 1;
            background: #D9F1FF;
            content: "";
        }
        .auth-switch-label {
            margin: 0 0 4px;
            color: #526987;
            font-size: 14px;
        }
        .password-requirements {
            margin: 0 0 18px;
            padding: 13px 15px;
            border: 1px solid #B8DEF5;
            border-radius: 10px;
            background: #D9F1FF;
            color: #092B50;
            font-size: 13px;
            line-height: 1.5;
        }
        .auth-promo {
            position: relative;
            display: flex;
            height: 100%;
            min-height: 680px;
            align-items: center;
            overflow: hidden;
            padding: clamp(36px, 5vw, 68px);
            background: transparent;
            color: #FFFFFF;
        }
        .auth-promo::before, .auth-promo::after {
            position: absolute;
            width: 430px;
            height: 430px;
            border: 1px solid rgba(217, 241, 255, .14);
            border-radius: 50%;
            content: "";
            pointer-events: none;
        }
        .auth-promo::before {top: -230px; right: -110px;}
        .auth-promo::after {right: -170px; bottom: -275px; width: 520px; height: 520px;}
        .promo-orbit {
            position: absolute;
            border: 1px solid rgba(217, 241, 255, .12);
            border-radius: 50%;
            pointer-events: none;
        }
        .promo-orbit-one {top: 16%; right: 12%; width: 54px; height: 54px;}
        .promo-orbit-two {right: 6%; bottom: 21%; width: 22px; height: 22px;}
        .promo-content {position: relative; z-index: 1; width: 100%;}
        .promo-illustration {
            display: flex;
            align-items: center;
            margin: 0 0 28px;
            min-height: 150px;
        }
        .promo-illustration svg {width: min(100%, 360px); height: auto;}
        .auth-promo h2 {
            margin: 0 0 12px;
            color: #FFFFFF;
            font-size: clamp(29px, 3.2vw, 39px);
            font-weight: 750;
            letter-spacing: -.6px;
        }
        .promo-intro {
            max-width: 420px;
            margin: 0 0 34px;
            color: rgba(255, 255, 255, .82);
            font-size: 16px;
            line-height: 1.6;
        }
        .promo-feature {
            display: flex;
            align-items: center;
            gap: 15px;
            margin-top: 17px;
            padding: 15px;
            border: 1px solid rgba(217, 241, 255, .16);
            border-radius: 14px;
            background: rgba(217, 241, 255, .08);
        }
        .promo-feature-icon {
            display: inline-flex;
            width: 42px;
            height: 42px;
            flex: 0 0 42px;
            align-items: center;
            justify-content: center;
            border-radius: 12px;
            background: rgba(217, 241, 255, .16);
            color: #D9F1FF;
            font-size: 22px;
        }
        .promo-feature strong, .promo-feature span:not(.promo-feature-icon) {
            display: block;
        }
        .promo-feature strong {margin-bottom: 3px; color: #FFFFFF; font-size: 15px;}
        .promo-feature div span {color: rgba(255, 255, 255, .74); font-size: 13px;}
        @media (max-width: 900px) {
            [data-testid="stMainBlockContainer"] {padding: 18px;}
            div[data-testid="stHorizontalBlock"]:has(.auth-left-marker) {
                flex-direction: column;
                min-height: auto;
            }
            div[data-testid="stColumn"]:has(.auth-left-marker) {padding: 30px;}
            .auth-promo {height: auto; min-height: auto; padding: 36px 30px;}
            .promo-illustration {margin-bottom: 20px;}
        }
        @media (max-width: 480px) {
            [data-testid="stMainBlockContainer"] {padding: 10px;}
            div[data-testid="stHorizontalBlock"]:has(.auth-left-marker) {border-radius: 18px;}
            div[data-testid="stColumn"]:has(.auth-left-marker) {padding: 24px 18px;}
            .auth-brand {margin-bottom: 28px;}
            .auth-promo {padding: 28px 20px;}
            .promo-illustration {min-height: 120px;}
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

    left_column, right_column = st.columns([1.04, .96], gap="small")
    with left_column:
        st.markdown('<div class="auth-left-marker"></div>', unsafe_allow_html=True)
        st.markdown(
            '<div class="auth-brand"><span class="auth-brand-icon">QF</span>'
            "QuizForge</div>",
            unsafe_allow_html=True,
        )

        registration_success = st.session_state.pop("registration_success", False)
        auth_mode = st.session_state.get("auth_mode", "login")
        if registration_success:
            st.success("Account created successfully. Please sign in.")
        if st.session_state.pop("password_reset_success", False):
            st.success("Password reset successfully. Please sign in.")

        if auth_mode == "register":
            st.markdown(
                '<h1 class="auth-heading">Create an Account</h1>'
                '<p class="auth-subheading">'
                "Join QuizForge and start creating amazing quizzes!</p>",
                unsafe_allow_html=True,
            )
            st.checkbox("👁 Show passwords", key="show_register_passwords")
            show_password = st.session_state.get("show_register_passwords", False)
            st.markdown(
                '<div class="password-requirements">'
                "<strong>Password requirements</strong><br>"
                "Use at least 8 characters, including at least 5 digits (0–9)."
                "</div>",
                unsafe_allow_html=True,
            )
            with st.form("register_form"):
                username = st.text_input("👤 Username", key="register_username")
                gmail = st.text_input(
                    "✉ Gmail Address",
                    placeholder="you@gmail.com",
                    key="register_gmail",
                )
                password = st.text_input(
                    "🔒 Create Password",
                    type="default" if show_password else "password",
                    key="register_password",
                )
                confirmation = st.text_input(
                    "🔒 Confirm Password",
                    type="default" if show_password else "password",
                    key="register_password_confirmation",
                )
                submitted = st.form_submit_button(
                    "Create Account",
                    type="primary",
                    use_container_width=True,
                )

            if submitted:
                if (
                    not username.strip()
                    or not gmail.strip()
                    or not password
                    or not confirmation
                ):
                    st.error("All fields are required.")
                elif password != confirmation:
                    st.error("Passwords do not match.")
                else:
                    try:
                        create_user(username, password, gmail=gmail)
                    except (ValueError, QuizDatabaseError) as error:
                        st.error(str(error))
                    else:
                        st.session_state["registration_success"] = True
                        st.session_state["next_auth_mode"] = "login"
                        st.session_state["login_username"] = username.strip()
                        st.rerun()

            st.markdown(
                '<div class="auth-divider"><span>OR</span></div>'
                '<p class="auth-switch-label">Already have an account?</p>',
                unsafe_allow_html=True,
            )
            if st.button("Login", key="switch_to_login", type="secondary"):
                st.session_state["next_auth_mode"] = "login"
                st.rerun()
        elif auth_mode == "forgot":
            st.markdown(
                '<h1 class="auth-heading">Forgot Password?</h1>'
                '<p class="auth-subheading">'
                "Enter your registered Gmail address to reset your password."
                "</p>",
                unsafe_allow_html=True,
            )
            with st.form("password_reset_request_form"):
                reset_gmail = st.text_input(
                    "✉ Gmail Address",
                    placeholder="you@gmail.com",
                    key="password_reset_gmail",
                )
                request_submitted = st.form_submit_button(
                    "Send Verification Code",
                    type="primary",
                    use_container_width=True,
                )

            if request_submitted:
                try:
                    normalized_gmail, _ = normalize_gmail(reset_gmail)
                    settings = get_password_reset_mail_settings()
                except ValueError as error:
                    st.error(str(error))
                except PasswordResetDeliveryError as error:
                    st.error(str(error))
                else:
                    try:
                        reset_request = issue_password_reset(
                            normalized_gmail,
                            settings.reset_secret,
                        )
                    except (ValueError, QuizDatabaseError):
                        st.error(
                            "Could not process the reset request. Please try again."
                        )
                    else:
                        if reset_request is None:
                            st.info(
                                "If this Gmail address is registered, check your "
                                "inbox for a verification code. Requests are limited; "
                                "if no email arrives, try again later."
                            )
                        else:
                            st.session_state[
                                "password_reset_challenge_id"
                            ] = reset_request.challenge_id
                            st.session_state.pop("password_reset_verified", None)
                            st.session_state.pop("reset_code", None)
                            if reset_request.delivery_email is not None:
                                try:
                                    send_password_reset_code(
                                        reset_request.delivery_email,
                                        reset_request.code,
                                        settings,
                                    )
                                except PasswordResetDeliveryError:
                                    logging.getLogger(__name__).warning(
                                        "Password reset email delivery failed."
                                    )
                            st.info(
                                "If this Gmail address is registered, check your "
                                "inbox for a verification code. Requests are limited; "
                                "if no email arrives, try again later."
                            )

            challenge_id = st.session_state.get("password_reset_challenge_id")
            if challenge_id and not st.session_state.get(
                "password_reset_verified",
                False,
            ):
                with st.form("password_reset_verify_form"):
                    verification_code = st.text_input(
                        "Verification Code",
                        type="password",
                        max_chars=6,
                        key="reset_code",
                    )
                    verify_submitted = st.form_submit_button(
                        "Verify Code",
                        type="primary",
                        use_container_width=True,
                    )
                if verify_submitted:
                    try:
                        verified = verify_password_reset_code(
                            challenge_id,
                            verification_code,
                            get_password_reset_mail_settings().reset_secret,
                        )
                    except (ValueError, QuizDatabaseError, PasswordResetDeliveryError):
                        st.error(
                            "Could not verify this code. Request a new code and try again."
                        )
                    else:
                        if verified:
                            st.session_state["password_reset_verified"] = True
                            st.rerun()
                        else:
                            st.error(
                                "The verification code is incorrect or expired. "
                                "Request a new code to try again."
                            )

            if (
                challenge_id
                and st.session_state.get("password_reset_verified", False)
            ):
                with st.form("password_reset_complete_form"):
                    new_password = st.text_input(
                        "New Password",
                        type="password",
                        key="new_password",
                    )
                    confirm_new_password = st.text_input(
                        "Confirm New Password",
                        type="password",
                        key="confirm_new_password",
                    )
                    reset_submitted = st.form_submit_button(
                        "Reset Password",
                        type="primary",
                        use_container_width=True,
                    )
                if reset_submitted:
                    if not new_password or not confirm_new_password:
                        st.error("Enter and confirm your new password.")
                    elif new_password != confirm_new_password:
                        st.error("Passwords do not match.")
                    else:
                        try:
                            reset_user_password(
                                challenge_id,
                                new_password,
                                get_password_reset_mail_settings().reset_secret,
                            )
                        except (ValueError, QuizDatabaseError, PasswordResetDeliveryError) as error:
                            st.error(str(error))
                        else:
                            st.session_state["password_reset_success"] = True
                            st.session_state["next_auth_mode"] = "login"
                            st.session_state.pop("password_reset_challenge_id", None)
                            st.session_state.pop("password_reset_verified", None)
                            st.rerun()

            st.markdown(
                '<div class="auth-divider"><span>OR</span></div>',
                unsafe_allow_html=True,
            )
            if st.button("Back to Login", key="back_from_forgot", type="secondary"):
                st.session_state["next_auth_mode"] = "login"
                st.rerun()
        else:
            st.markdown(
                '<h1 class="auth-heading">Welcome Back!</h1>'
                '<p class="auth-subheading">'
                "Sign in to access your QuizForge dashboard and continue learning."
                "</p>",
                unsafe_allow_html=True,
            )
            show_password = st.checkbox("👁 Show password", key="show_login_password")
            username = st.text_input("👤 Username", key="login_username")
            password = st.text_input(
                "🔒 Password",
                type="default" if show_password else "password",
                key="login_password",
            )
            if st.button(
                "Forgot Password?",
                key="forgot_password_link",
                type="secondary",
            ):
                st.session_state["next_auth_mode"] = "forgot"
                st.rerun()
            submitted = st.button(
                "Sign In",
                type="primary",
                use_container_width=True,
            )

            if submitted:
                if not username.strip() and not password:
                    st.error("Enter your username and password.")
                elif not username.strip():
                    st.error("Enter your username.")
                elif not password:
                    st.error("Enter your password.")
                else:
                    try:
                        result = authenticate_user(username, password)
                    except QuizDatabaseError:
                        st.error("Login is temporarily unavailable. Please try again.")
                    else:
                        if result == "authenticated":
                            st.session_state["authenticated_username"] = username.strip()
                            st.session_state["login_success"] = True
                            st.rerun()
                        else:
                            st.error("Invalid username or password.")

            st.markdown(
                '<div class="auth-divider"><span>OR</span></div>'
                '<p class="auth-switch-label">Don’t have an account?</p>',
                unsafe_allow_html=True,
            )
            if st.button(
                "Create Account",
                key="switch_to_register",
                type="secondary",
            ):
                st.session_state["next_auth_mode"] = "register"
                st.rerun()

    with right_column:
        _render_auth_promotional_panel()


def _shareable_quiz_url(token: str) -> str:
    current_url = urlsplit(st.context.url)
    if not current_url.scheme or not current_url.netloc:
        raise ValueError("Could not determine the current QuizForge URL.")

    return urlunsplit(
        (
            current_url.scheme,
            current_url.netloc,
            current_url.path or "/",
            urlencode({"page": "take_quiz", "token": token}),
            "",
        )
    )


def _copy_link_button(share_url: str) -> None:
    safe_url = html.escape(share_url, quote=True)
    components.html(
        f"""
        <button id="copy-quiz-link" type="button" data-link="{safe_url}">
            Copy Link
        </button>
        <script>
        const button = document.getElementById("copy-quiz-link");
        button.addEventListener("click", async () => {{
            const link = button.dataset.link;
            try {{
                if (navigator.clipboard && window.isSecureContext) {{
                    await navigator.clipboard.writeText(link);
                }} else {{
                    const input = document.createElement("textarea");
                    input.value = link;
                    document.body.appendChild(input);
                    input.select();
                    const copied = document.execCommand("copy");
                    input.remove();
                    if (!copied) throw new Error("Copy failed");
                }}
                button.textContent = "Copied";
            }} catch (error) {{
                button.textContent = "Copy failed";
            }}
        }});
        </script>
        """,
        height=48,
    )


def _clear_share_route() -> None:
    if st.query_params.get("page") == "take_quiz":
        st.query_params.clear()
    st.session_state.pop("account_view", None)


def _handle_profile_menu_change() -> None:
    selected_option = st.session_state.get("profile_menu_choice")
    if selected_option == "Logout":
        st.session_state.clear()
        st.query_params.clear()
        return
    if selected_option in PROFILE_MENU_OPTIONS:
        st.session_state["account_view"] = selected_option
    st.session_state["profile_menu_choice"] = None


def _render_dashboard_page_styles() -> None:
    st.markdown(
        """
        <style>
        .dashboard-banner {
            padding: 28px 30px;
            border-radius: 20px;
            color: white;
            background: linear-gradient(120deg, #073B63, #087DBA 58%, #08A9D5);
            box-shadow: 0 12px 30px rgba(7, 59, 99, .16);
            margin: 8px 0 22px;
        }
        .dashboard-banner h2 {
            margin: 0;
            color: white;
            font-size: 30px;
        }
        .dashboard-banner p {
            margin: 8px 0 0;
            color: rgba(255, 255, 255, .9);
            font-size: 15px;
        }
        .dashboard-card {
            border: 1px solid #e8ecf5;
            border-radius: 16px;
            padding: 20px;
            background: white;
            box-shadow: 0 8px 24px rgba(15, 23, 42, .05);
        }
        div[data-testid="stRadio"] div[role="radiogroup"] {
            gap: 12px;
        }
        div[data-testid="stRadio"] label:has(input) {
            border: 1px solid #e2e8f0;
            border-radius: 13px;
            padding: 13px 15px;
            background: white;
        }
        div[data-testid="stRadio"] label:has(input:checked) {
            border-color: #3b82f6;
            background: #eff6ff;
        }
        div[data-testid="stButton"] button {
            border-radius: 10px;
            font-weight: 600;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _render_dashboard_shell(default_page: str = "Create Quiz") -> str:
    st.markdown(
        """
        <style>
        [data-testid="stAppViewContainer"] {
            background:
                radial-gradient(circle at 92% 8%, rgba(8, 169, 213, .12) 0 80px, transparent 81px),
                radial-gradient(circle at 76% 92%, rgba(8, 125, 186, .10) 0 150px, transparent 151px),
                #DDF2FF;
        }
        [data-testid="stSidebar"] {
            background:
                radial-gradient(ellipse 270px 220px at 115% 2%, rgba(8, 169, 213, .30) 0 43%, transparent 44%),
                radial-gradient(ellipse 330px 270px at 115% 2%, transparent 52%, rgba(8, 125, 186, .24) 53% 54%, transparent 55%),
                linear-gradient(160deg, #073B63 0%, #052F50 100%);
            border-right: 1px solid #073B63;
        }
        [data-testid="stSidebar"] .block-container {
            padding-top: 1.5rem;
        }
        [data-testid="stSidebar"] [data-testid="stRadio"] div[role="radiogroup"] {
            gap: 12px;
        }
        [data-testid="stSidebar"] [data-testid="stRadio"] label {
            border: 1px solid transparent;
            border-radius: 13px;
            background: #FFFFFF;
            color: #073B63;
            font-weight: 700;
            opacity: 1;
        }
        [data-testid="stSidebar"] [data-testid="stRadio"] label p {
            color: inherit;
            font-weight: inherit;
            opacity: 1;
        }
        [data-testid="stSidebar"] [data-testid="stRadio"] input[type="radio"] {
            accent-color: #EF3340;
        }
        [data-testid="stSidebar"] [data-testid="stRadio"] label:has(input:checked) {
            border-color: #087BFF;
            background: #FFFFFF;
            color: #F2AD00;
        }
        [data-testid="stSidebar"] [data-testid="stRadio"] label:has(input:checked) p {
            color: #F2AD00;
        }
        .dashboard-logo {
            display: flex;
            align-items: center;
            gap: 10px;
            margin: 0 0 24px;
            color: #FFFFFF;
            font-size: 21px;
            font-weight: 750;
        }
        .dashboard-logo-title {display: flex;}
        .dashboard-logo-quiz {color: #FFFFFF;}
        .dashboard-logo-forge {color: #08C9E8;}
        .dashboard-logo-mark {
            display: inline-flex;
            width: 38px;
            height: 38px;
            align-items: center;
            justify-content: center;
            border-radius: 12px;
            color: #FFFFFF;
            background: #08A9D5;
        }
        .dashboard-header-title {
            margin: 0;
            color: #172554;
            font-size: 26px;
            font-weight: 750;
        }
        .profile-menu-marker {display: none;}
        div[data-testid="stColumn"]:has(.profile-menu-marker)
        [data-testid="stSelectbox"] [data-baseweb="select"] > div {
            background: #FFFFFF;
            border-color: #D9F1FF;
            color: #073B63;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )
    search_text = str(st.session_state.get("dashboard_nav_search", "")).strip()
    visible_pages = [
        page
        for page in PAGE_NAMES
        if search_text.casefold() in page.casefold()
    ]
    if not visible_pages:
        visible_pages = list(PAGE_NAMES)

    if st.query_params.get("page") == "take_quiz":
        st.session_state["dashboard_page"] = "Take Quiz"
    current_page = st.session_state.get("dashboard_page", default_page)
    if current_page not in visible_pages:
        current_page = visible_pages[0]
        st.session_state["dashboard_page"] = current_page

    with st.sidebar:
        st.markdown(
            '<div class="dashboard-logo"><span class="dashboard-logo-mark">Q</span>'
            '<span class="dashboard-logo-title">'
            '<span class="dashboard-logo-quiz">Quiz</span>'
            '<span class="dashboard-logo-forge">Forge</span></span></div>',
            unsafe_allow_html=True,
        )
        selected_page = st.radio(
            "Navigation",
            visible_pages,
            key="dashboard_page",
            label_visibility="collapsed",
            on_change=_clear_share_route,
        )
        st.divider()
        if st.button("Log out", key="logout_button", use_container_width=True):
            st.session_state.clear()
            st.query_params.clear()
            st.rerun()

    title_column, search_column, notification_column, profile_column = st.columns(
        [2.4, 3.4, 0.45, 1.4]
    )
    with search_column:
        st.text_input(
            "Search pages",
            placeholder="Search pages",
            key="dashboard_nav_search",
            label_visibility="collapsed",
        )
    with notification_column:
        st.markdown(
            '<div style="font-size:22px;text-align:center;" '
            'aria-label="Notifications">🔔</div>',
            unsafe_allow_html=True,
        )
    with profile_column:
        st.markdown(
            '<div class="profile-menu-marker"></div>',
            unsafe_allow_html=True,
        )
        username = str(st.session_state.get("authenticated_username", ""))
        st.selectbox(
            "User profile menu",
            PROFILE_MENU_OPTIONS,
            index=None,
            placeholder=f"👤 {username}",
            key="profile_menu_choice",
            label_visibility="collapsed",
            on_change=_handle_profile_menu_change,
        )
    account_view = st.session_state.get("account_view")
    header_title = account_view or (
        selected_page
        if selected_page in {"Create Quiz", "Take Quiz", "Study Assistant"}
        else "QuizForge"
    )
    with title_column:
        st.markdown(
            f'<div class="dashboard-header-title">{html.escape(header_title)}</div>',
            unsafe_allow_html=True,
        )
    return account_view or selected_page


def _render_account_page(view_name: str) -> None:
    username = str(st.session_state.get("authenticated_username", "")).strip()
    if not username:
        st.error("Could not identify the signed-in account. Please sign in again.")
        return

    try:
        profile = get_user_profile(username)
    except QuizDatabaseError as error:
        st.error(str(error))
        return

    if profile is None:
        st.error("Account details were not found. Please sign out and sign in again.")
        return

    email = html.escape(profile.gmail or "Not provided")
    created_at = html.escape(profile.created_at)
    profile_fields = (
        '<div class="dashboard-card">'
        f"<p><strong>User name</strong><br>{html.escape(profile.username)}</p>"
        f"<p><strong>Registered email</strong><br>{email}</p>"
        f"<p><strong>Account created</strong><br>{created_at}</p>"
        "</div>"
    )
    st.markdown(profile_fields, unsafe_allow_html=True)

    if view_name == "Settings":
        st.subheader("Theme preferences")
        st.info("Current theme: QuizForge blue and white.")
        st.subheader("Account settings")
        st.info(
            "Profile editing is not currently supported. To change your password, "
            "use Forgot Password on the login page."
        )


def _attempt_quiz_generation(
    topic: str,
    notes: str,
    question_count: int,
    review_mode: bool,
    difficulty: str,
    existing_questions: tuple[QuizQuestion, ...],
) -> None:
    try:
        with st.spinner(
            f"Generating {question_count - len(existing_questions)} questions..."
        ):
            quiz = generate_quiz(
                topic,
                notes,
                question_count,
                review_required=review_mode,
                difficulty=difficulty,
                existing_questions=existing_questions,
            )
    except QuizGenerationError as error:
        partial_questions = error.partial_questions
        st.session_state["quiz_generation_progress"] = {
            "topic": topic,
            "notes": notes,
            "question_count": question_count,
            "review_mode": review_mode,
            "difficulty": difficulty,
            "questions": partial_questions,
        }
        st.error(
            f"Generated {len(partial_questions)} of {question_count} questions. "
            f"{error}"
        )
        return
    except (ValueError, QuizDatabaseError) as error:
        st.session_state.pop("generated_quiz", None)
        st.session_state.pop("quiz_review_mode", None)
        st.error(str(error))
        return

    st.session_state.pop("quiz_generation_progress", None)
    st.session_state["generated_quiz"] = quiz
    st.session_state["quiz_review_mode"] = review_mode
    st.session_state.pop("submitted_quiz_id", None)
    st.session_state.pop("quiz_result", None)
    st.success(
        f"Generated {len(quiz.questions)} questions for {quiz.title}. "
        "Open Take Quiz when you are ready."
    )


def _attempt_query_key(namespace: str) -> str:
    return "shared_attempt" if namespace.startswith("shared_") else "attempt"


def _get_or_create_quiz_attempt(
    quiz_id: int,
    namespace: str,
    owner_username: str,
) -> db.QuizAttemptState:
    query_key = _attempt_query_key(namespace)
    attempt_id = st.query_params.get(query_key)
    if not isinstance(attempt_id, str) or not attempt_id:
        attempt_id = st.session_state.get(f"quiz_attempt_{namespace}")

    attempt = (
        db.get_quiz_attempt(attempt_id, quiz_id, owner_username)
        if isinstance(attempt_id, str) and attempt_id
        else None
    )
    if attempt is None:
        attempt = db.create_quiz_attempt(quiz_id, owner_username)
        st.query_params[query_key] = attempt.attempt_id

    st.session_state[f"quiz_attempt_{namespace}"] = attempt.attempt_id
    st.session_state[f"quiz_question_index_{namespace}"] = attempt.current_index
    st.session_state[f"quiz_answers_{namespace}"] = dict(attempt.answers)
    return attempt


def _navigate_quiz_question(
    namespace: str,
    index: int,
    attempt_id: str,
    question_ids: tuple[int, ...],
    radio_prefix: str,
) -> None:
    index_key = f"quiz_question_index_{namespace}"
    current_index = st.session_state.get(index_key, 0)
    if isinstance(current_index, int) and 0 <= current_index < len(question_ids):
        question_id = question_ids[current_index]
        selected = st.session_state.get(f"{radio_prefix}_{question_id}")
        if selected in {"A", "B", "C", "D"}:
            db.save_quiz_attempt_answer(attempt_id, question_id, selected)
    db.set_quiz_attempt_index(attempt_id, index)
    st.session_state[index_key] = index


def _finish_timed_attempt(
    quiz_id: int,
    attempt: db.QuizAttemptState,
    namespace: str,
    shared_token: str | None,
) -> None:
    elapsed = max(0, int(time.time() - attempt.started_at))
    username = str(st.session_state.get("authenticated_username", ""))
    persisted_attempt = db.get_quiz_attempt(
        attempt.attempt_id,
        quiz_id,
        username,
    )
    if persisted_attempt is None:
        raise ValueError("The quiz attempt is no longer available.")
    if persisted_attempt.result_id is not None:
        return
    if shared_token is None:
        result = backend.submit_quiz(
            quiz_id,
            persisted_attempt.answers,
            student_label=st.session_state.get(f"student_label_{quiz_id}"),
            allow_unanswered=True,
            time_taken_seconds=elapsed,
            attempt_id=attempt.attempt_id,
            owner_username=username,
        )
        st.session_state["quiz_result"] = result
        st.session_state["submitted_quiz_id"] = quiz_id
    else:
        backend.submit_shared_quiz(
            shared_token,
            persisted_attempt.answers,
            allow_unanswered=True,
            time_taken_seconds=elapsed,
            attempt_id=attempt.attempt_id,
            owner_username=username,
        )
        st.session_state[f"submitted_shared_quiz_{shared_token}"] = True
    st.query_params.pop(_attempt_query_key(namespace), None)


def _decorate_timer_fragment(function):
    fragment = getattr(st, "fragment", None)
    if fragment is None:
        fragment = getattr(st, "experimental_fragment", None)
    return fragment(run_every="1s")(function) if fragment is not None else function


@_decorate_timer_fragment
def _render_attempt_timer(
    quiz_id: int,
    attempt: db.QuizAttemptState,
    question_id: int,
    current_index: int,
    total_questions: int,
    namespace: str,
    shared_token: str | None = None,
) -> None:
    deadline = attempt.deadlines[question_id]
    remaining = max(0, int(deadline - time.time() + 0.999))
    fraction = remaining / backend.QUESTION_TIME_LIMIT_SECONDS
    circumference = 2 * 3.141592653589793 * 42
    offset = circumference * (1 - fraction)
    st.markdown(
        (
            '<div style="display:flex;align-items:center;gap:12px;'
            'margin:8px 0 16px;color:#073B63;">'
            '<svg width="66" height="66" viewBox="0 0 100 100" '
            'role="img" aria-label="Time remaining">'
            '<circle cx="50" cy="50" r="42" fill="none" stroke="#D9F1FF" '
            'stroke-width="9"/>'
            f'<circle cx="50" cy="50" r="42" fill="none" stroke="#087CC1" '
            f'stroke-width="9" stroke-linecap="round" '
            f'stroke-dasharray="{circumference:.1f}" '
            f'stroke-dashoffset="{offset:.1f}" transform="rotate(-90 50 50)"/>'
            f'<text x="50" y="56" text-anchor="middle" font-size="24" '
            f'font-weight="700" fill="#073B63">{remaining}</text></svg>'
            f'<span><strong>{remaining} seconds</strong> remaining for this question'
            '</span></div>'
        ),
        unsafe_allow_html=True,
    )
    if remaining > 0:
        return

    if current_index + 1 < total_questions:
        next_index = current_index + 1
        db.set_quiz_attempt_index(attempt.attempt_id, next_index)
        st.session_state[f"quiz_question_index_{namespace}"] = next_index
        st.rerun()
        return

    _finish_timed_attempt(
        quiz_id,
        attempt,
        namespace,
        shared_token,
    )
    st.rerun()


def _render_question_pager(
    namespace: str,
    questions: tuple,
    question_ids: tuple[int, ...],
    radio_prefix: str,
    score_text: str,
    attempt: db.QuizAttemptState,
    shared_token: str | None = None,
) -> None:
    if attempt.result_id is not None:
        st.success("This quiz attempt has already been submitted.")
        return

    total_questions = len(questions)
    answers_key = f"quiz_answers_{namespace}"
    index_key = f"quiz_question_index_{namespace}"
    answers = st.session_state.setdefault(answers_key, dict(attempt.answers))
    answers.update(attempt.answers)
    current_index = st.session_state.get(index_key, attempt.current_index)
    if not isinstance(current_index, int) or not 0 <= current_index < total_questions:
        current_index = 0
        st.session_state[index_key] = current_index

    answered_count = sum(
        question_id in answers for question_id in question_ids
    )
    summary_cards = (
        ("Total Questions", str(total_questions), "#EAF2FF"),
        ("Answered", f"{answered_count} / {total_questions}", "#EAF8F0"),
        ("Time Left", "60 sec / question", "#FFF4E5"),
        ("Score", score_text, "#F4EDFF"),
    )
    for column, (title, value, background) in zip(
        st.columns(4), summary_cards
    ):
        with column:
            st.markdown(
                (
                    '<div style="border-radius:15px;padding:17px 19px;'
                    f'background:{background};min-height:96px;">'
                    f'<div style="font-size:13px;color:#64748b;">{title}</div>'
                    '<div style="font-size:23px;font-weight:700;'
                    f'color:#172554;margin-top:8px;">{html.escape(value)}</div>'
                    "</div>"
                ),
                unsafe_allow_html=True,
            )

    completion = answered_count / total_questions
    progress_circumference = 2 * 3.141592653589793 * 36
    progress_offset = progress_circumference * (1 - completion)
    st.markdown(
        (
            '<div style="display:inline-flex;align-items:center;gap:10px;'
            'margin:4px 0 12px;color:#073B63;" role="progressbar" '
            'aria-label="Quiz completion" aria-valuemin="0" aria-valuemax="100" '
            f'aria-valuenow="{completion * 100:.0f}">'
            '<svg width="60" height="60" viewBox="0 0 84 84">'
            '<circle cx="42" cy="42" r="36" fill="none" stroke="#D9F1FF" '
            'stroke-width="8"/>'
            f'<circle cx="42" cy="42" r="36" fill="none" stroke="#087CC1" '
            'stroke-width="8" stroke-linecap="round" '
            f'stroke-dasharray="{progress_circumference:.1f}" '
            f'stroke-dashoffset="{progress_offset:.1f}" '
            'transform="rotate(-90 42 42)"/>'
            f'<text x="42" y="47" text-anchor="middle" font-size="16" '
            f'font-weight="700" fill="#073B63">{completion * 100:.0f}%</text>'
            '</svg><span>Quiz completion</span></div>'
        ),
        unsafe_allow_html=True,
    )
    st.caption(f"Question {current_index + 1} of {total_questions}")
    question = questions[current_index]
    question_id = question_ids[current_index]
    db.start_quiz_attempt_question(
        attempt.attempt_id,
        question_id,
    )
    refreshed_attempt = db.get_quiz_attempt(
        attempt.attempt_id,
        attempt.quiz_id,
        attempt.owner_username,
    )
    if refreshed_attempt is None:
        raise ValueError("The quiz attempt is no longer available.")
    if question_id not in refreshed_attempt.deadlines:
        raise ValueError("The question timer could not be started.")
    _render_attempt_timer(
        attempt.quiz_id,
        refreshed_attempt,
        question_id,
        current_index,
        total_questions,
        namespace,
        shared_token,
    )
    st.markdown(
        (
            '<div style="border:1px solid #e2e8f0;border-radius:16px;'
            'padding:20px 22px 10px;background:white;'
            'box-shadow:0 6px 20px rgba(15,23,42,.05);">'
            f'<div style="font-size:19px;font-weight:700;color:#172554;">'
            f"{current_index + 1}. {html.escape(question.prompt)}</div>"
            f'<div style="font-size:13px;color:#64748b;margin-top:7px;">'
            f"{html.escape(getattr(question, 'topic_label', ''))}</div></div>"
        ),
        unsafe_allow_html=True,
    )
    option_labels = ["A", "B", "C", "D"]
    previous_answer = answers.get(question_id)
    selected_option = st.radio(
        "Choose one answer",
        option_labels,
        format_func=lambda option, texts=question.options: (
            f"{option}. {texts[option]}"
        ),
        index=(
            option_labels.index(previous_answer)
            if previous_answer in option_labels
            else None
        ),
        key=f"{radio_prefix}_{question_id}",
        label_visibility="collapsed",
    )
    if selected_option is not None:
        if db.save_quiz_attempt_answer(
            attempt.attempt_id,
            question_id,
            selected_option,
        ):
            answers[question_id] = selected_option
            st.session_state[answers_key] = answers

    for row_start in range(0, total_questions, 10):
        row_indices = range(row_start, min(row_start + 10, total_questions))
        navigator_columns = st.columns(len(row_indices))
        for column, index in zip(navigator_columns, row_indices):
            indexed_question_id = question_ids[index]
            is_current = index == current_index
            is_answered = indexed_question_id in answers
            button_label = (
                f"▶ {index + 1}"
                if is_current
                else f"✓ {index + 1}"
                if is_answered
                else str(index + 1)
            )
            with column:
                st.button(
                    button_label,
                    key=f"{radio_prefix}_nav_{index}",
                    type="primary" if is_current else "secondary",
                    on_click=_navigate_quiz_question,
                    args=(namespace, index, attempt.attempt_id, question_ids, radio_prefix),
                    use_container_width=True,
                )

    previous_column, _, next_column = st.columns([1, 4, 1])
    with previous_column:
        st.button(
            "Previous",
            key=f"{radio_prefix}_previous",
            disabled=current_index == 0,
            on_click=_navigate_quiz_question,
            args=(namespace, max(0, current_index - 1), attempt.attempt_id, question_ids, radio_prefix),
        )
    with next_column:
        st.button(
            "Next",
            key=f"{radio_prefix}_next",
            disabled=current_index == total_questions - 1,
            on_click=_navigate_quiz_question,
            args=(namespace, min(total_questions - 1, current_index + 1), attempt.attempt_id, question_ids, radio_prefix),
        )
def _render_shared_quiz(token: str) -> None:
    try:
        quiz = backend.get_shared_quiz(token)
    except (ValueError, QuizDatabaseError):
        st.error("This quiz link is invalid or the quiz is not approved.")
        return

    if st.session_state.get(f"submitted_shared_quiz_{token}"):
        st.success("Your quiz submission was saved.")
        return

    st.subheader(quiz.title)
    st.caption(f"Quiz ID: {quiz.quiz_id}")
    if not quiz.questions:
        st.info("This quiz does not contain any questions.")
        return

    st.warning(
        "Do not enter real names, phone numbers, email addresses, "
        "or other personal information."
    )
    attempt = _get_or_create_quiz_attempt(
        quiz.quiz_id,
        f"shared_{quiz.quiz_id}",
        str(st.session_state.get("authenticated_username", "")),
    )
    _render_question_pager(
        f"shared_{quiz.quiz_id}",
        quiz.questions,
        tuple(question.question_id for question in quiz.questions),
        f"shared_answer_{quiz.quiz_id}",
        "Not available",
        attempt,
        shared_token=token,
    )

    if st.button(
        "Submit Quiz",
        type="primary",
        key=f"shared_submit_{quiz.quiz_id}",
    ):
        question_ids = {question.question_id for question in quiz.questions}
        current_attempt = db.get_quiz_attempt(
            attempt.attempt_id,
            quiz.quiz_id,
            str(st.session_state.get("authenticated_username", "")),
        )
        if current_attempt is None:
            st.error("The quiz attempt is no longer available.")
            return
        if set(current_attempt.answers) != question_ids:
            st.error("Please answer every question before submitting.")
            return
        try:
            backend.submit_shared_quiz(
                token,
                current_attempt.answers,
                allow_unanswered=False,
                time_taken_seconds=max(
                    0, int(time.time() - current_attempt.started_at)
                ),
                attempt_id=current_attempt.attempt_id,
                owner_username=str(
                    st.session_state.get("authenticated_username", "")
                ),
            )
        except (ValueError, QuizDatabaseError) as error:
            st.error(str(error))
        else:
            st.session_state[f"submitted_shared_quiz_{token}"] = True
            st.session_state.pop(f"quiz_attempt_shared_{quiz.quiz_id}", None)
            st.query_params.pop("shared_attempt", None)
            st.rerun()


def _render_teacher_review() -> None:
    quiz = st.session_state.get("generated_quiz")
    if quiz is None:
        st.info("Generate a quiz to review it here.")
    elif not st.session_state.get("quiz_review_mode", False):
        st.info("Teacher review mode is off for this quiz.")
    else:
        st.subheader(f"{quiz.title} (Quiz ID: {quiz.quiz_id})")
        try:
            review_state = backend.get_quiz_review_state(quiz.quiz_id)
        except (ValueError, QuizDatabaseError) as error:
            st.error(str(error))
        else:
            with st.form(f"review_quiz_form_{quiz.quiz_id}"):
                approve_clicked = st.form_submit_button("Approve quiz")
                reject_clicked = st.form_submit_button("Reject quiz")

            if approve_clicked:
                try:
                    backend.approve_quiz(quiz.quiz_id)
                except (ValueError, QuizDatabaseError) as error:
                    st.error(str(error))
                else:
                    st.success("Quiz approved.")
            elif reject_clicked:
                try:
                    backend.reject_quiz(quiz.quiz_id)
                except (ValueError, QuizDatabaseError) as error:
                    st.error(str(error))
                else:
                    st.warning("Quiz rejected. Its share link is disabled.")

            try:
                review_state = backend.get_quiz_review_state(quiz.quiz_id)
            except (ValueError, QuizDatabaseError) as error:
                st.error(str(error))
            else:
                if review_state.status == "approved" and review_state.token:
                    st.success("Quiz approved. Share this link with students:")
                    try:
                        share_url = _shareable_quiz_url(review_state.token)
                    except ValueError as error:
                        st.error(str(error))
                    else:
                        st.code(share_url)
                        _copy_link_button(share_url)
                elif review_state.status == "rejected":
                    st.warning("Quiz rejected. Students cannot access it.")
                elif review_state.status == "pending":
                    st.info("This quiz is awaiting teacher approval.")


if not st.session_state.get("authenticated_username"):
    _render_login_page()
    st.stop()

if st.query_params.get("page") != "take_quiz":
    attempt_id = st.query_params.get("attempt")
    username = str(st.session_state.get("authenticated_username", ""))
    if isinstance(attempt_id, str) and attempt_id:
        try:
            attempt = db.get_quiz_attempt(attempt_id, None, username)
            if attempt is not None and attempt.result_id is None:
                quiz = backend.load_generated_quiz(attempt.quiz_id)
                st.session_state["generated_quiz"] = quiz
                st.session_state["quiz_question_index_generated_"
                                 f"{quiz.quiz_id}"] = attempt.current_index
                st.session_state["quiz_answers_generated_"
                                 f"{quiz.quiz_id}"] = dict(attempt.answers)
                st.session_state["dashboard_page"] = "Take Quiz"
            elif attempt is None or attempt.result_id is not None:
                st.query_params.pop("attempt", None)
        except (ValueError, QuizDatabaseError) as error:
            st.query_params.pop("attempt", None)
            st.error(f"Could not restore the quiz attempt: {error}")

if st.session_state.pop("login_success", False):
    st.success("Login successful.")

if st.query_params.get("page") == "teacher_review":
    st.title("QuizForge")
    _render_teacher_review()
    st.stop()

active_page = _render_dashboard_shell()
if active_page in {
    "Create Quiz",
    "Take Quiz",
    "Study Assistant",
    "My Profile",
    "Account Details",
    "Settings",
}:
    _render_dashboard_page_styles()

if st.query_params.get("page") == "take_quiz":
    shared_token = st.query_params.get("token", "")
    _render_shared_quiz(shared_token if isinstance(shared_token, str) else "")
    st.stop()

if active_page in {"My Profile", "Account Details", "Settings"}:
    _render_account_page(active_page)
elif active_page == "Create Quiz":
    st.markdown(
        '<div class="dashboard-banner"><h2>Generate Your Quiz</h2>'
        "<p>Choose your learning source and build a focused practice quiz.</p></div>",
        unsafe_allow_html=True,
    )
    mode = st.radio(
        "Quiz source",
        ["General AI", "Notes-Based"],
        horizontal=True,
        key="create_quiz_mode",
    )
    uploaded_notes = st.file_uploader(
        "Upload study notes (.txt or .md)",
        type=["txt", "md"],
        help="Uploaded files are read as UTF-8 and used only for this quiz.",
    )
    with st.form("quiz_input_form"):
        subject_column, chapter_column = st.columns(2)
        with subject_column:
            subject = st.text_input(
                "Subject",
                placeholder="For example: Java, biology, or economics",
            )
        with chapter_column:
            chapter = st.text_input(
                "Topic / Chapter",
                placeholder="For example: inheritance or cell structure",
            )
        count_column, difficulty_column = st.columns(2)
        with count_column:
            question_count = st.number_input(
                "Number of questions",
                min_value=1,
                max_value=MAX_QUIZ_QUESTION_COUNT,
                value=10,
                step=1,
            )
        with difficulty_column:
            difficulty = st.selectbox(
                "Difficulty level",
                ["Beginner", "Intermediate", "Advanced"],
                index=1,
            )
        pasted_notes = st.text_area(
            "Paste study notes",
            placeholder="Paste relevant notes here. Notes are used in Notes-Based mode.",
            height=150,
        )
        review_mode = st.checkbox(
            "Require teacher review before students can attempt this quiz",
            value=False,
        )
        generate_submitted = st.form_submit_button(
            "Generate Quiz",
            type="primary",
            use_container_width=True,
        )

    if generate_submitted:
        st.session_state.pop("quiz_generation_progress", None)
        st.session_state.pop("generated_quiz", None)
        st.session_state.pop("quiz_review_mode", None)
        uploaded_text = ""
        upload_error = None
        if uploaded_notes is not None:
            try:
                uploaded_text = uploaded_notes.getvalue().decode("utf-8-sig")
            except UnicodeDecodeError:
                upload_error = "The uploaded notes must be a UTF-8 text file."

        topic_parts = [value.strip() for value in (subject, chapter) if value.strip()]
        quiz_topic = " — ".join(topic_parts)
        notes_text = "\n\n".join(
            value for value in (uploaded_text.strip(), pasted_notes.strip()) if value
        )
        if upload_error:
            st.error(upload_error)
        elif mode == "General AI" and not quiz_topic:
            st.error("Enter a subject or topic to generate a quiz.")
        elif mode == "Notes-Based" and not notes_text:
            st.error("Upload or paste study notes for a Notes-Based quiz.")
        else:
            generation_notes = notes_text if mode == "Notes-Based" else ""
            _attempt_quiz_generation(
                quiz_topic,
                generation_notes,
                question_count,
                review_mode,
                difficulty,
                (),
            )

    generation_progress = st.session_state.get("quiz_generation_progress")
    if generation_progress:
        generated_count = len(generation_progress["questions"])
        requested_count = generation_progress["question_count"]
        st.info(
            f"{generated_count} of {requested_count} questions are ready. "
            f"{requested_count - generated_count} remain."
        )
        if st.button(
            f"Continue generating remaining "
            f"{requested_count - generated_count} questions",
            key="continue_quiz_generation",
            type="primary",
            use_container_width=True,
        ):
            _attempt_quiz_generation(
                generation_progress["topic"],
                generation_progress["notes"],
                requested_count,
                generation_progress["review_mode"],
                generation_progress["difficulty"],
                generation_progress["questions"],
            )

elif active_page == "Take Quiz":
    quiz = st.session_state.get("generated_quiz")
    if quiz is None:
        st.markdown(
            '<div class="dashboard-banner"><h2>Take Quiz</h2>'
            "<p>Your next step toward mastering a topic.</p></div>",
            unsafe_allow_html=True,
        )
        st.info("Create a quiz first, then answer it here.")
    else:
        try:
            review_state = backend.get_quiz_review_state(quiz.quiz_id)
        except (ValueError, QuizDatabaseError) as error:
            st.error(str(error))
        else:
            if review_state.status == "pending":
                st.info("This quiz is waiting for teacher approval.")
            elif review_state.status == "rejected":
                st.warning("This quiz was rejected and cannot be attempted.")
            else:
                st.markdown(
                    '<div class="dashboard-banner"><h2>'
                    f"{html.escape(quiz.title)}</h2>"
                    f"<p>{quiz.question_count} questions · "
                    f"{html.escape(quiz.source_type.title())} quiz</p></div>",
                    unsafe_allow_html=True,
                )
                previous_result = st.session_state.get("quiz_result")
                score_text = (
                    f"{previous_result.percentage:.1f}%"
                    if previous_result is not None
                    and previous_result.quiz_id == quiz.quiz_id
                    else "—"
                )
                attempt = _get_or_create_quiz_attempt(
                    quiz.quiz_id,
                    f"generated_{quiz.quiz_id}",
                    str(st.session_state.get("authenticated_username", "")),
                )
                _render_question_pager(
                    f"generated_{quiz.quiz_id}",
                    quiz.questions,
                    quiz.question_ids,
                    f"answer_{quiz.quiz_id}",
                    score_text,
                    attempt,
                )
                student_label = st.text_input(
                    "Nickname (optional)",
                    placeholder="For example: DBMSFan42",
                    max_chars=MAX_STUDENT_LABEL_LENGTH,
                    key=f"student_label_{quiz.quiz_id}",
                )
                st.warning(
                    "Do not enter real names, phone numbers, email addresses, "
                    "or other personal information."
                )
                if st.button(
                    "Submit Quiz",
                    type="primary",
                    key=f"submit_quiz_{quiz.quiz_id}",
                    disabled=attempt.result_id is not None,
                ):
                    current_attempt = db.get_quiz_attempt(
                        attempt.attempt_id,
                        quiz.quiz_id,
                        str(st.session_state.get("authenticated_username", "")),
                    )
                    if current_attempt is None:
                        st.error("The quiz attempt is no longer available.")
                        st.stop()
                    if set(current_attempt.answers) != set(quiz.question_ids):
                        st.error("Please answer every question before submitting.")
                        st.stop()
                    try:
                        st.session_state["quiz_result"] = submit_quiz(
                            quiz.quiz_id,
                            current_attempt.answers,
                            student_label=student_label,
                            time_taken_seconds=max(
                                0, int(time.time() - current_attempt.started_at)
                            ),
                            attempt_id=current_attempt.attempt_id,
                            owner_username=str(
                                st.session_state.get("authenticated_username", "")
                            ),
                        )
                    except (ValueError, QuizDatabaseError) as error:
                        st.session_state.pop("quiz_result", None)
                        st.error(str(error))
                    else:
                        st.session_state["submitted_quiz_id"] = quiz.quiz_id
                        st.query_params.pop("attempt", None)
                        st.rerun()

                if st.session_state.get("submitted_quiz_id") == quiz.quiz_id:
                    result = st.session_state.get("quiz_result")
                    if result is not None and result.quiz_id == quiz.quiz_id:
                        st.success("Quiz graded and saved. View your feedback in Results.")

elif active_page == "Results":
    quiz = st.session_state.get("generated_quiz")
    result = st.session_state.get("quiz_result")

    if quiz is None or result is None or result.quiz_id != quiz.quiz_id:
        st.info("Submit a quiz to see your results.")
    else:
        st.subheader(quiz.title)
        st.caption(f"Saved result #{result.result_id}")
        incorrect_answers = (
            result.total_questions
            - result.correct_answers
            - result.unanswered_questions
        )
        elapsed_minutes, elapsed_seconds = divmod(
            result.time_taken_seconds, 60
        )
        summary_cards = (
            ("Final Score", f"{result.percentage:.1f}%", "🎯", "#EAF2FF"),
            (
                "Correct Answers",
                str(result.correct_answers),
                "✅",
                "#EAF8F0",
            ),
            ("Incorrect Answers", str(incorrect_answers), "❌", "#FFF0F0"),
            (
                "Unanswered",
                str(result.unanswered_questions),
                "⏱️",
                "#FFF4E5",
            ),
            (
                "Total Questions",
                str(result.total_questions),
                "📚",
                "#FFF4E5",
            ),
            (
                "Time Taken",
                f"{elapsed_minutes}m {elapsed_seconds}s",
                "⌛",
                "#E8F7FA",
            ),
        )
        for column, (title, value, icon, background) in zip(
            st.columns(6), summary_cards
        ):
            with column:
                st.markdown(
                    (
                        '<div style="border-radius:16px;padding:20px;'
                        f'background:{background};min-height:120px;">'
                        '<div style="font-size:14px;color:#475569;">'
                        f"{icon} {html.escape(title)}</div>"
                        '<div style="font-size:30px;font-weight:700;'
                        f'color:#172554;margin-top:12px;">{html.escape(value)}</div>'
                        "</div>"
                    ),
                    unsafe_allow_html=True,
                )

        st.subheader("Answer performance")
        correct_percentage = result.percentage
        incorrect_percentage = (
            incorrect_answers / result.total_questions
        ) * 100
        correct_column, incorrect_column = st.columns(2)
        with correct_column:
            st.markdown(
                f"**🟢 Correct answers · {result.correct_answers} "
                f"({correct_percentage:.1f}%)**"
            )
            st.markdown(
                (
                    '<div role="progressbar" aria-label="Correct answers" '
                    'aria-valuemin="0" aria-valuemax="100" '
                    f'aria-valuenow="{correct_percentage:.1f}" '
                    'style="height:12px;border-radius:999px;'
                    'background:#DCFCE7;overflow:hidden;">'
                    f'<div style="height:100%;width:{correct_percentage:.1f}%;'
                    'background:#16A34A;border-radius:999px;"></div></div>'
                ),
                unsafe_allow_html=True,
            )
        with incorrect_column:
            st.markdown(
                f"**🔴 Incorrect answers · {incorrect_answers} "
                f"({incorrect_percentage:.1f}%)**"
            )
            st.markdown(
                (
                    '<div role="progressbar" aria-label="Incorrect answers" '
                    'aria-valuemin="0" aria-valuemax="100" '
                    f'aria-valuenow="{incorrect_percentage:.1f}" '
                    'style="height:12px;border-radius:999px;'
                    'background:#FEE2E2;overflow:hidden;">'
                    f'<div style="height:100%;width:{incorrect_percentage:.1f}%;'
                    'background:#DC2626;border-radius:999px;"></div></div>'
                ),
                unsafe_allow_html=True,
            )

        topic_results = {}
        for answer in result.answers:
            topic_result = topic_results.setdefault(
                answer.topic_label,
                {"total": 0, "correct": 0, "unanswered": 0},
            )
            topic_result["total"] += 1
            topic_result["correct"] += int(answer.is_correct)
            topic_result["unanswered"] += int(not answer.is_answered)

        st.subheader("Topic-wise performance")
        if topic_results:
            topic_colors = (
                "#EAF2FF",
                "#EAF8F0",
                "#FFF4E5",
                "#F4EDFF",
                "#E8F7FA",
                "#FFF1F2",
            )
            topic_items = sorted(
                topic_results.items(), key=lambda item: item[0].casefold()
            )
            for row_start in range(0, len(topic_items), 2):
                topic_columns = st.columns(2)
                for topic_index, (column, (topic, topic_result)) in enumerate(
                    zip(
                        topic_columns,
                        topic_items[row_start : row_start + 2],
                    ),
                    start=row_start,
                ):
                    total = topic_result["total"]
                    correct = topic_result["correct"]
                    incorrect = total - correct - topic_result["unanswered"]
                    percentage = (correct / total) * 100
                    if percentage >= 80:
                        status, status_color = "Strong", "#15803D"
                    elif percentage >= 60:
                        status, status_color = "Average", "#1D4ED8"
                    elif percentage >= 40:
                        status, status_color = "Needs Practice", "#C2410C"
                    else:
                        status, status_color = "Weak", "#B91C1C"
                    background = topic_colors[topic_index % len(topic_colors)]
                    with column:
                        st.markdown(
                            (
                                '<div style="border-radius:14px;padding:18px;'
                                f'background:{background};min-height:164px;">'
                                '<div style="font-size:18px;font-weight:650;'
                                f'color:#1e293b;">{html.escape(topic)}</div>'
                                '<div style="font-size:14px;color:#475569;'
                                f'margin-top:10px;">Questions: {total} · '
                                f"Correct: {correct} · Incorrect: {incorrect}</div>"
                                '<div style="font-size:15px;font-weight:600;'
                                f'margin-top:10px;color:#1e293b;">'
                                f"Score: {percentage:.1f}%</div>"
                                '<div style="font-size:14px;font-weight:650;'
                                f'margin-top:6px;color:{status_color};">'
                                f"Status: {status}</div></div>"
                            ),
                            unsafe_allow_html=True,
                        )
        else:
            st.info("Topic performance is unavailable for this result.")

        st.subheader("Weak topics")
        if result.weak_topics:
            for weak_topic in result.weak_topics:
                topic_result = topic_results.get(weak_topic.topic_label)
                topic_percentage = (
                    (topic_result["correct"] / topic_result["total"]) * 100
                    if topic_result and topic_result["total"]
                    else None
                )
                percentage_text = (
                    f" · Score: {topic_percentage:.1f}%"
                    if topic_percentage is not None
                    else ""
                )
                with st.container():
                    st.markdown(
                        (
                            '<div style="border-left:5px solid #F97316;'
                            'border-radius:12px;padding:16px 18px;'
                            'background:#FFF7ED;margin:8px 0;">'
                            '<div style="font-size:17px;font-weight:650;'
                            f'color:#7C2D12;">{html.escape(weak_topic.topic_label)}'
                            f" · {weak_topic.missed_count} missed"
                            f'{percentage_text}</div>'
                            '<div style="font-size:14px;color:#7C2D12;'
                            'margin-top:8px;">Review this topic and try a few '
                            "practice questions to strengthen your understanding."
                            "</div></div>"
                        ),
                        unsafe_allow_html=True,
                    )
                    for question in weak_topic.missed_questions:
                        st.write(f"- {question}")
        else:
            st.success("Excellent! All answers are correct. Weak topics: none.")

        st.subheader("Detailed answer review")
        for question_number, answer in enumerate(result.answers, start=1):
            explanation_sentences = re.split(
                r"(?<=[.!?])\s+",
                " ".join(answer.explanation.split()),
            )
            short_explanation = " ".join(explanation_sentences[:2])
            if answer.is_correct:
                status_text = "Correct"
                background = "#F0FDF4"
                border = "#22C55E"
                status_color = "#15803D"
            elif answer.is_answered:
                status_text = "Incorrect"
                background = "#FEF2F2"
                border = "#EF4444"
                status_color = "#B91C1C"
            else:
                status_text = "Unanswered"
                background = "#FFF7ED"
                border = "#F97316"
                status_color = "#C2410C"
            selected_answer_text = (
                f"{answer.selected_option}. {answer.selected_text}"
                if answer.is_answered
                else "Unanswered"
            )
            st.markdown(
                (
                    f'<div style="border:1px solid {border};'
                    f'border-left:6px solid {border};border-radius:14px;'
                    f'padding:18px 20px;margin:12px 0;background:{background};'
                    'white-space:pre-wrap;">'
                    '<div style="display:flex;justify-content:space-between;'
                    'gap:12px;align-items:center;">'
                    f'<div style="font-size:17px;font-weight:700;color:#1e293b;">'
                    f"Question {question_number}</div>"
                    f'<div style="font-weight:700;color:{status_color};">'
                    f"{status_text}</div></div>"
                    '<div style="margin-top:12px;color:#1e293b;">'
                    f"<strong>Question:</strong> {html.escape(answer.prompt)}</div>"
                    '<div style="margin-top:8px;color:#334155;">'
                    f"<strong>Your answer:</strong> "
                    f"{html.escape(selected_answer_text)}</div>"
                    '<div style="margin-top:6px;color:#334155;">'
                    f"<strong>Correct answer:</strong> "
                    f"{html.escape(answer.correct_option)}. "
                    f"{html.escape(answer.correct_text)}</div>"
                    '<div style="margin-top:8px;color:#475569;">'
                    f"<strong>Explanation:</strong> "
                    f"{html.escape(short_explanation)}</div></div>"
                ),
                unsafe_allow_html=True,
            )

elif active_page == "History":
    st.subheader("Quiz History")
    try:
        history = get_quiz_history(
            owner_username=str(
                st.session_state.get("authenticated_username", "")
            )
        )
    except QuizDatabaseError as error:
        st.error(str(error))
    else:
        total_attempts = len(history)
        average_score = (
            sum(attempt.percentage for attempt in history) / total_attempts
            if total_attempts
            else None
        )
        highest_score = (
            max(attempt.percentage for attempt in history)
            if total_attempts
            else None
        )
        summary_cards = (
            ("Total quizzes attempted", str(total_attempts), "📝", "#EAF2FF"),
            (
                "Average score",
                f"{average_score:.1f}%" if average_score is not None else "—",
                "📊",
                "#EAF8F0",
            ),
            ("Completed quizzes", str(total_attempts), "✅", "#FFF4E5"),
            (
                "Highest score",
                f"{highest_score:.1f}%" if highest_score is not None else "—",
                "🏆",
                "#F4EDFF",
            ),
        )

        for column, (title, value, icon, background) in zip(
            st.columns(4), summary_cards
        ):
            with column:
                st.markdown(
                    (
                        '<div style="border-radius:16px;padding:20px;'
                        f'background:{background};min-height:120px;">'
                        '<div style="font-size:14px;color:#475569;">'
                        f"{icon} {html.escape(title)}</div>"
                        '<div style="font-size:30px;font-weight:700;'
                        f'color:#172554;margin-top:12px;">{html.escape(value)}</div>'
                        "</div>"
                    ),
                    unsafe_allow_html=True,
                )

        if not history:
            st.info("No completed quizzes yet. Your saved attempts will appear here.")
            st.caption("A performance chart and topic summaries will appear after your first quiz.")
        else:
            attempts_by_topic = {}
            for attempt in history:
                attempts_by_topic.setdefault(attempt.topic, []).append(attempt)

            st.subheader("Performance over time")
            chart_data = [
                {
                    "Attempt": (
                        f"{index:04d} · "
                        f"{date.fromisoformat(attempt.created_at[:10]).isoformat()}"
                    ),
                    "Topic": attempt.topic,
                    "Percentage": attempt.percentage,
                }
                for index, attempt in enumerate(history, start=1)
            ]
            st.bar_chart(
                chart_data,
                x="Attempt",
                y="Percentage",
                color="Topic",
                x_label="Attempt date",
                y_label="Score (%)",
            )

            st.subheader("Topics")
            topic_colors = ("#EAF2FF", "#EAF8F0", "#FFF4E5", "#F4EDFF", "#E8F7FA")
            topic_items = sorted(
                attempts_by_topic.items(), key=lambda item: item[0].casefold()
            )
            for row_start in range(0, len(topic_items), 3):
                topic_columns = st.columns(3)
                for topic_index, (column, (topic, attempts)) in enumerate(
                    zip(
                        topic_columns,
                        topic_items[row_start : row_start + 3],
                    ),
                    start=row_start,
                ):
                    attempt_label = "quiz" if len(attempts) == 1 else "quizzes"
                    topic_average = sum(item.percentage for item in attempts) / len(
                        attempts
                    )
                    background = topic_colors[topic_index % len(topic_colors)]
                    with column:
                        st.markdown(
                            (
                                '<div style="border-radius:14px;padding:18px;'
                                f'background:{background};min-height:104px;">'
                                '<div style="font-size:17px;font-weight:650;'
                                f'color:#1e293b;">{html.escape(topic)}</div>'
                                '<div style="font-size:14px;color:#475569;'
                                f'margin-top:10px;">{len(attempts)} {attempt_label} · '
                                f"{topic_average:.1f}% average</div></div>"
                            ),
                            unsafe_allow_html=True,
                        )

            st.subheader("Recent quiz history")
            st.caption(
                "Filters apply to this table. Summary cards, chart, and topic "
                "averages include all completed quizzes."
            )
            all_dates = [
                date.fromisoformat(attempt.created_at[:10]) for attempt in history
            ]
            earliest_date = min(all_dates)
            latest_date = max(all_dates)
            filter_topic_column, filter_date_column = st.columns(2)
            with filter_topic_column:
                selected_topic = st.selectbox(
                    "Filter by topic",
                    ["All topics", *[topic for topic, _ in topic_items]],
                )
            with filter_date_column:
                selected_dates = st.date_input(
                    "Filter by date",
                    value=(earliest_date, latest_date),
                    min_value=earliest_date,
                    max_value=latest_date,
                )

            start_date = end_date = None
            if isinstance(selected_dates, tuple):
                start_date, end_date = selected_dates
            elif isinstance(selected_dates, date):
                start_date = end_date = selected_dates

            recent_rows = []
            for attempt in reversed(history):
                attempted_date = date.fromisoformat(attempt.created_at[:10])
                if selected_topic != "All topics" and attempt.topic != selected_topic:
                    continue
                if start_date is not None and attempted_date < start_date:
                    continue
                if end_date is not None and attempted_date > end_date:
                    continue

                if attempt.percentage >= 80:
                    score_indicator = "🟢"
                elif attempt.percentage >= 50:
                    score_indicator = "🟠"
                else:
                    score_indicator = "🔴"
                recent_rows.append(
                    {
                        "Quiz title": attempt.topic,
                        "Topic": attempt.topic,
                        "Date attempted": attempted_date.strftime("%b %d, %Y"),
                        "Score": (
                            f"{score_indicator} {attempt.score} / "
                            f"{attempt.total_questions}"
                        ),
                        "Percentage": f"{attempt.percentage:.1f}%",
                        "Status": "Completed",
                    }
                )

            if recent_rows:
                st.dataframe(
                    recent_rows,
                    hide_index=True,
                )
            else:
                st.info("No quizzes match the selected topic and date filters.")

elif active_page == "Study Assistant":
    st.markdown(
        '<div class="dashboard-banner"><h2>Your AI Study Partner</h2>'
        "<p>Ask any academic question and learn with clear, helpful guidance.</p></div>",
        unsafe_allow_html=True,
    )
    answer_mode = st.radio(
        "Answer mode",
        ["General AI", "Notes-Based"],
        horizontal=True,
        key="study_answer_mode_choice",
    )
    chat_messages = st.session_state.setdefault("study_chat_messages", [])
    if not chat_messages and st.session_state.get("study_answer") is not None:
        previous_answer = st.session_state["study_answer"]
        previous_mode = st.session_state.get("study_answer_mode", "General AI Answer")
        chat_messages.append(
            {
                "role": "assistant",
                "answer": previous_answer.answer,
                "general_answer": previous_answer.general_answer,
                "source_titles": previous_answer.source_titles,
                "notes_sufficient": previous_answer.notes_sufficient,
                "mode": previous_mode,
            }
        )

    for message in chat_messages:
        if message["role"] == "user":
            with st.chat_message("user"):
                st.text(message["content"])
        elif message.get("error"):
            with st.chat_message("assistant", avatar="📘"):
                st.error(message["error"])
        else:
            with st.chat_message("assistant", avatar="📘"):
                if message.get("mode") in {"General AI", "General AI Answer"}:
                    st.caption("General Gemini answer")
                elif message.get("notes_sufficient"):
                    st.caption("Answer based on notes and retrieved documents")
                else:
                    st.caption("Notes-based result")
                st.text(message["answer"])
                if message.get("general_answer"):
                    st.caption("General Gemini answer")
                    st.text(message["general_answer"])
                if message.get("source_titles"):
                    st.caption(
                        "Sources: " + ", ".join(message["source_titles"])
                    )
                elif message.get("mode") in {
                    "Notes-Based",
                    "Answer Using Study Notes",
                }:
                    st.caption(
                        "No matching notes or study-document excerpts were retrieved."
                    )

    with st.form("study_question_form"):
        subject = st.text_input(
            "Subject",
            placeholder="For example: Java, mathematics, or computer networks",
        )
        study_notes = ""
        include_general_fallback = False
        if answer_mode == "Notes-Based":
            study_notes = st.text_area(
                "Optional pasted notes",
                placeholder="Paste notes here; they are used for this request and are not saved.",
                height=120,
            )
            include_general_fallback = st.checkbox(
                "If the notes do not contain the answer, also provide a general Gemini answer",
                value=False,
            )
        study_question = st.text_input(
            "Message",
            placeholder="Type your question...",
        )
        ask_submitted = st.form_submit_button(
            "Send",
            type="primary",
            use_container_width=True,
        )

    if ask_submitted:
        if not study_question.strip():
            st.error("Enter a question to send.")
        else:
            chat_messages.append(
                {"role": "user", "content": study_question.strip()}
            )
            st.session_state["study_chat_messages"] = chat_messages
            with st.spinner("Your study partner is thinking..."):
                try:
                    study_answer = answer_study_question(
                        study_question,
                        pasted_notes=study_notes,
                        answer_mode=(
                            "general"
                            if answer_mode == "General AI"
                            else "notes"
                        ),
                        subject=subject,
                        include_general_fallback=include_general_fallback,
                    )
                except (ValueError, QuizGenerationError) as error:
                    st.session_state.pop("study_answer", None)
                    st.session_state.pop("study_answer_mode", None)
                    chat_messages.append(
                        {"role": "assistant", "error": str(error)}
                    )
                else:
                    st.session_state["study_answer"] = study_answer
                    st.session_state["study_answer_mode"] = (
                        "General AI Answer"
                        if answer_mode == "General AI"
                        else "Answer Using Study Notes"
                    )
                    chat_messages.append(
                        {
                            "role": "assistant",
                            "answer": study_answer.answer,
                            "general_answer": study_answer.general_answer,
                            "source_titles": study_answer.source_titles,
                            "notes_sufficient": study_answer.notes_sufficient,
                            "mode": answer_mode,
                        }
                    )
                st.session_state["study_chat_messages"] = chat_messages
                st.rerun()
