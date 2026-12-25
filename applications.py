"""
Job applications and status history tracking module for CampusConnect.
Prevents duplicate applications and records every status transition for auditability.
"""

from __future__ import annotations

import html
import os
from typing import Any, Optional, Tuple

import pandas as pd
import pymysql
import streamlit as st

from database.db_connection import execute_query, format_db_error, get_connection
from modules.placements import check_student_eligibility, get_drive_by_id

VALID_STATUSES = ("Pending", "Shortlisted", "Selected", "Rejected")
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# ---------------------------------------------------------------------------
# Database Operations
# ---------------------------------------------------------------------------
def get_student_applied_drive_map(student_id: int) -> dict[int, str]:
    """Return {drive_id: status} for all drives the student has already applied to."""
    rows = execute_query(
        "SELECT drive_id, status FROM applications WHERE student_id = %s",
        (student_id,),
        fetch="all",
    ) or []
    return {int(r["drive_id"]): str(r["status"]) for r in rows}


def apply_for_drive(student_id: int, drive_id: int, user_id: Optional[int] = None) -> Tuple[bool, str]:
    """Submit a student application with duplicate and eligibility validation."""
    try:
        student = execute_query("SELECT * FROM students WHERE student_id = %s LIMIT 1", (student_id,), fetch="one")
        if not student:
            return False, "Student profile not found."

        drive = get_drive_by_id(drive_id)
        if not drive:
            return False, "Selected placement drive no longer exists."

        existing = execute_query(
            "SELECT application_id, status FROM applications WHERE student_id = %s AND drive_id = %s LIMIT 1",
            (student_id, drive_id),
            fetch="one",
        )
        if existing:
            return False, f"You have already applied for this drive (status: {existing['status']})."

        is_elig, reasons = check_student_eligibility(student, drive)
        if not is_elig:
            return False, "Not eligible to apply: " + "; ".join(reasons)

        conn = get_connection(include_db=True)
        try:
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO applications (student_id, drive_id, status, remarks)
                    VALUES (%s, %s, 'Pending', 'Application submitted by student.')
                    """,
                    (student_id, drive_id),
                )
                app_id = cursor.lastrowid
                cursor.execute(
                    """
                    INSERT INTO application_status_history (
                        application_id, old_status, new_status, remarks, changed_by
                    ) VALUES (%s, NULL, 'Pending', 'Application submitted by student.', %s)
                    """,
                    (app_id, user_id),
                )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

        return True, f"Application submitted for {drive['job_role']} at {drive['company_name']}!"
    except pymysql.err.IntegrityError:
        return False, "Duplicate application prevented: you have already applied to this drive."
    except Exception as exc:
        return False, format_db_error(exc)


def get_student_applications(student_id: int, status_filter: str = "All") -> list[dict[str, Any]]:
    """Fetch all applications submitted by a specific student."""
    clauses = ["a.student_id = %s"]
    params: list[Any] = [student_id]
    if status_filter and status_filter != "All":
        clauses.append("a.status = %s")
        params.append(status_filter)

    query = f"""
        SELECT a.*,
               d.job_role, d.job_type, d.location, d.salary_package,
               d.deadline, d.drive_date, d.status AS drive_status,
               c.company_name, c.industry
        FROM applications a
        INNER JOIN placement_drives d ON d.drive_id = a.drive_id
        INNER JOIN companies c ON c.company_id = d.company_id
        WHERE {' AND '.join(clauses)}
        ORDER BY a.applied_at DESC
    """
    return execute_query(query, params, fetch="all") or []


def get_all_applications(
    search: str = "",
    status: str = "All",
    company_name: str = "All",
    drive_id: Optional[int] = None,
) -> list[dict[str, Any]]:
    """Fetch all applications with student, company, and drive details for Admin review."""
    clauses: list[str] = []
    params: list[Any] = []

    if search.strip():
        like = f"%{search.strip()}%"
        clauses.append("(s.full_name LIKE %s OR s.roll_no LIKE %s OR s.email LIKE %s OR d.job_role LIKE %s OR c.company_name LIKE %s)")
        params.extend([like, like, like, like, like])
    if status and status != "All":
        clauses.append("a.status = %s")
        params.append(status)
    if company_name and company_name != "All":
        clauses.append("c.company_name = %s")
        params.append(company_name)
    if drive_id:
        clauses.append("a.drive_id = %s")
        params.append(drive_id)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    query = f"""
        SELECT a.*,
               s.full_name AS student_name, s.roll_no, s.email AS student_email,
               s.mobile, s.department, s.batch_year, s.mca_pct, s.grad_pct,
               s.backlogs, s.skills, s.resume_path, s.resume_name,
               d.job_role, d.salary_package, d.drive_date,
               c.company_name
        FROM applications a
        INNER JOIN students s ON s.student_id = a.student_id
        INNER JOIN placement_drives d ON d.drive_id = a.drive_id
        INNER JOIN companies c ON c.company_id = d.company_id
        {where_sql}
        ORDER BY a.updated_at DESC, a.application_id DESC
    """
    return execute_query(query, params, fetch="all") or []


def update_application_status(
    application_id: int,
    new_status: str,
    admin_user_id: int,
    remarks: str = "",
) -> Tuple[bool, str]:
    """Update an application's status and append an audit entry to application_status_history."""
    if new_status not in VALID_STATUSES:
        return False, f"Invalid status '{new_status}'."

    clean_remarks = (remarks or "").strip() or f"Status updated to {new_status} by Placement Officer."
    conn = None
    try:
        conn = get_connection(include_db=True)
        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT status FROM applications WHERE application_id = %s LIMIT 1",
                (application_id,),
            )
            current = cursor.fetchone()
            if not current:
                return False, "Application record not found."
            old_status = current["status"]
            if old_status == new_status and not remarks.strip():
                return False, f"Application is already marked as '{new_status}'."

            cursor.execute(
                """
                UPDATE applications
                SET status = %s, remarks = %s
                WHERE application_id = %s
                """,
                (new_status, clean_remarks, application_id),
            )
            cursor.execute(
                """
                INSERT INTO application_status_history (
                    application_id, old_status, new_status, remarks, changed_by
                ) VALUES (%s, %s, %s, %s, %s)
                """,
                (application_id, old_status, new_status, clean_remarks, admin_user_id),
            )
        conn.commit()
        return True, f"Application status updated from '{old_status}' to '{new_status}'."
    except Exception as exc:
        if conn is not None:
            try:
                conn.rollback()
            except Exception:
                pass
        return False, format_db_error(exc)
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def get_application_history(application_id: int) -> list[dict[str, Any]]:
    """Fetch chronological status history for an application."""
    return execute_query(
        """
        SELECT h.*, u.full_name AS changed_by_name
        FROM application_status_history h
        LEFT JOIN users u ON u.user_id = h.changed_by
        WHERE h.application_id = %s
        ORDER BY h.changed_at ASC, h.history_id ASC
        """,
        (application_id,),
        fetch="all",
    ) or []


