"""
Authentication, password hashing, input validation, and Sign In / Registration UI
for CampusConnect.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from typing import Any, Optional, Tuple

import pymysql
import streamlit as st

from database.db_connection import (
    execute_query,
    format_db_error,
    get_db_config,
)
from database.setup_database import initialize_database

_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
_MOBILE_RE = re.compile(r"^[6-9]\d{9}$")
_ROLL_RE = re.compile(r"^[A-Za-z0-9/_-]{3,40}$")
_PBKDF2_ITERATIONS = 200_000


# ---------------------------------------------------------------------------
# Password Hashing (PBKDF2-HMAC-SHA256 with per-user salt)
# ---------------------------------------------------------------------------
def hash_password(password: str) -> str:
    """Hash a plain-text password securely using PBKDF2-HMAC-SHA256."""
    salt = secrets.token_hex(16)
    derived = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        _PBKDF2_ITERATIONS,
    )
    return f"pbkdf2_sha256${_PBKDF2_ITERATIONS}${salt}${derived.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a plain-text password against a stored PBKDF2 hash."""
    try:
        algorithm, iter_str, salt, hash_hex = stored_hash.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        iterations = int(iter_str)
        derived = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt.encode("utf-8"),
            iterations,
        )
        return hmac.compare_digest(derived.hex(), hash_hex)
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Validation Helpers (reused across Student / Company / Admin modules)
# ---------------------------------------------------------------------------
def validate_email(email: str) -> bool:
    """Return True if email matches standard format."""
    return bool(email and _EMAIL_RE.match(email.strip()))


def validate_mobile(mobile: str) -> bool:
    """Return True if mobile is a valid 10-digit Indian mobile number."""
    cleaned = re.sub(r"[\s\-+]", "", (mobile or "").strip())
    if cleaned.startswith("91") and len(cleaned) == 12:
        cleaned = cleaned[2:]
    return bool(_MOBILE_RE.match(cleaned))


def normalize_mobile(mobile: str) -> str:
    """Strip spaces/country prefix to store a clean 10-digit mobile number."""
    cleaned = re.sub(r"[\s\-+]", "", (mobile or "").strip())
    if cleaned.startswith("91") and len(cleaned) == 12:
        cleaned = cleaned[2:]
    return cleaned


def validate_percentage(value: Optional[float]) -> bool:
    """Return True if academic percentage is within [0, 100]."""
    if value is None:
        return True
    try:
        num = float(value)
        return 0.0 <= num <= 100.0
    except (TypeError, ValueError):
        return False


def validate_roll_no(roll_no: str) -> bool:
    """Return True if university roll number is valid."""
    return bool(roll_no and _ROLL_RE.match(roll_no.strip()))


def validate_password_strength(password: str) -> Tuple[bool, str]:
    """Validate minimum password complexity."""
    if not password or len(password) < 6:
        return False, "Password must be at least 6 characters long."
    if not any(ch.isalpha() for ch in password) or not any(ch.isdigit() for ch in password):
        return False, "Password must include both letters and numbers."
    return True, ""


# ---------------------------------------------------------------------------
# Database Auth Operations
# ---------------------------------------------------------------------------
def authenticate_user(email: str, password: str) -> Tuple[Optional[dict[str, Any]], str]:
    """Authenticate user credentials against MySQL users table."""
    if not email or not password:
        return None, "Please enter both email address and password."
    if not validate_email(email):
        return None, "Please enter a valid email address."

    try:
        user = execute_query(
            """
            SELECT u.user_id, u.full_name, u.email, u.password_hash, u.role, u.is_active,
                   s.student_id, s.roll_no, s.department, s.batch_year
            FROM users u
            LEFT JOIN students s ON s.user_id = u.user_id
            WHERE LOWER(u.email) = LOWER(%s)
            LIMIT 1
            """,
            (email.strip(),),
            fetch="one",
        )
    except Exception as exc:
        return None, format_db_error(exc)

    if not user:
        return None, "No account found with that email address."
    if not user.get("is_active", 1):
        return None, "This account has been deactivated. Contact the placement officer."
    if not verify_password(password, user["password_hash"]):
        return None, "Incorrect password. Please try again."

    # Never keep password hash in session state
    user.pop("password_hash", None)
    return user, "Login successful!"


