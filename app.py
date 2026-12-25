"""
CampusConnect – College Placement Management System
Main Streamlit application entry point.

Run with:
    streamlit run app.py
"""

from __future__ import annotations

import html
import os

import streamlit as st

from database.db_connection import get_db_config, test_connection
from database.setup_database import initialize_database
from modules.admin import render_admin_dashboard
from modules.applications import render_admin_applications, render_student_applications
from modules.authentication import logout_user, render_auth_page
from modules.companies import render_company_management, render_company_showcase
from modules.placements import render_drive_management, render_opportunities_page
from modules.reports import (
    render_announcements_feed,
    render_announcements_manager,
    render_reports_page,
)
from modules.student import (
    get_student_by_user_id,
    render_student_dashboard,
    render_student_profile,
    render_students_directory,
)

# ---------------------------------------------------------------------------
# Page Config & Custom CSS Loader
# ---------------------------------------------------------------------------
st.set_page_config(
    page_title="CampusConnect – College Placement Management System",
    page_icon="🎓",
    layout="wide",
    initial_sidebar_state="expanded",
)

_BASE_DIR = os.path.dirname(os.path.abspath(__file__))
_CSS_PATH = os.path.join(_BASE_DIR, "assets", "style.css")


def _load_css() -> None:
    if os.path.isfile(_CSS_PATH):
        with open(_CSS_PATH, "r", encoding="utf-8") as css_file:
            st.markdown(f"<style>{css_file.read()}</style>", unsafe_allow_html=True)


def _initials(name: str) -> str:
    parts = [p for p in (name or "U").split() if p]
    if len(parts) >= 2:
        return (parts[0][0] + parts[-1][0]).upper()
    return parts[0][:2].upper() if parts else "U"


# ---------------------------------------------------------------------------
# Graceful Database Setup / Connection Screen
# ---------------------------------------------------------------------------
def _ensure_database_ready() -> bool:
    """Ensure MySQL is reachable and tables are initialized once per session."""
    if st.session_state.get("db_ready"):
        return True

    ok, msg = initialize_database(seed_sample_data=True)
    if ok:
        st.session_state["db_ready"] = True
        st.session_state.pop("db_init_error", None)
        return True

    st.session_state["db_init_error"] = msg
    return False


