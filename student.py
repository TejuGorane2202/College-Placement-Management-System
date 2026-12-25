"""
Student profile, dashboard, PDF resume upload, and Admin student directory module.
"""

from __future__ import annotations

import html
import os
import re
from datetime import date
from typing import Any, Optional, Tuple

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from database.db_connection import execute_query, format_db_error
from modules.authentication import (
    change_password,
    normalize_mobile,
    validate_mobile,
    validate_percentage,
)

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_UPLOAD_DIR = os.path.join(_PROJECT_ROOT, "uploads")
_MAX_RESUME_BYTES = 5 * 1024 * 1024  # 5 MB


# ---------------------------------------------------------------------------
# Database & File Helpers
# ---------------------------------------------------------------------------
def get_student_by_user_id(user_id: int) -> Optional[dict[str, Any]]:
    """Fetch a student's complete profile record by users.user_id."""
    return execute_query(
        "SELECT * FROM students WHERE user_id = %s LIMIT 1",
        (user_id,),
        fetch="one",
    )


def get_all_students(
    search: str = "",
    department: str = "All",
    min_mca_pct: float = 0.0,
    placement_filter: str = "All",
) -> list[dict[str, Any]]:
    """Fetch all registered students with application & placement summaries."""
    clauses: list[str] = []
    params: list[Any] = []

    if search.strip():
        like = f"%{search.strip()}%"
        clauses.append("(s.full_name LIKE %s OR s.roll_no LIKE %s OR s.email LIKE %s OR s.skills LIKE %s)")
        params.extend([like, like, like, like])
    if department and department != "All":
        clauses.append("s.department = %s")
        params.append(department)
    if min_mca_pct > 0:
        clauses.append("COALESCE(s.mca_pct, 0) >= %s")
        params.append(float(min_mca_pct))

    having_clause = ""
    if placement_filter == "Placed Only":
        having_clause = "HAVING offers_count > 0"
    elif placement_filter == "Unplaced Only":
        having_clause = "HAVING offers_count = 0"

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    query = f"""
        SELECT s.*,
               COUNT(DISTINCT a.application_id) AS total_applications,
               SUM(CASE WHEN a.status = 'Shortlisted' THEN 1 ELSE 0 END) AS shortlisted_count,
               SUM(CASE WHEN a.status = 'Selected' THEN 1 ELSE 0 END) AS offers_count,
               MAX(CASE WHEN a.status = 'Selected' THEN d.salary_package ELSE NULL END) AS best_package
        FROM students s
        LEFT JOIN applications a ON a.student_id = s.student_id
        LEFT JOIN placement_drives d ON d.drive_id = a.drive_id
        {where_sql}
        GROUP BY s.student_id
        {having_clause}
        ORDER BY s.full_name ASC
    """
    return execute_query(query, params, fetch="all") or []


def calculate_profile_completion(student: dict[str, Any]) -> Tuple[int, list[str], list[str]]:
    """Compute profile completion percentage and lists of completed/missing fields."""
    checks = [
        ("Full Name", bool(student.get("full_name"))),
        ("Mobile Number", bool(student.get("mobile"))),
        ("Date of Birth", bool(student.get("dob"))),
        ("Gender", bool(student.get("gender"))),
        ("Address", bool(student.get("address"))),
        ("10th Percentage", student.get("tenth_pct") is not None),
        ("12th Percentage", student.get("twelfth_pct") is not None),
        ("Graduation Percentage", student.get("grad_pct") is not None),
        ("MCA Percentage", student.get("mca_pct") is not None),
        ("Skills & Tech Stack", bool((student.get("skills") or "").strip())),
        ("Short Bio / Summary", bool((student.get("bio") or "").strip())),
        ("PDF Resume Uploaded", bool(student.get("resume_path"))),
    ]
    completed = [label for label, ok in checks if ok]
    missing = [label for label, ok in checks if not ok]
    pct = round((len(completed) / len(checks)) * 100) if checks else 0
    return pct, completed, missing


