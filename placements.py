"""
Placement drives management and student opportunity discovery module.
Includes automated eligibility checking against academic percentages, backlogs, and deadlines.
"""

from __future__ import annotations

import html
from datetime import date, timedelta
from typing import Any, Optional, Tuple

import pandas as pd
import streamlit as st

from database.db_connection import execute_query, format_db_error
from modules.companies import get_all_companies


# ---------------------------------------------------------------------------
# Database Operations
# ---------------------------------------------------------------------------
def get_all_drives(
    search: str = "",
    status: str = "All",
    company_id: Optional[int] = None,
) -> list[dict[str, Any]]:
    """Fetch placement drives joined with company details and application counts."""
    clauses: list[str] = []
    params: list[Any] = []

    if search.strip():
        like = f"%{search.strip()}%"
        clauses.append("(d.job_role LIKE %s OR c.company_name LIKE %s OR d.location LIKE %s OR d.required_skills LIKE %s)")
        params.extend([like, like, like, like])
    if status and status != "All":
        clauses.append("d.status = %s")
        params.append(status)
    if company_id:
        clauses.append("d.company_id = %s")
        params.append(company_id)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    query = f"""
        SELECT d.*,
               c.company_name,
               c.industry,
               c.website,
               COUNT(DISTINCT a.application_id) AS applicant_count,
               SUM(CASE WHEN a.status = 'Selected' THEN 1 ELSE 0 END) AS selected_count
        FROM placement_drives d
        INNER JOIN companies c ON c.company_id = d.company_id
        LEFT JOIN applications a ON a.drive_id = d.drive_id
        {where_sql}
        GROUP BY d.drive_id
        ORDER BY
            FIELD(d.status, 'Active', 'Upcoming', 'Closed'),
            d.deadline ASC,
            d.drive_id DESC
    """
    return execute_query(query, params, fetch="all") or []


def get_drive_by_id(drive_id: int) -> Optional[dict[str, Any]]:
    """Fetch a single placement drive with company name."""
    return execute_query(
        """
        SELECT d.*, c.company_name, c.industry
        FROM placement_drives d
        INNER JOIN companies c ON c.company_id = d.company_id
        WHERE d.drive_id = %s
        LIMIT 1
        """,
        (drive_id,),
        fetch="one",
    )