def _render_db_setup_screen() -> None:
    """Display a friendly guided MySQL connection screen when DB cannot be reached."""
    cfg = get_db_config(include_db=True)
    err_msg = st.session_state.get("db_init_error", "Could not connect to MySQL 8.0 server.")

    st.markdown(
        """
        <div class="cc-hero">
            <div class="cc-hero-eyebrow">Database Setup Required</div>
            <h1 class="cc-hero-title">Connect CampusConnect to MySQL 8.0</h1>
            <p class="cc-hero-subtitle">
                Once connected, CampusConnect automatically creates the <strong>campusconnect_db</strong> schema,
                all 7 tables, and sample demo records for you.
            </p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    st.error(err_msg)

    col1, col2 = st.columns([1.15, 1.0], gap="large")
    with col1:
        st.markdown("#### Configure MySQL Connection")
        with st.form("db_config_form"):
            c1, c2 = st.columns([2, 1])
            host = c1.text_input("MySQL Host", value=cfg["host"])
            port = c2.number_input("Port", min_value=1, max_value=65535, value=int(cfg["port"]))
            c3, c4 = st.columns(2)
            user = c3.text_input("MySQL Username", value=cfg["user"])
            password = c4.text_input("MySQL Password", value=cfg["password"], type="password")
            database = st.text_input("Database Name", value=cfg["database"])
            btn = st.form_submit_button("Test Connection & Initialize Database", type="primary", use_container_width=True)

            if btn:
                st.session_state["db_config_override"] = {
                    "host": host.strip(),
                    "port": int(port),
                    "user": user.strip(),
                    "password": password,
                    "database": database.strip() or "campusconnect_db",
                }
                ok_srv, srv_msg = test_connection(include_db=False)
                if not ok_srv:
                    st.error(srv_msg)
                else:
                    ok_init, init_msg = initialize_database(seed_sample_data=True)
                    if ok_init:
                        st.session_state["db_ready"] = True
                        st.session_state.pop("db_init_error", None)
                        st.success(f"{srv_msg} {init_msg}")
                        st.rerun()
                    else:
                        st.error(init_msg)

    with col2:
        st.markdown("#### Quick Setup Checklist")
        st.markdown(
            """
            1. **Install & Start MySQL 8.0** (MySQL Installer / XAMPP / MySQL Service).
            2. Verify the **root** password (or create a dedicated MySQL user).
            3. Enter your credentials in the form on the left **or** copy `.env.example` to `.env` and fill in:
               ```env
               DB_HOST=localhost
               DB_PORT=3306
               DB_USER=root
               DB_PASSWORD=your_mysql_password
               DB_NAME=campusconnect_db
               ```
            4. Click **Test Connection & Initialize Database** to create all tables and sample data automatically.
            """
        )


# ---------------------------------------------------------------------------
# Sidebar Navigation Definitions
# ---------------------------------------------------------------------------
_ADMIN_NAV = [
    ("Dashboard", "📊  Dashboard"),
    ("Students", "🎓  Students"),
    ("Companies", "🏢  Companies"),
    ("Placement Drives", "🚀  Placement Drives"),
    ("Applications", "📋  Applications"),
    ("Reports & Analytics", "📈  Reports & Analytics"),
    ("Announcements", "📢  Announcements"),
]

_STUDENT_NAV = [
    ("Dashboard", "🏠  Dashboard"),
    ("My Profile", "👤  My Profile"),
    ("Placement Drives", "🚀  Placement Drives"),
    ("My Applications", "📝  My Applications"),
    ("Companies", "🏢  Companies"),
    ("Announcements", "📢  Announcements"),
]


def _render_sidebar(user: dict) -> str:
    """Render the dark-navy SaaS sidebar and return the active canonical page name."""
    role = user.get("role", "student")
    nav_items = _ADMIN_NAV if role == "admin" else _STUDENT_NAV
    page_to_label = dict(nav_items)
    label_to_page = {label: page for page, label in nav_items}
    valid_pages = [page for page, _ in nav_items]

    if st.session_state.get("nav_page") not in valid_pages:
        st.session_state["nav_page"] = "Dashboard"

    radio_key = f"sidebar_nav_{role}"
    target_label = page_to_label[st.session_state["nav_page"]]
    if st.session_state.get(radio_key) != target_label:
        st.session_state[radio_key] = target_label

    def _on_nav_change() -> None:
        chosen = st.session_state.get(radio_key)
        if chosen in label_to_page:
            st.session_state["nav_page"] = label_to_page[chosen]

    role_label = "Placement Officer" if role == "admin" else "Student Portal"
    user_name = user.get("full_name", "User")
    avatar_text = _initials(user_name)

    with st.sidebar:
        st.markdown(
            """
            <div class="cc-sidebar-brand">
                <div class="cc-brand-icon">CC</div>
                <div>
                    <div class="cc-brand-name">CampusConnect</div>
                    <div class="cc-brand-sub">Placement Portal</div>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        st.markdown(
            f"""
            <div class="cc-sidebar-user">
                <div class="cc-avatar">{html.escape(avatar_text)}</div>
                <div class="cc-user-meta">
                    <div class="cc-user-name">{html.escape(user_name)}</div>
                    <span class="cc-role-pill">{role_label}</span>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        st.markdown(
            "<div style='font-size:0.7rem;font-weight:700;color:#93C5FD;letter-spacing:0.08em;text-transform:uppercase;margin:0.2rem 0 0.45rem 0.25rem;'>Navigation</div>",
            unsafe_allow_html=True,
        )

        st.radio(
            "Navigation Menu",
            options=[label for _, label in nav_items],
            key=radio_key,
            on_change=_on_nav_change,
            label_visibility="collapsed",
        )

        st.markdown("<div style='height:1.4rem'></div>", unsafe_allow_html=True)
        st.markdown("---")
        if st.button("🚪  Sign Out", use_container_width=True, key="sidebar_logout_btn"):
            logout_user()
            st.rerun()

        st.markdown(
            "<div style='text-align:center;font-size:0.72rem;color:#94A3B8;margin-top:0.8rem;'>CampusConnect v1.0 · MCA Project</div>",
            unsafe_allow_html=True,
        )

    return st.session_state["nav_page"]


# ---------------------------------------------------------------------------
# Main Application Router
# ---------------------------------------------------------------------------
def main() -> None:
    _load_css()

    if not _ensure_database_ready():
        _render_db_setup_screen()
        return

    user = st.session_state.get("user")
    if not user:
        render_auth_page()
        return

    page = _render_sidebar(user)
    role = user.get("role", "student")

    if role == "admin":
        if page == "Dashboard":
            render_admin_dashboard(user)
        elif page == "Students":
            render_students_directory()
        elif page == "Companies":
            render_company_management()
        elif page == "Placement Drives":
            render_drive_management(user["user_id"])
        elif page == "Applications":
            render_admin_applications(user["user_id"])
        elif page == "Reports & Analytics":
            render_reports_page()
        elif page == "Announcements":
            render_announcements_manager(user["user_id"])
    else:
        student = get_student_by_user_id(user["user_id"])
        if not student:
            st.error("Your student profile record could not be located. Please contact the Placement Officer.")
            if st.button("Sign Out"):
                logout_user()
                st.rerun()
            return

        if page == "Dashboard":
            render_student_dashboard(student)
        elif page == "My Profile":
            render_student_profile(student)
        elif page == "Placement Drives":
            render_opportunities_page(student)
        elif page == "My Applications":
            render_student_applications(student["student_id"])
        elif page == "Companies":
            render_company_showcase()
        elif page == "Announcements":
            render_announcements_feed()


if __name__ == "__main__":
    main()