def update_personal_info(
    student_id: int,
    user_id: int,
    full_name: str,
    mobile: str,
    dob: Optional[date],
    gender: str,
    address: str,
    department: str,
    batch_year: int,
) -> Tuple[bool, str]:
    """Validate and update student personal information."""
    full_name = (full_name or "").strip()
    mobile_clean = normalize_mobile(mobile)
    if len(full_name) < 2:
        return False, "Full name must be at least 2 characters."
    if not validate_mobile(mobile_clean):
        return False, "Please enter a valid 10-digit mobile number starting with 6–9."

    try:
        execute_query(
            """
            UPDATE students
            SET full_name = %s, mobile = %s, dob = %s, gender = %s,
                address = %s, department = %s, batch_year = %s
            WHERE student_id = %s
            """,
            (
                full_name,
                mobile_clean,
                dob,
                gender or None,
                (address or "").strip() or None,
                department,
                int(batch_year),
                student_id,
            ),
        )
        execute_query(
            "UPDATE users SET full_name = %s WHERE user_id = %s",
            (full_name, user_id),
        )
        # Keep session display name in sync
        if "user" in st.session_state:
            st.session_state["user"]["full_name"] = full_name
            st.session_state["user"]["department"] = department
            st.session_state["user"]["batch_year"] = int(batch_year)
        return True, "Personal information updated successfully!"
    except Exception as exc:
        return False, format_db_error(exc)


def update_academic_details(
    student_id: int,
    tenth_pct: Optional[float],
    twelfth_pct: Optional[float],
    grad_pct: Optional[float],
    mca_pct: Optional[float],
    backlogs: int,
) -> Tuple[bool, str]:
    """Validate and save academic percentages and backlog count."""
    for label, val in [
        ("10th", tenth_pct),
        ("12th", twelfth_pct),
        ("Graduation", grad_pct),
        ("MCA", mca_pct),
    ]:
        if not validate_percentage(val):
            return False, f"{label} percentage must be between 0 and 100."
    if int(backlogs) < 0:
        return False, "Active backlogs cannot be negative."

    try:
        execute_query(
            """
            UPDATE students
            SET tenth_pct = %s, twelfth_pct = %s, grad_pct = %s, mca_pct = %s, backlogs = %s
            WHERE student_id = %s
            """,
            (
                round(float(tenth_pct), 2) if tenth_pct is not None else None,
                round(float(twelfth_pct), 2) if twelfth_pct is not None else None,
                round(float(grad_pct), 2) if grad_pct is not None else None,
                round(float(mca_pct), 2) if mca_pct is not None else None,
                int(backlogs),
                student_id,
            ),
        )
        return True, "Academic details saved successfully!"
    except Exception as exc:
        return False, format_db_error(exc)


def update_skills_and_bio(student_id: int, skills: str, bio: str) -> Tuple[bool, str]:
    """Update technical skills and career summary."""
    try:
        execute_query(
            "UPDATE students SET skills = %s, bio = %s WHERE student_id = %s",
            ((skills or "").strip() or None, (bio or "").strip() or None, student_id),
        )
        return True, "Skills and summary updated successfully!"
    except Exception as exc:
        return False, format_db_error(exc)