def register_student(
    full_name: str,
    email: str,
    mobile: str,
    roll_no: str,
    department: str,
    batch_year: int,
    password: str,
    confirm_password: str,
) -> Tuple[bool, str]:
    """Validate inputs and atomically create a new student user + profile record."""
    full_name = (full_name or "").strip()
    email = (email or "").strip().lower()
    roll_no = (roll_no or "").strip().upper()
    mobile_clean = normalize_mobile(mobile)

    if len(full_name) < 2:
        return False, "Please enter your full name (at least 2 characters)."
    if not validate_email(email):
        return False, "Please enter a valid email address (e.g., name@student.edu)."
    if not validate_mobile(mobile_clean):
        return False, "Please enter a valid 10-digit mobile number starting with 6–9."
    if not validate_roll_no(roll_no):
        return False, "Please enter a valid Roll / USN number (alphanumeric, 3–40 chars)."
    if password != confirm_password:
        return False, "Password and Confirm Password do not match."
    ok_pw, pw_msg = validate_password_strength(password)
    if not ok_pw:
        return False, pw_msg

    try:
        existing_email = execute_query(
            "SELECT user_id FROM users WHERE LOWER(email) = LOWER(%s) LIMIT 1",
            (email,),
            fetch="one",
        )
        if existing_email:
            return False, "An account with this email address already exists."

        existing_roll = execute_query(
            "SELECT student_id FROM students WHERE UPPER(roll_no) = UPPER(%s) LIMIT 1",
            (roll_no,),
            fetch="one",
        )
        if existing_roll:
            return False, f"Roll number '{roll_no}' is already registered."

        pw_hash = hash_password(password)
        # Insert user then student atomically using a direct connection for lastrowid chaining
        from database.db_connection import get_connection

        conn = get_connection(include_db=True)
        try:
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO users (full_name, email, password_hash, role)
                    VALUES (%s, %s, %s, 'student')
                    """,
                    (full_name, email, pw_hash),
                )
                user_id = cursor.lastrowid
                cursor.execute(
                    """
                    INSERT INTO students (
                        user_id, roll_no, full_name, email, mobile, department, batch_year
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    (user_id, roll_no, full_name, email, mobile_clean, department, int(batch_year)),
                )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

        return True, "Registration successful! You can now sign in with your email and password."
    except pymysql.err.IntegrityError:
        return False, "Email or Roll Number is already registered."
    except Exception as exc:
        return False, format_db_error(exc)


def change_password(user_id: int, current_password: str, new_password: str, confirm_password: str) -> Tuple[bool, str]:
    """Update a user's password after verifying their current password."""
    if not current_password or not new_password:
        return False, "Please fill in all password fields."
    if new_password != confirm_password:
        return False, "New password and confirmation do not match."
    ok_pw, pw_msg = validate_password_strength(new_password)
    if not ok_pw:
        return False, pw_msg

    try:
        row = execute_query(
            "SELECT password_hash FROM users WHERE user_id = %s LIMIT 1",
            (user_id,),
            fetch="one",
        )
        if not row or not verify_password(current_password, row["password_hash"]):
            return False, "Current password is incorrect."

        execute_query(
            "UPDATE users SET password_hash = %s WHERE user_id = %s",
            (hash_password(new_password), user_id),
        )
        return True, "Password updated successfully!"
    except Exception as exc:
        return False, format_db_error(exc)


def logout_user() -> None:
    """Clear authenticated user session state safely."""
    for key in ("user", "nav_page", "auth_notice"):
        st.session_state.pop(key, None)