def create_drive(data: dict[str, Any], created_by: int) -> Tuple[bool, str]:
    """Validate and insert a new placement drive."""
    if not data.get("company_id"):
        return False, "Please select a company."
    if len((data.get("job_role") or "").strip()) < 2:
        return False, "Job role title is required."
    if not (data.get("location") or "").strip():
        return False, "Job location is required."
    if float(data.get("salary_package") or 0) <= 0:
        return False, "Salary package (LPA) must be greater than zero."
    if data.get("drive_date") and data.get("deadline") and data["drive_date"] < data["deadline"]:
        return False, "Drive date cannot be earlier than the application deadline."

    try:
        execute_query(
            """
            INSERT INTO placement_drives (
                company_id, job_role, job_type, location, salary_package,
                min_tenth_pct, min_twelfth_pct, min_grad_pct, min_mca_pct,
                max_backlogs, required_skills, job_description,
                deadline, drive_date, status, created_by
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                int(data["company_id"]),
                data["job_role"].strip(),
                data["job_type"],
                data["location"].strip(),
                float(data["salary_package"]),
                float(data["min_tenth_pct"]),
                float(data["min_twelfth_pct"]),
                float(data["min_grad_pct"]),
                float(data["min_mca_pct"]),
                int(data["max_backlogs"]),
                (data.get("required_skills") or "").strip() or None,
                (data.get("job_description") or "").strip() or None,
                data["deadline"],
                data.get("drive_date"),
                data["status"],
                created_by,
            ),
            fetch="lastrowid",
        )
        return True, f"Placement drive '{data['job_role'].strip()}' created successfully!"
    except Exception as exc:
        return False, format_db_error(exc)


def update_drive(drive_id: int, data: dict[str, Any]) -> Tuple[bool, str]:
    """Validate and update an existing placement drive."""
    if len((data.get("job_role") or "").strip()) < 2:
        return False, "Job role title is required."
    if not (data.get("location") or "").strip():
        return False, "Job location is required."
    if float(data.get("salary_package") or 0) <= 0:
        return False, "Salary package (LPA) must be greater than zero."
    if data.get("drive_date") and data.get("deadline") and data["drive_date"] < data["deadline"]:
        return False, "Drive date cannot be earlier than the application deadline."

    try:
        execute_query(
            """
            UPDATE placement_drives
            SET company_id = %s, job_role = %s, job_type = %s, location = %s,
                salary_package = %s, min_tenth_pct = %s, min_twelfth_pct = %s,
                min_grad_pct = %s, min_mca_pct = %s, max_backlogs = %s,
                required_skills = %s, job_description = %s, deadline = %s,
                drive_date = %s, status = %s
            WHERE drive_id = %s
            """,
            (
                int(data["company_id"]),
                data["job_role"].strip(),
                data["job_type"],
                data["location"].strip(),
                float(data["salary_package"]),
                float(data["min_tenth_pct"]),
                float(data["min_twelfth_pct"]),
                float(data["min_grad_pct"]),
                float(data["min_mca_pct"]),
                int(data["max_backlogs"]),
                (data.get("required_skills") or "").strip() or None,
                (data.get("job_description") or "").strip() or None,
                data["deadline"],
                data.get("drive_date"),
                data["status"],
                drive_id,
            ),
        )
        return True, f"Placement drive '{data['job_role'].strip()}' updated successfully!"
    except Exception as exc:
        return False, format_db_error(exc)


def delete_drive(drive_id: int) -> Tuple[bool, str]:
    """Delete a placement drive and cascade its applications."""
    try:
        execute_query("DELETE FROM placement_drives WHERE drive_id = %s", (drive_id,))
        return True, "Placement drive deleted successfully."
    except Exception as exc:
        return False, format_db_error(exc)


# ---------------------------------------------------------------------------
# Eligibility Evaluation
# ---------------------------------------------------------------------------
def check_student_eligibility(student: dict[str, Any], drive: dict[str, Any]) -> Tuple[bool, list[str]]:
    """
    Check whether a student meets all criteria for a placement drive.
    Returns (is_eligible, list_of_unmet_reasons).
    """
    reasons: list[str] = []

    if drive.get("status") != "Active":
        reasons.append(f"Drive status is '{drive.get('status')}' (not open for applications)")

    deadline = drive.get("deadline")
    if deadline and isinstance(deadline, date) and deadline < date.today():
        reasons.append(f"Application deadline passed ({deadline.strftime('%d %b %Y')})")

    checks = [
        ("tenth_pct", "min_tenth_pct", "10th"),
        ("twelfth_pct", "min_twelfth_pct", "12th"),
        ("grad_pct", "min_grad_pct", "Graduation"),
        ("mca_pct", "min_mca_pct", "MCA"),
    ]
    for s_key, d_key, label in checks:
        req = float(drive.get(d_key) or 0)
        val = student.get(s_key)
        if val is None:
            reasons.append(f"{label} percentage is missing in your profile (min {req:.1f}% required)")
        elif float(val) < req:
            reasons.append(f"{label}: {float(val):.1f}% (min {req:.1f}% required)")

    max_bl = int(drive.get("max_backlogs") or 0)
    student_bl = int(student.get("backlogs") or 0)
    if student_bl > max_bl:
        reasons.append(f"Active backlogs: {student_bl} (max {max_bl} allowed)")

    return len(reasons) == 0, reasons


# ---------------------------------------------------------------------------
# Admin UI – Drive Management
# ---------------------------------------------------------------------------
def render_drive_management(admin_user_id: int) -> None:
    """Render Admin Placement Drive Management console."""
    st.markdown(
        """
        <div class="cc-hero">
            <div class="cc-hero-eyebrow">Admin Workspace</div>
            <h1 class="cc-hero-title">Placement Drive Management</h1>
            <p class="cc-hero-subtitle">
                Schedule campus drives, define salary packages, academic eligibility cutoffs, and application deadlines.
            </p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    tab_list, tab_create, tab_edit = st.tabs(["📋  All Drives", "➕  Create Drive", "✏️  Edit / Delete Drive"])
    companies = get_all_companies()

    with tab_list:
        c1, c2, c3 = st.columns([2.2, 1.1, 1.0])
        with c1:
            search = st.text_input("Search drives", placeholder="Search role, company, location, or skills...", label_visibility="collapsed")
        with c2:
            status_filter = st.selectbox("Status", ["All", "Active", "Upcoming", "Closed"], label_visibility="collapsed")
        with c3:
            view_mode = st.selectbox("View", ["Cards", "Table"], label_visibility="collapsed", key="drive_view_mode")

        drives = get_all_drives(search=search, status=status_filter)
        if not drives:
            st.markdown(
                """
                <div class="cc-empty-state">
                    <div class="cc-empty-title">No placement drives found</div>
                    Adjust your filters or create a new campus placement drive.
                </div>
                """,
                unsafe_allow_html=True,
            )
        elif view_mode == "Table":
            df = pd.DataFrame(
                [
                    {
                        "Company": d["company_name"],
                        "Job Role": d["job_role"],
                        "Type": d["job_type"],
                        "Package (LPA)": float(d["salary_package"]),
                        "Min MCA %": float(d["min_mca_pct"]),
                        "Max Backlogs": int(d["max_backlogs"]),
                        "Deadline": d["deadline"].strftime("%Y-%m-%d") if d.get("deadline") else "",
                        "Applicants": int(d.get("applicant_count") or 0),
                        "Selected": int(d.get("selected_count") or 0),
                        "Status": d["status"],
                    }
                    for d in drives
                ]
            )
            st.dataframe(df, use_container_width=True, hide_index=True)
        else:
            for d in drives:
                st_cls = f"cc-badge-{d['status'].lower()}"
                dl = d["deadline"].strftime("%d %b %Y") if d.get("deadline") else "—"
                dd = d["drive_date"].strftime("%d %b %Y") if d.get("drive_date") else "TBA"
                skills_html = "".join(
                    f'<span class="cc-tag">{html.escape(s.strip())}</span>'
                    for s in (d.get("required_skills") or "").split(",")
                    if s.strip()
                )
                st.markdown(
                    f"""
                    <div class="cc-item-card">
                        <div style="display:flex;justify-content:space-between;align-items:flex-start;flex-wrap:wrap;gap:10px;">
                            <div>
                                <div class="cc-item-title">{html.escape(d['job_role'])}</div>
                                <div class="cc-item-meta">
                                    🏢 <strong>{html.escape(d['company_name'])}</strong> &nbsp;·&nbsp;
                                    📍 {html.escape(d['location'])} &nbsp;·&nbsp; {html.escape(d['job_type'])}
                                </div>
                            </div>
                            <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
                                <span class="cc-package">₹{float(d['salary_package']):.2f} LPA</span>
                                <span class="cc-badge {st_cls}">{html.escape(d['status'])}</span>
                            </div>
                        </div>
                        <div class="cc-item-body">{html.escape(d.get('job_description') or 'No description provided.')}</div>
                        <div class="cc-tags">{skills_html}</div>
                        <div style="margin-top:0.8rem;display:flex;justify-content:space-between;flex-wrap:wrap;gap:10px;font-size:0.81rem;color:#475569;border-top:1px solid #F1F5F9;padding-top:0.65rem;">
                            <span>📊 <strong>Eligibility:</strong> 10th ≥ {float(d['min_tenth_pct']):.0f}% · 12th ≥ {float(d['min_twelfth_pct']):.0f}% · Grad ≥ {float(d['min_grad_pct']):.0f}% · MCA ≥ {float(d['min_mca_pct']):.0f}% · Backlogs ≤ {int(d['max_backlogs'])}</span>
                            <span>📅 Deadline: <strong>{dl}</strong> &nbsp;|&nbsp; Drive: <strong>{dd}</strong> &nbsp;|&nbsp; 👥 <strong>{int(d.get('applicant_count') or 0)}</strong> applied</span>
                        </div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )

    with tab_create:
        if not companies:
            st.warning("Please add at least one company in **Company Management** before creating a placement drive.")
        else:
            comp_map = {c["company_name"]: c["company_id"] for c in companies}
            with st.form("create_drive_form", clear_on_submit=True):
                st.markdown("#### Launch a New Placement Drive")
                r1c1, r1c2 = st.columns(2)
                with r1c1:
                    sel_comp = st.selectbox("Company *", list(comp_map.keys()))
                    job_role = st.text_input("Job Role *", placeholder="e.g., Full Stack Developer")
                    job_type = st.selectbox("Employment Type *", ["Full-Time", "Internship + PPO", "Internship"])
                    location = st.text_input("Job Location *", placeholder="e.g., Bengaluru / Hybrid")
                with r1c2:
                    salary = st.number_input("Salary Package (LPA) *", min_value=1.0, max_value=150.0, value=6.5, step=0.25)
                    deadline = st.date_input("Application Deadline *", value=date.today() + timedelta(days=14))
                    drive_date = st.date_input("Placement Drive Date", value=date.today() + timedelta(days=21))
                    status = st.selectbox("Drive Status *", ["Active", "Upcoming", "Closed"])

                st.markdown("**Eligibility Criteria**")
                e1, e2, e3, e4, e5 = st.columns(5)
                min_10 = e1.number_input("Min 10th %", 0.0, 100.0, 60.0, 1.0)
                min_12 = e2.number_input("Min 12th %", 0.0, 100.0, 60.0, 1.0)
                min_grad = e3.number_input("Min Grad %", 0.0, 100.0, 60.0, 1.0)
                min_mca = e4.number_input("Min MCA %", 0.0, 100.0, 65.0, 1.0)
                max_bl = e5.number_input("Max Backlogs", 0, 10, 0, 1)

                skills = st.text_input("Required Skills (comma-separated)", placeholder="Python, SQL, React, Git")
                desc = st.text_area("Job Description", placeholder="Role responsibilities, selection rounds, bond details, etc.")
                submitted = st.form_submit_button("Create Placement Drive", type="primary", use_container_width=True)
                if submitted:
                    ok, msg = create_drive(
                        {
                            "company_id": comp_map[sel_comp],
                            "job_role": job_role,
                            "job_type": job_type,
                            "location": location,
                            "salary_package": salary,
                            "min_tenth_pct": min_10,
                            "min_twelfth_pct": min_12,
                            "min_grad_pct": min_grad,
                            "min_mca_pct": min_mca,
                            "max_backlogs": max_bl,
                            "required_skills": skills,
                            "job_description": desc,
                            "deadline": deadline,
                            "drive_date": drive_date,
                            "status": status,
                        },
                        created_by=admin_user_id,
                    )
                    if ok:
                        st.success(msg)
                        st.rerun()
                    else:
                        st.error(msg)

    with tab_edit:
        all_drives = get_all_drives()
        if not all_drives or not companies:
            st.info("No placement drives available to edit yet.")
            return

        drive_opts = {f"{d['company_name']} — {d['job_role']} ({d['status']})": d for d in all_drives}
        sel_label = st.selectbox("Select Drive to Edit or Delete", list(drive_opts.keys()))
        drv = drive_opts[sel_label]
        comp_map = {c["company_name"]: c["company_id"] for c in companies}
        comp_names = list(comp_map.keys())
        default_comp_idx = comp_names.index(drv["company_name"]) if drv["company_name"] in comp_names else 0
        types = ["Full-Time", "Internship + PPO", "Internship"]
        statuses = ["Active", "Upcoming", "Closed"]

        with st.form(f"edit_drive_form_{drv['drive_id']}"):
            r1c1, r1c2 = st.columns(2)
            with r1c1:
                u_comp = st.selectbox("Company *", comp_names, index=default_comp_idx)
                u_role = st.text_input("Job Role *", value=drv["job_role"])
                u_type = st.selectbox("Employment Type *", types, index=types.index(drv["job_type"]))
                u_loc = st.text_input("Job Location *", value=drv["location"])
            with r1c2:
                u_sal = st.number_input("Salary Package (LPA) *", 1.0, 150.0, float(drv["salary_package"]), 0.25)
                u_dl = st.date_input("Application Deadline *", value=drv["deadline"] or date.today())
                u_dd = st.date_input("Drive Date", value=drv["drive_date"] or drv["deadline"] or date.today())
                u_status = st.selectbox("Status *", statuses, index=statuses.index(drv["status"]))

            e1, e2, e3, e4, e5 = st.columns(5)
            u_10 = e1.number_input("Min 10th %", 0.0, 100.0, float(drv["min_tenth_pct"]), 1.0)
            u_12 = e2.number_input("Min 12th %", 0.0, 100.0, float(drv["min_twelfth_pct"]), 1.0)
            u_grad = e3.number_input("Min Grad %", 0.0, 100.0, float(drv["min_grad_pct"]), 1.0)
            u_mca = e4.number_input("Min MCA %", 0.0, 100.0, float(drv["min_mca_pct"]), 1.0)
            u_bl = e5.number_input("Max Backlogs", 0, 10, int(drv["max_backlogs"]), 1)

            u_skills = st.text_input("Required Skills", value=drv.get("required_skills") or "")
            u_desc = st.text_area("Job Description", value=drv.get("job_description") or "")

            if st.form_submit_button("Update Placement Drive", type="primary", use_container_width=True):
                ok, msg = update_drive(
                    drv["drive_id"],
                    {
                        "company_id": comp_map[u_comp],
                        "job_role": u_role,
                        "job_type": u_type,
                        "location": u_loc,
                        "salary_package": u_sal,
                        "min_tenth_pct": u_10,
                        "min_twelfth_pct": u_12,
                        "min_grad_pct": u_grad,
                        "min_mca_pct": u_mca,
                        "max_backlogs": u_bl,
                        "required_skills": u_skills,
                        "job_description": u_desc,
                        "deadline": u_dl,
                        "drive_date": u_dd,
                        "status": u_status,
                    },
                )
                if ok:
                    st.success(msg)
                    st.rerun()
                else:
                    st.error(msg)

        st.markdown("##### Danger Zone")
        applicants = int(drv.get("applicant_count") or 0)
        if applicants > 0:
            st.warning(f"Deleting this drive will also delete **{applicants}** student application(s).")
        confirm_del = st.checkbox("Confirm permanent deletion of this placement drive", key=f"del_drv_chk_{drv['drive_id']}")
        if st.button("🗑️ Delete Placement Drive", disabled=not confirm_del, key=f"del_drv_btn_{drv['drive_id']}"):
            ok, msg = delete_drive(drv["drive_id"])
            if ok:
                st.success(msg)
                st.rerun()
            else:
                st.error(msg)


# ---------------------------------------------------------------------------
# Student UI – Browse & Apply for Placement Opportunities
# ---------------------------------------------------------------------------
def render_opportunities_page(student: dict[str, Any]) -> None:
    """Render Student Placement Opportunities page with smart eligibility badges."""
    from modules.applications import apply_for_drive, get_student_applied_drive_map

    st.markdown(
        """
        <div class="cc-hero">
            <div class="cc-hero-eyebrow">Career Portal</div>
            <h1 class="cc-hero-title">Placement Opportunities</h1>
            <p class="cc-hero-subtitle">
                Discover active campus drives matched against your academic profile and submit one-click applications.
            </p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    f1, f2, f3 = st.columns([2.2, 1.1, 1.1])
    with f1:
        search = st.text_input("Search roles or companies", placeholder="Search role, company, location, or skills...", label_visibility="collapsed")
    with f2:
        status_filter = st.selectbox("Drive Status", ["Active", "Upcoming", "All", "Closed"], label_visibility="collapsed")
    with f3:
        elig_filter = st.selectbox("Eligibility Filter", ["All Drives", "Eligible Only", "Not Yet Applied"], label_visibility="collapsed")

    if not student.get("resume_path"):
        st.info("💡 Tip: Upload your latest PDF resume in **My Profile** before applying so recruiters can review it immediately.")

    drives = get_all_drives(search=search, status=status_filter)
    applied_map = get_student_applied_drive_map(student["student_id"])

    visible_drives = []
    for d in drives:
        is_elig, reasons = check_student_eligibility(student, d)
        already_applied = d["drive_id"] in applied_map
        if elig_filter == "Eligible Only" and not is_elig:
            continue
        if elig_filter == "Not Yet Applied" and already_applied:
            continue
        visible_drives.append((d, is_elig, reasons, already_applied))

    if not visible_drives:
        st.markdown(
            """
            <div class="cc-empty-state">
                <div class="cc-empty-title">No placement drives match your filters</div>
                Try changing the status or eligibility filter, or update your academic details in My Profile.
            </div>
            """,
            unsafe_allow_html=True,
        )
        return

    for d, is_elig, reasons, already_applied in visible_drives:
        app_status = applied_map.get(d["drive_id"])
        dl = d["deadline"].strftime("%d %b %Y") if d.get("deadline") else "—"
        dd = d["drive_date"].strftime("%d %b %Y") if d.get("drive_date") else "TBA"
        skills_html = "".join(
            f'<span class="cc-tag">{html.escape(s.strip())}</span>'
            for s in (d.get("required_skills") or "").split(",")
            if s.strip()
        )
        elig_badge = (
            '<span class="cc-badge cc-badge-eligible">✔ Eligible</span>'
            if is_elig
            else '<span class="cc-badge cc-badge-ineligible">✖ Not Eligible</span>'
        )
        status_badge = f'<span class="cc-badge cc-badge-{d["status"].lower()}">{html.escape(d["status"])}</span>'
        applied_badge = (
            f'<span class="cc-badge cc-badge-{app_status.lower()}">Applied · {html.escape(app_status)}</span>'
            if already_applied
            else ""
        )

        st.markdown(
            f"""
            <div class="cc-item-card">
                <div style="display:flex;justify-content:space-between;align-items:flex-start;flex-wrap:wrap;gap:10px;">
                    <div>
                        <div class="cc-item-title">{html.escape(d['job_role'])}</div>
                        <div class="cc-item-meta">
                            🏢 <strong>{html.escape(d['company_name'])}</strong> &nbsp;·&nbsp;
                            📍 {html.escape(d['location'])} &nbsp;·&nbsp; {html.escape(d['job_type'])}
                        </div>
                    </div>
                    <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;">
                        <span class="cc-package">₹{float(d['salary_package']):.2f} LPA</span>
                        {status_badge}
                        {elig_badge}
                        {applied_badge}
                    </div>
                </div>
                <div class="cc-item-body">{html.escape(d.get('job_description') or '')}</div>
                <div class="cc-tags">{skills_html}</div>
                <div style="margin-top:0.75rem;font-size:0.81rem;color:#475569;display:flex;justify-content:space-between;flex-wrap:wrap;gap:8px;border-top:1px solid #F1F5F9;padding-top:0.6rem;">
                    <span>🎯 Criteria: 10th ≥ {float(d['min_tenth_pct']):.0f}% · 12th ≥ {float(d['min_twelfth_pct']):.0f}% · Grad ≥ {float(d['min_grad_pct']):.0f}% · MCA ≥ {float(d['min_mca_pct']):.0f}% · Max Backlogs: {int(d['max_backlogs'])}</span>
                    <span>📅 Apply by <strong>{dl}</strong> · Drive: <strong>{dd}</strong></span>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        act_col1, act_col2 = st.columns([3.5, 1.2])
        with act_col1:
            if not is_elig and not already_applied:
                st.caption("⚠️ " + " | ".join(reasons))
            elif already_applied:
                st.caption(f"✅ You already applied to this drive. Current status: **{app_status}**.")
        with act_col2:
            if already_applied:
                st.button("Applied", key=f"applied_btn_{d['drive_id']}", disabled=True, use_container_width=True)
            elif is_elig:
                if st.button("Apply Now →", key=f"apply_btn_{d['drive_id']}", type="primary", use_container_width=True):
                    ok, msg = apply_for_drive(student["student_id"], d["drive_id"], user_id=student["user_id"])
                    if ok:
                        st.success(msg)
                        st.rerun()
                    else:
                        st.error(msg)
            else:
                st.button("Not Eligible", key=f"inelig_btn_{d['drive_id']}", disabled=True, use_container_width=True)