def save_resume_file(student: dict[str, Any], uploaded_file) -> Tuple[bool, str]:
    """
    Validate and save a PDF resume upload to uploads/ and record its path in MySQL.
    Checks file extension, PDF magic header bytes (%PDF-), and max file size (5 MB).
    """
    if uploaded_file is None:
        return False, "Please select a PDF file to upload."

    original_name = os.path.basename(uploaded_file.name or "")
    if not original_name.lower().endswith(".pdf"):
        return False, "Only PDF (.pdf) files are allowed for resume uploads."

    content = uploaded_file.getvalue()
    if len(content) == 0:
        return False, "The uploaded file appears to be empty."
    if len(content) > _MAX_RESUME_BYTES:
        return False, "File size exceeds the 5 MB limit. Please upload a smaller PDF."
    if not content.startswith(b"%PDF-"):
        return False, "Invalid PDF file content. Please export a genuine PDF document."

    os.makedirs(_UPLOAD_DIR, exist_ok=True)
    safe_roll = re.sub(r"[^A-Za-z0-9_-]", "_", student.get("roll_no") or f"student_{student['student_id']}")
    filename = f"{safe_roll}_resume.pdf"
    abs_path = os.path.join(_UPLOAD_DIR, filename)
    rel_path = os.path.join("uploads", filename)

    try:
        with open(abs_path, "wb") as f:
            f.write(content)
        execute_query(
            "UPDATE students SET resume_path = %s, resume_name = %s WHERE student_id = %s",
            (rel_path, original_name[:180], student["student_id"]),
        )
        return True, f"Resume '{original_name}' uploaded successfully!"
    except Exception as exc:
        return False, format_db_error(exc)