# ---------------------------------------------------------------------------
# UI Rendering – Split SaaS Login & Registration Page
# ---------------------------------------------------------------------------
def render_auth_page() -> None:
    """Render the modern split-column Sign In / Student Registration screen."""
    left_col, right_col = st.columns([1.08, 1.0], gap="large")

    with left_col:
        st.markdown(
            """
            <div class="cc-auth-brand">
                <div>
                    <div class="cc-auth-logo">
                        <div class="cc-brand-icon" style="width:48px;height:48px;font-size:1.35rem;">CC</div>
                        <div>
                            <div style="font-size:1.35rem;font-weight:800;letter-spacing:-0.02em;color:#fff;">
                                CampusConnect
                            </div>
                            <div style="font-size:0.74rem;color:#93C5FD;letter-spacing:0.06em;text-transform:uppercase;font-weight:600;">
                                College Placement Management System
                            </div>
                        </div>
                    </div>
                    <div class="cc-auth-headline">
                        Your Complete Campus Placement Hub.
                    </div>
                    <div class="cc-auth-desc">
                        Streamline student registrations, recruiting drives, eligibility screening,
                        interview shortlisting, and placement analytics from one modern workspace.
                    </div>
                    <div class="cc-auth-feature">
                        <div class="cc-auth-feature-icon">🎯</div>
                        <div>
                            <div class="cc-auth-feature-title">Smart Eligibility Screening</div>
                            <div class="cc-auth-feature-sub">Automatically match student academics & backlogs against drive criteria.</div>
                        </div>
                    </div>
                    <div class="cc-auth-feature">
                        <div class="cc-auth-feature-icon">📄</div>
                        <div>
                            <div class="cc-auth-feature-title">Resume & Application Tracking</div>
                            <div class="cc-auth-feature-sub">PDF resume uploads with real-time status timeline from Pending to Selected.</div>
                        </div>
                    </div>
                    <div class="cc-auth-feature">
                        <div class="cc-auth-feature-icon">📊</div>
                        <div>
                            <div class="cc-auth-feature-title">Executive Placement Analytics</div>
                            <div class="cc-auth-feature-sub">Interactive dashboards, offer packages, and instant CSV placement reports.</div>
                        </div>
                    </div>
                </div>
                <div class="cc-auth-footer">
                    <span>MCA Mini Project Edition</span>
                    <span>Python · Streamlit · MySQL 8.0</span>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    with right_col:
        st.markdown(
            """
            <div style="padding: 0.4rem 0 0.7rem 0;">
                <h2 style="margin:0;color:#0F2347;font-weight:800;font-size:1.55rem;">Welcome Back</h2>
                <p style="margin:0.2rem 0 0 0;color:#64748B;font-size:0.9rem;">
                    Sign in to your account or create a new student profile to get started.
                </p>
            </div>
            """,
            unsafe_allow_html=True,
        )

        if st.session_state.get("auth_notice"):
            st.success(st.session_state.pop("auth_notice"))

        login_tab, register_tab = st.tabs(["🔐  Sign In", "🎓  Student Registration"])

        with login_tab:
            with st.form("login_form", clear_on_submit=False):
                email = st.text_input(
                    "Email Address",
                    placeholder="you@campusconnect.edu",
                    key="login_email",
                )
                password = st.text_input(
                    "Password",
                    type="password",
                    placeholder="Enter your password",
                    key="login_password",
                )
                submitted = st.form_submit_button("Sign In to CampusConnect", use_container_width=True, type="primary")

                if submitted:
                    user, msg = authenticate_user(email, password)
                    if user:
                        st.session_state["user"] = user
                        st.session_state["nav_page"] = "Dashboard"
                        st.success(msg)
                        st.rerun()
                    else:
                        st.error(msg)

            with st.expander("📋 Sample Testing Credentials", expanded=True):
                st.markdown(
                    """
                    | Role | Email | Password |
                    | :--- | :--- | :--- |
                    | **Admin / TPO** | `admin@campusconnect.edu` | `Admin@123` |
                    | **Student (Aarav)** | `aarav.sharma@student.edu` | `Student@123` |
                    | **Student (Priya)** | `priya.patel@student.edu` | `Student@123` |
                    """
                )

        with register_tab:
            with st.form("register_form", clear_on_submit=True):
                col1, col2 = st.columns(2)
                with col1:
                    full_name = st.text_input("Full Name *", placeholder="e.g., Sneha Nair")
                    roll_no = st.text_input("Roll / USN Number *", placeholder="e.g., MCA2026005")
                    department = st.selectbox(
                        "Department *",
                        ["MCA", "M.Sc CS", "M.Tech CS", "BCA", "B.Tech CSE", "B.Tech IT"],
                    )
                with col2:
                    email_reg = st.text_input("Email Address *", placeholder="sneha@student.edu")
                    mobile = st.text_input("Mobile Number (10 digits) *", placeholder="9876543210")
                    batch_year = st.number_input("Batch / Passing Year *", min_value=2024, max_value=2032, value=2026, step=1)

                pw_col1, pw_col2 = st.columns(2)
                with pw_col1:
                    pw = st.text_input("Password *", type="password", placeholder="Min 6 chars, letters + digits")
                with pw_col2:
                    pw_confirm = st.text_input("Confirm Password *", type="password", placeholder="Re-enter password")

                reg_submit = st.form_submit_button("Create Student Account", use_container_width=True, type="primary")
                if reg_submit:
                    ok, msg = register_student(
                        full_name=full_name,
                        email=email_reg,
                        mobile=mobile,
                        roll_no=roll_no,
                        department=department,
                        batch_year=int(batch_year),
                        password=pw,
                        confirm_password=pw_confirm,
                    )
                    if ok:
                        st.success(msg)
                        st.info("Switch to the **Sign In** tab to log in with your new account.")
                    else:
                        st.error(msg)

        # Quick MySQL info footer
        cfg = get_db_config(include_db=True)
        with st.expander("⚙️ Database Connection Info", expanded=False):
            st.caption(
                f"Connected to MySQL `{cfg['host']}:{cfg['port']}` · Database: `{cfg['database']}` · User: `{cfg['user']}`"
            )
            if st.button("Re-check & Initialize Tables", key="auth_init_db"):
                ok, msg = initialize_database(seed_sample_data=True)
                if ok:
                    st.success(msg)
                else:
                    st.error(msg)