def _render_history_timeline(application_id: int) -> None:
    """Render a clean vertical status timeline for an application."""
    history = get_application_history(application_id)
    if not history:
        st.caption("No status history recorded yet.")
        return

    items_html = []
    for h in history:
        ts = h["changed_at"].strftime("%d %b %Y, %I:%M %p") if h.get("changed_at") else ""
        actor = f" · by {html.escape(h['changed_by_name'])}" if h.get("changed_by_name") else ""
        transition = (
            f"{html.escape(h['old_status'])} → {html.escape(h['new_status'])}"
            if h.get("old_status")
            else f"Submitted ({html.escape(h['new_status'])})"
        )
        remarks = html.escape(h.get("remarks") or "")
        items_html.append(
            f"""
            <div class="cc-timeline-item">
                <div class="cc-timeline-time">{ts}{actor}</div>
                <div class="cc-timeline-text">{transition}</div>
                <div style="font-size:0.81rem;color:#475569;">{remarks}</div>
            </div>
            """
        )
    st.markdown(f'<div class="cc-timeline">{"".join(items_html)}</div>', unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Student UI – Track Applications
# ---------------------------------------------------------------------------
def render_student_applications(student_id: int) -> None:
    """Render the Student Application Tracker page."""
    st.markdown(
        """
        <div class="cc-hero">
            <div class="cc-hero-eyebrow">Application Tracker</div>
            <h1 class="cc-hero-title">My Applications</h1>
            <p class="cc-hero-subtitle">
                Monitor the live status of every placement drive you have applied for, along with feedback and history.
            </p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    all_apps = get_student_applications(student_id)
    counts = {s: sum(1 for a in all_apps if a["status"] == s) for s in VALID_STATUSES}

    k1, k2, k3, k4 = st.columns(4)
    metrics = [
        (k1, "Pending Review", counts["Pending"], "⏳", "#D97706", "#FEF3C7"),
        (k2, "Shortlisted", counts["Shortlisted"], "⭐", "#2563EB", "#DBEAFE"),
        (k3, "Selected Offers", counts["Selected"], "🎉", "#16A34A", "#DCFCE7"),
        (k4, "Rejected", counts["Rejected"], "✖", "#DC2626", "#FEE2E2"),
    ]
    for col, label, val, icon, accent, bg in metrics:
        with col:
            st.markdown(
                f"""
                <div class="cc-metric-card" style="--accent:{accent};--icon-bg:{bg};">
                    <div class="cc-metric-top">
                        <span class="cc-metric-label">{label}</span>
                        <span class="cc-metric-icon">{icon}</span>
                    </div>
                    <div class="cc-metric-value">{val}</div>
                    <div class="cc-metric-sub">of {len(all_apps)} total application(s)</div>
                </div>
                """,
                unsafe_allow_html=True,
            )

    status_filter = st.selectbox("Filter by Status", ["All", *VALID_STATUSES])
    apps = [a for a in all_apps if status_filter == "All" or a["status"] == status_filter]

    if not apps:
        st.markdown(
            """
            <div class="cc-empty-state">
                <div class="cc-empty-title">No applications to display</div>
                Explore <strong>Placement Drives</strong> in the sidebar to apply for eligible opportunities.
            </div>
            """,
            unsafe_allow_html=True,
        )
        return

    for a in apps:
        applied_str = a["applied_at"].strftime("%d %b %Y") if a.get("applied_at") else "—"
        drive_str = a["drive_date"].strftime("%d %b %Y") if a.get("drive_date") else "TBA"
        badge_cls = f"cc-badge-{a['status'].lower()}"
        st.markdown(
            f"""
            <div class="cc-item-card">
                <div style="display:flex;justify-content:space-between;align-items:flex-start;flex-wrap:wrap;gap:10px;">
                    <div>
                        <div class="cc-item-title">{html.escape(a['job_role'])} — {html.escape(a['company_name'])}</div>
                        <div class="cc-item-meta">
                            📍 {html.escape(a['location'])} · {html.escape(a['job_type'])} · Applied on {applied_str} · Drive Date: {drive_str}
                        </div>
                    </div>
                    <div style="display:flex;gap:8px;align-items:center;">
                        <span class="cc-package">₹{float(a['salary_package']):.2f} LPA</span>
                        <span class="cc-badge {badge_cls}">{html.escape(a['status'])}</span>
                    </div>
                </div>
                <div class="cc-item-body"><strong>Latest Remark:</strong> {html.escape(a.get('remarks') or 'Awaiting recruiter update.')}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        with st.expander(f"View Status History · {a['company_name']} ({a['job_role']})"):
            _render_history_timeline(a["application_id"])


# ---------------------------------------------------------------------------
# Admin UI – Review, Shortlist, Select & Reject Applications
# ---------------------------------------------------------------------------
def render_admin_applications(admin_user_id: int) -> None:
    """Render Admin Application Review & Status Management console."""
    st.markdown(
        """
        <div class="cc-hero">
            <div class="cc-hero-eyebrow">Recruitment Pipeline</div>
            <h1 class="cc-hero-title">Application Management</h1>
            <p class="cc-hero-subtitle">
                Review student submissions, download PDF resumes, shortlist candidates, record final selections, and track status history.
            </p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    all_apps_unfiltered = get_all_applications()
    company_opts = ["All"] + sorted({a["company_name"] for a in all_apps_unfiltered})

    f1, f2, f3 = st.columns([2.2, 1.1, 1.2])
    with f1:
        search = st.text_input("Search applications", placeholder="Search student, roll no, role, or company...", label_visibility="collapsed")
    with f2:
        status_filter = st.selectbox("Filter Status", ["All", *VALID_STATUSES], label_visibility="collapsed")
    with f3:
        comp_filter = st.selectbox("Filter Company", company_opts, label_visibility="collapsed")

    apps = get_all_applications(search=search, status=status_filter, company_name=comp_filter)

    if not apps:
        st.markdown(
            """
            <div class="cc-empty-state">
                <div class="cc-empty-title">No matching applications found</div>
                Try clearing your search or status filter.
            </div>
            """,
            unsafe_allow_html=True,
        )
        return

    st.caption(f"Showing **{len(apps)}** application(s)")

    # Quick summary dataframe
    with st.expander("📊 Summary Table View", expanded=False):
        df = pd.DataFrame(
            [
                {
                    "ID": a["application_id"],
                    "Student": a["student_name"],
                    "Roll No": a["roll_no"],
                    "Company": a["company_name"],
                    "Role": a["job_role"],
                    "Package (LPA)": float(a["salary_package"]),
                    "MCA %": float(a["mca_pct"]) if a.get("mca_pct") is not None else None,
                    "Backlogs": int(a.get("backlogs") or 0),
                    "Status": a["status"],
                    "Applied": a["applied_at"].strftime("%Y-%m-%d") if a.get("applied_at") else "",
                }
                for a in apps
            ]
        )
        st.dataframe(df, use_container_width=True, hide_index=True)

    for a in apps:
        badge_cls = f"cc-badge-{a['status'].lower()}"
        mca_str = f"{float(a['mca_pct']):.1f}%" if a.get("mca_pct") is not None else "N/A"
        grad_str = f"{float(a['grad_pct']):.1f}%" if a.get("grad_pct") is not None else "N/A"
        applied_str = a["applied_at"].strftime("%d %b %Y") if a.get("applied_at") else "—"

        st.markdown(
            f"""
            <div class="cc-item-card" style="margin-bottom:0.45rem;">
                <div style="display:flex;justify-content:space-between;align-items:flex-start;flex-wrap:wrap;gap:10px;">
                    <div>
                        <div class="cc-item-title">
                            {html.escape(a['student_name'])}
                            <span style="font-weight:500;color:#64748B;font-size:0.86rem;">({html.escape(a['roll_no'])})</span>
                        </div>
                        <div class="cc-item-meta">
                            🏢 <strong>{html.escape(a['company_name'])}</strong> — {html.escape(a['job_role'])}
                            &nbsp;·&nbsp; ₹{float(a['salary_package']):.2f} LPA &nbsp;·&nbsp; Applied {applied_str}
                        </div>
                        <div style="font-size:0.8rem;color:#475569;margin-top:0.35rem;">
                            🎓 {html.escape(a['department'])} ({a['batch_year']}) &nbsp;·&nbsp;
                            MCA: <strong>{mca_str}</strong> &nbsp;·&nbsp; Grad: <strong>{grad_str}</strong> &nbsp;·&nbsp;
                            Backlogs: <strong>{int(a.get('backlogs') or 0)}</strong>
                        </div>
                    </div>
                    <span class="cc-badge {badge_cls}">{html.escape(a['status'])}</span>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        with st.expander(f"Manage Application #{a['application_id']} · {a['student_name']} → {a['company_name']}"):
            m1, m2 = st.columns([1.4, 1.0])
            with m1:
                st.write(f"**Email:** {a['student_email']}  |  **Mobile:** {a['mobile']}")
                if a.get("skills"):
                    st.write(f"**Skills:** {a['skills']}")
                st.write(f"**Current Remarks:** {a.get('remarks') or '—'}")

                # Resume download if uploaded PDF exists
                resume_rel = a.get("resume_path")
                if resume_rel:
                    full_path = os.path.join(_PROJECT_ROOT, resume_rel)
                    if os.path.isfile(full_path):
                        with open(full_path, "rb") as rf:
                            st.download_button(
                                label=f"📄 Download Resume ({a.get('resume_name') or 'resume.pdf'})",
                                data=rf.read(),
                                file_name=a.get("resume_name") or f"{a['roll_no']}_resume.pdf",
                                mime="application/pdf",
                                key=f"dl_res_app_{a['application_id']}",
                            )
                    else:
                        st.caption("Resume file path recorded, but file not found on disk.")
                else:
                    st.caption("No PDF resume uploaded by this student yet.")

            with m2:
                remarks_input = st.text_input(
                    "Status Remarks / Feedback",
                    value="",
                    placeholder="e.g., Cleared round 1 interview",
                    key=f"rem_{a['application_id']}",
                )
                b1, b2 = st.columns(2)
                if b1.button("⭐ Shortlist", key=f"sh_{a['application_id']}", use_container_width=True):
                    ok, msg = update_application_status(a["application_id"], "Shortlisted", admin_user_id, remarks_input)
                    (st.success if ok else st.error)(msg)
                    if ok:
                        st.rerun()
                if b2.button("🎉 Select", key=f"sel_{a['application_id']}", type="primary", use_container_width=True):
                    ok, msg = update_application_status(a["application_id"], "Selected", admin_user_id, remarks_input)
                    (st.success if ok else st.error)(msg)
                    if ok:
                        st.rerun()

                b3, b4 = st.columns(2)
                if b3.button("✖ Reject", key=f"rej_{a['application_id']}", use_container_width=True):
                    ok, msg = update_application_status(a["application_id"], "Rejected", admin_user_id, remarks_input)
                    (st.success if ok else st.error)(msg)
                    if ok:
                        st.rerun()
                if b4.button("⏳ Set Pending", key=f"pen_{a['application_id']}", use_container_width=True):
                    ok, msg = update_application_status(a["application_id"], "Pending", admin_user_id, remarks_input)
                    (st.success if ok else st.error)(msg)
                    if ok:
                        st.rerun()

            st.markdown("**Status History**")
            _render_history_timeline(a["application_id"])