# ---------------------------------------------------------------------------
# Student Dashboard UI
# ---------------------------------------------------------------------------
def render_student_dashboard(student: dict[str, Any]) -> None:
    """Render the personalized Student Dashboard."""
    from modules.applications import get_student_applications
    from modules.placements import check_student_eligibility, get_all_drives
    from modules.reports import get_announcements

    pct, _, missing = calculate_profile_completion(student)
    active_drives = get_all_drives(status="Active")
    eligible_drives = [d for d in active_drives if check_student_eligibility(student, d)[0]]
    my_apps = get_student_applications(student["student_id"])
    announcements = get_announcements(limit=4)

    status_counts = {"Pending": 0, "Shortlisted": 0, "Selected": 0, "Rejected": 0}
    for app in my_apps:
        status_counts[app["status"]] = status_counts.get(app["status"], 0) + 1

    first_name = (student.get("full_name") or "Student").split()[0]
    st.markdown(
        f"""
        <div class="cc-hero">
            <div class="cc-hero-eyebrow">{html.escape(student.get('department', 'MCA'))} · Batch {student.get('batch_year', 2026)} · {html.escape(student.get('roll_no', ''))}</div>
            <h1 class="cc-hero-title">Welcome back, {html.escape(first_name)}! 👋</h1>
            <p class="cc-hero-subtitle">
                Stay on top of eligible campus placement drives, monitor your applications, and keep your profile 100% recruiter-ready.
            </p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # Profile completion banner
    st.markdown(
        f"""
        <div class="cc-progress-box">
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:0.35rem;">
                <span style="font-weight:700;color:#0F2347;font-size:0.95rem;">Profile Completion</span>
                <span style="font-weight:800;color:{'#16A34A' if pct == 100 else '#2563EB'};font-size:0.95rem;">{pct}%</span>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    st.progress(pct / 100.0)
    if missing:
        st.caption(f"Complete these items in **My Profile** to unlock more drives: {', '.join(missing[:5])}" + ("..." if len(missing) > 5 else ""))
    else:
        st.caption("🎉 Awesome! Your profile is 100% complete and ready for recruiters.")

    # KPI Cards
    c1, c2, c3, c4 = st.columns(4)
    kpis = [
        (c1, "Profile Complete", f"{pct}%", "🎯", "#2563EB", "#DBEAFE", f"{len(missing)} field(s) remaining"),
        (c2, "Available Drives", str(len(active_drives)), "💼", "#0EA5E9", "#E0F2FE", f"{len(eligible_drives)} eligible for you"),
        (c3, "Applications Sent", str(len(my_apps)), "📝", "#7C3AED", "#EDE9FE", f"{status_counts['Pending']} pending review"),
        (c4, "Offers / Shortlists", str(status_counts["Selected"] + status_counts["Shortlisted"]), "🏆", "#16A34A", "#DCFCE7", f"{status_counts['Selected']} selected offer(s)"),
    ]
    for col, label, val, icon, accent, bg, sub in kpis:
        with col:
            st.markdown(
                f"""
                <div class="cc-metric-card" style="--accent:{accent};--icon-bg:{bg};">
                    <div class="cc-metric-top">
                        <span class="cc-metric-label">{label}</span>
                        <span class="cc-metric-icon">{icon}</span>
                    </div>
                    <div class="cc-metric-value">{val}</div>
                    <div class="cc-metric-sub">{sub}</div>
                </div>
                """,
                unsafe_allow_html=True,
            )

    left_col, right_col = st.columns([1.05, 1.0], gap="large")

    with left_col:
        st.markdown(
            '<div class="cc-section-header"><h3 class="cc-section-title">📊 Application Status Overview</h3></div>',
            unsafe_allow_html=True,
        )
        if my_apps:
            fig = go.Figure(
                data=[
                    go.Pie(
                        labels=list(status_counts.keys()),
                        values=list(status_counts.values()),
                        hole=0.58,
                        marker=dict(colors=["#F59E0B", "#2563EB", "#16A34A", "#DC2626"]),
                        textinfo="label+value",
                        textfont=dict(size=12),
                    )
                ]
            )
            fig.update_layout(
                margin=dict(t=16, b=16, l=16, r=16),
                height=290,
                paper_bgcolor="#FFFFFF",
                plot_bgcolor="#FFFFFF",
                showlegend=True,
                legend=dict(orientation="h", yanchor="bottom", y=-0.12, xanchor="center", x=0.5),
            )
            st.plotly_chart(fig, use_container_width=True)
        else:
            st.markdown(
                """
                <div class="cc-empty-state">
                    <div class="cc-empty-title">No applications submitted yet</div>
                    Browse active drives and submit your first application!
                </div>
                """,
                unsafe_allow_html=True,
            )

        st.markdown(
            '<div class="cc-section-header"><h3 class="cc-section-title">🚀 Recommended Eligible Drives</h3></div>',
            unsafe_allow_html=True,
        )
        if eligible_drives:
            for d in eligible_drives[:3]:
                dl = d["deadline"].strftime("%d %b %Y") if d.get("deadline") else "—"
                st.markdown(
                    f"""
                    <div class="cc-item-card" style="padding:0.9rem 1.1rem;">
                        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
                            <div>
                                <div style="font-weight:700;color:#0F2347;">{html.escape(d['job_role'])}</div>
                                <div style="font-size:0.8rem;color:#64748B;">🏢 {html.escape(d['company_name'])} · Apply by {dl}</div>
                            </div>
                            <span class="cc-package">₹{float(d['salary_package']):.2f} LPA</span>
                        </div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
            if st.button("Explore All Placement Drives →", type="primary", use_container_width=True):
                st.session_state["nav_page"] = "Placement Drives"
                st.rerun()
        else:
            st.info("No eligible active drives right now. Keep your academic profile updated!")

    with right_col:
        st.markdown(
            '<div class="cc-section-header"><h3 class="cc-section-title">📢 Recent Announcements</h3></div>',
            unsafe_allow_html=True,
        )
        if not announcements:
            st.info("No announcements posted yet.")
        else:
            for ann in announcements:
                pin = "📌 " if ann.get("is_pinned") else ""
                cls = "cc-item-card pinned" if ann.get("is_pinned") else "cc-item-card"
                dt = ann["created_at"].strftime("%d %b %Y") if ann.get("created_at") else ""
                st.markdown(
                    f"""
                    <div class="{cls}" style="padding:0.95rem 1.15rem;">
                        <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap;">
                            <span style="font-weight:700;color:#0F2347;font-size:0.94rem;">{pin}{html.escape(ann['title'])}</span>
                            <span class="cc-badge cc-badge-info">{html.escape(ann['category'])}</span>
                        </div>
                        <div style="font-size:0.83rem;color:#334155;margin-top:0.4rem;line-height:1.45;">
                            {html.escape(ann['message'])}
                        </div>
                        <div style="font-size:0.74rem;color:#94A3B8;margin-top:0.4rem;">Posted {dt}</div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
            if st.button("View All Announcements", use_container_width=True):
                st.session_state["nav_page"] = "Announcements"
                st.rerun()


# ---------------------------------------------------------------------------
# Student Profile Editor UI
# ---------------------------------------------------------------------------
def render_student_profile(student: dict[str, Any]) -> None:
    """Render tabbed Student Profile Management screen."""
    pct, _, missing = calculate_profile_completion(student)
    st.markdown(
        f"""
        <div class="cc-hero">
            <div class="cc-hero-eyebrow">Student Profile · {pct}% Complete</div>
            <h1 class="cc-hero-title">{html.escape(student['full_name'])}</h1>
            <p class="cc-hero-subtitle">
                Roll No: <strong>{html.escape(student['roll_no'])}</strong> &nbsp;·&nbsp;
                {html.escape(student['email'])} &nbsp;·&nbsp; {html.escape(student['department'])} ({student['batch_year']})
            </p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    t_personal, t_academic, t_skills, t_security = st.tabs(
        ["👤  Personal Info", "🎓  Academic Details", "📄  Skills & Resume", "🔒  Security"]
    )

    with t_personal:
        depts = ["MCA", "M.Sc CS", "M.Tech CS", "BCA", "B.Tech CSE", "B.Tech IT"]
        genders = ["", "Male", "Female", "Other", "Prefer not to say"]
        dept_idx = depts.index(student["department"]) if student.get("department") in depts else 0
        gen_idx = genders.index(student["gender"]) if student.get("gender") in genders else 0

        with st.form("personal_info_form"):
            c1, c2 = st.columns(2)
            with c1:
                full_name = st.text_input("Full Name *", value=student.get("full_name") or "")
                mobile = st.text_input("Mobile Number (10 digits) *", value=student.get("mobile") or "")
                dob = st.date_input(
                    "Date of Birth",
                    value=student.get("dob") or date(2002, 1, 1),
                    min_value=date(1985, 1, 1),
                    max_value=date(2012, 12, 31),
                )
            with c2:
                gender = st.selectbox("Gender", genders, index=gen_idx)
                department = st.selectbox("Department *", depts, index=dept_idx)
                batch_year = st.number_input("Batch Year *", 2024, 2032, int(student.get("batch_year") or 2026), 1)
            address = st.text_area("Current Address", value=student.get("address") or "")
            if st.form_submit_button("Save Personal Information", type="primary", use_container_width=True):
                ok, msg = update_personal_info(
                    student["student_id"], student["user_id"], full_name, mobile, dob, gender, address, department, int(batch_year)
                )
                (st.success if ok else st.error)(msg)
                if ok:
                    st.rerun()

    with t_academic:
        st.caption("Enter your academic percentages (0.00 to 100.00). These are used automatically to verify placement drive eligibility.")
        with st.form("academic_form"):
            c1, c2 = st.columns(2)
            with c1:
                tenth = st.number_input("10th / SSLC Percentage (%)", 0.0, 100.0, float(student["tenth_pct"]) if student.get("tenth_pct") is not None else 0.0, 0.1)
                grad = st.number_input("Graduation Percentage (%)", 0.0, 100.0, float(student["grad_pct"]) if student.get("grad_pct") is not None else 0.0, 0.1)
            with c2:
                twelfth = st.number_input("12th / PUC Percentage (%)", 0.0, 100.0, float(student["twelfth_pct"]) if student.get("twelfth_pct") is not None else 0.0, 0.1)
                mca = st.number_input("MCA Aggregate Percentage (%)", 0.0, 100.0, float(student["mca_pct"]) if student.get("mca_pct") is not None else 0.0, 0.1)
            backlogs = st.number_input("Current Active Backlogs", 0, 20, int(student.get("backlogs") or 0), 1)

            if st.form_submit_button("Save Academic Details", type="primary", use_container_width=True):
                ok, msg = update_academic_details(student["student_id"], tenth, twelfth, grad, mca, int(backlogs))
                (st.success if ok else st.error)(msg)
                if ok:
                    st.rerun()

    with t_skills:
        with st.form("skills_bio_form"):
            skills = st.text_input(
                "Technical Skills (comma-separated)",
                value=student.get("skills") or "",
                placeholder="Python, Java, SQL, React, Docker, Machine Learning",
            )
            bio = st.text_area(
                "Career Summary / Bio",
                value=student.get("bio") or "",
                placeholder="Write a concise 2-3 sentence summary highlighting your strengths and projects...",
            )
            if st.form_submit_button("Save Skills & Summary", type="primary", use_container_width=True):
                ok, msg = update_skills_and_bio(student["student_id"], skills, bio)
                (st.success if ok else st.error)(msg)
                if ok:
                    st.rerun()

        if student.get("skills"):
            tags_html = "".join(
                f'<span class="cc-tag">{html.escape(s.strip())}</span>'
                for s in student["skills"].split(",")
                if s.strip()
            )
            st.markdown(f'<div style="margin-bottom:1rem;"><strong style="font-size:0.85rem;color:#0F2347;">Skill Tags Preview:</strong><div class="cc-tags">{tags_html}</div></div>', unsafe_allow_html=True)

        st.markdown("---")
        st.markdown("#### 📄 Resume Upload (PDF Only, max 5 MB)")
        if student.get("resume_path"):
            full_path = os.path.join(_PROJECT_ROOT, student["resume_path"])
            st.success(f"Current resume on file: **{student.get('resume_name') or 'resume.pdf'}**")
            if os.path.isfile(full_path):
                with open(full_path, "rb") as rf:
                    st.download_button(
                        "⬇️ Download Current Resume",
                        data=rf.read(),
                        file_name=student.get("resume_name") or "resume.pdf",
                        mime="application/pdf",
                    )

        uploaded = st.file_uploader("Upload new PDF resume", type=["pdf"], accept_multiple_files=False)
        if st.button("Upload Resume", type="primary", disabled=uploaded is None):
            ok, msg = save_resume_file(student, uploaded)
            (st.success if ok else st.error)(msg)
            if ok:
                st.rerun()

    with t_security:
        st.markdown("#### Change Account Password")
        with st.form("change_pw_form", clear_on_submit=True):
            curr_pw = st.text_input("Current Password", type="password")
            new_pw = st.text_input("New Password", type="password", placeholder="Min 6 chars with letters and numbers")
            conf_pw = st.text_input("Confirm New Password", type="password")
            if st.form_submit_button("Update Password", type="primary", use_container_width=True):
                ok, msg = change_password(student["user_id"], curr_pw, new_pw, conf_pw)
                (st.success if ok else st.error)(msg)


# ---------------------------------------------------------------------------
# Admin UI – Registered Students Directory
# ---------------------------------------------------------------------------
def render_students_directory() -> None:
    """Render Admin searchable & filterable view of all registered students."""
    st.markdown(
        """
        <div class="cc-hero">
            <div class="cc-hero-eyebrow">Student Records</div>
            <h1 class="cc-hero-title">Registered Students</h1>
            <p class="cc-hero-subtitle">
                Inspect student academic records, technical skills, uploaded resumes, and placement outcomes.
            </p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    f1, f2, f3, f4 = st.columns([2.0, 1.0, 1.0, 1.1])
    with f1:
        search = st.text_input("Search students", placeholder="Search name, roll no, email, or skill...", label_visibility="collapsed")
    with f2:
        dept = st.selectbox("Department", ["All", "MCA", "M.Sc CS", "M.Tech CS", "BCA", "B.Tech CSE", "B.Tech IT"], label_visibility="collapsed")
    with f3:
        min_mca = st.number_input("Min MCA %", 0.0, 100.0, 0.0, 5.0, label_visibility="collapsed", help="Minimum MCA % filter")
    with f4:
        pl_filter = st.selectbox("Placement Status", ["All", "Placed Only", "Unplaced Only"], label_visibility="collapsed")

    students = get_all_students(search=search, department=dept, min_mca_pct=min_mca, placement_filter=pl_filter)

    if not students:
        st.markdown(
            """
            <div class="cc-empty-state">
                <div class="cc-empty-title">No students match the selected filters</div>
                Adjust the search bar or filter controls to see registered students.
            </div>
            """,
            unsafe_allow_html=True,
        )
        return

    st.caption(f"Showing **{len(students)}** registered student(s)")
    df = pd.DataFrame(
        [
            {
                "Roll No": s["roll_no"],
                "Full Name": s["full_name"],
                "Department": s["department"],
                "Batch": s["batch_year"],
                "10th %": float(s["tenth_pct"]) if s.get("tenth_pct") is not None else None,
                "12th %": float(s["twelfth_pct"]) if s.get("twelfth_pct") is not None else None,
                "Grad %": float(s["grad_pct"]) if s.get("grad_pct") is not None else None,
                "MCA %": float(s["mca_pct"]) if s.get("mca_pct") is not None else None,
                "Backlogs": int(s.get("backlogs") or 0),
                "Applications": int(s.get("total_applications") or 0),
                "Offers": int(s.get("offers_count") or 0),
                "Status": "Placed" if int(s.get("offers_count") or 0) > 0 else "Unplaced",
            }
            for s in students
        ]
    )
    st.dataframe(df, use_container_width=True, hide_index=True)

    st.markdown("#### Detailed Student Profiles")
    for s in students:
        offers = int(s.get("offers_count") or 0)
        badge = f"✅ Placed ({offers} offer{'s' if offers > 1 else ''})" if offers > 0 else "⏳ Unplaced"
        with st.expander(f"{s['full_name']} ({s['roll_no']}) · {s['department']} · {badge}"):
            c1, c2 = st.columns([1.4, 1.0])
            with c1:
                st.write(f"**Email:** {s['email']}  |  **Mobile:** {s['mobile']}")
                st.write(
                    f"**Academics:** 10th: {s.get('tenth_pct') or '—'}% · 12th: {s.get('twelfth_pct') or '—'}% · "
                    f"Grad: {s.get('grad_pct') or '—'}% · MCA: {s.get('mca_pct') or '—'}% · Backlogs: {s.get('backlogs', 0)}"
                )
                st.write(f"**Skills:** {s.get('skills') or 'Not specified'}")
                if s.get("bio"):
                    st.write(f"**Bio:** {s['bio']}")
            with c2:
                pct, _, _ = calculate_profile_completion(s)
                st.write(f"**Profile Completion:** {pct}%")
                st.write(f"**Applications:** {int(s.get('total_applications') or 0)}  |  **Shortlisted:** {int(s.get('shortlisted_count') or 0)}")
                if s.get("best_package"):
                    st.write(f"**Highest Offer:** ₹{float(s['best_package']):.2f} LPA")
                if s.get("resume_path"):
                    full_path = os.path.join(_PROJECT_ROOT, s["resume_path"])
                    if os.path.isfile(full_path):
                        with open(full_path, "rb") as rf:
                            st.download_button(
                                "📄 Download Resume PDF",
                                data=rf.read(),
                                file_name=s.get("resume_name") or f"{s['roll_no']}_resume.pdf",
                                mime="application/pdf",
                                key=f"adm_stu_res_{s['student_id']}",
                            )
                else:
                    st.caption("No resume uploaded yet.")
