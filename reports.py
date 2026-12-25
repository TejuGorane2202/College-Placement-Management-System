"""
Placement statistics, interactive charts, downloadable CSV reports,
and placement announcements management module for CampusConnect.
"""

from __future__ import annotations

import html
from datetime import datetime
from typing import Any, Optional, Tuple

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from database.db_connection import execute_query, format_db_error

_ANNOUNCEMENT_CATEGORIES = ("General", "Drive Update", "Deadline", "Result", "Event")


# ---------------------------------------------------------------------------
# Analytics Queries
# ---------------------------------------------------------------------------
def get_admin_dashboard_metrics() -> dict[str, Any]:
    """Compute core KPI metrics for the Admin Dashboard."""
    row = execute_query(
        """
        SELECT
            (SELECT COUNT(*) FROM students) AS total_students,
            (SELECT COUNT(*) FROM companies) AS total_companies,
            (SELECT COUNT(*) FROM placement_drives WHERE status = 'Active') AS active_drives,
            (SELECT COUNT(*) FROM placement_drives) AS total_drives,
            (SELECT COUNT(*) FROM applications) AS total_applications,
            (SELECT COUNT(DISTINCT student_id) FROM applications WHERE status = 'Selected') AS placed_students,
            (SELECT COUNT(*) FROM applications WHERE status = 'Selected') AS total_offers,
            (SELECT COALESCE(MAX(d.salary_package), 0)
               FROM applications a INNER JOIN placement_drives d ON d.drive_id = a.drive_id
              WHERE a.status = 'Selected') AS highest_package,
            (SELECT COALESCE(AVG(d.salary_package), 0)
               FROM applications a INNER JOIN placement_drives d ON d.drive_id = a.drive_id
              WHERE a.status = 'Selected') AS avg_package
        """,
        fetch="one",
    ) or {}
    total_students = int(row.get("total_students") or 0)
    placed_students = int(row.get("placed_students") or 0)
    pct = round((placed_students / total_students) * 100, 1) if total_students > 0 else 0.0
    return {
        "total_students": total_students,
        "total_companies": int(row.get("total_companies") or 0),
        "active_drives": int(row.get("active_drives") or 0),
        "total_drives": int(row.get("total_drives") or 0),
        "total_applications": int(row.get("total_applications") or 0),
        "placed_students": placed_students,
        "total_offers": int(row.get("total_offers") or 0),
        "placement_pct": pct,
        "highest_package": float(row.get("highest_package") or 0.0),
        "avg_package": float(row.get("avg_package") or 0.0),
    }


def get_status_breakdown() -> list[dict[str, Any]]:
    """Return application counts grouped by status."""
    return execute_query(
        """
        SELECT status, COUNT(*) AS count
        FROM applications
        GROUP BY status
        ORDER BY FIELD(status, 'Pending', 'Shortlisted', 'Selected', 'Rejected')
        """,
        fetch="all",
    ) or []


def get_company_wise_stats() -> list[dict[str, Any]]:
    """Return applications and selections grouped by company."""
    return execute_query(
        """
        SELECT c.company_name,
               COUNT(DISTINCT d.drive_id) AS drives,
               COUNT(a.application_id) AS applications,
               SUM(CASE WHEN a.status = 'Shortlisted' THEN 1 ELSE 0 END) AS shortlisted,
               SUM(CASE WHEN a.status = 'Selected' THEN 1 ELSE 0 END) AS selected,
               MAX(d.salary_package) AS max_package
        FROM companies c
        LEFT JOIN placement_drives d ON d.company_id = c.company_id
        LEFT JOIN applications a ON a.drive_id = d.drive_id
        GROUP BY c.company_id
        ORDER BY selected DESC, applications DESC, c.company_name ASC
        """,
        fetch="all",
    ) or []


def get_department_stats() -> list[dict[str, Any]]:
    """Return placed vs total student counts by department."""
    return execute_query(
        """
        SELECT s.department,
               COUNT(DISTINCT s.student_id) AS total_students,
               COUNT(DISTINCT CASE WHEN a.status = 'Selected' THEN s.student_id END) AS placed_students
        FROM students s
        LEFT JOIN applications a ON a.student_id = s.student_id
        GROUP BY s.department
        ORDER BY total_students DESC
        """,
        fetch="all",
    ) or []


def get_package_by_drive() -> list[dict[str, Any]]:
    """Return salary packages per company/role for distribution visualization."""
    return execute_query(
        """
        SELECT CONCAT(c.company_name, ' - ', d.job_role) AS drive_label,
               c.company_name,
               d.salary_package,
               d.status
        FROM placement_drives d
        INNER JOIN companies c ON c.company_id = d.company_id
        ORDER BY d.salary_package DESC
        """,
        fetch="all",
    ) or []


# ---------------------------------------------------------------------------
# Announcements CRUD
# ---------------------------------------------------------------------------
def get_announcements(category: str = "All", limit: Optional[int] = None) -> list[dict[str, Any]]:
    """Fetch placement announcements ordered by pinned state then newest first."""
    clauses: list[str] = []
    params: list[Any] = []
    if category and category != "All":
        clauses.append("a.category = %s")
        params.append(category)
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    limit_sql = f"LIMIT {int(limit)}" if limit else ""

    return execute_query(
        f"""
        SELECT a.*, u.full_name AS author_name
        FROM announcements a
        LEFT JOIN users u ON u.user_id = a.created_by
        {where_sql}
        ORDER BY a.is_pinned DESC, a.created_at DESC
        {limit_sql}
        """,
        params,
        fetch="all",
    ) or []


def create_announcement(title: str, message: str, category: str, is_pinned: bool, created_by: int) -> Tuple[bool, str]:
    """Insert a new placement announcement."""
    title = (title or "").strip()
    message = (message or "").strip()
    if len(title) < 3:
        return False, "Announcement title must be at least 3 characters."
    if len(message) < 5:
        return False, "Announcement message must be at least 5 characters."
    try:
        execute_query(
            """
            INSERT INTO announcements (title, message, category, is_pinned, created_by)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (title, message, category, 1 if is_pinned else 0, created_by),
        )
        return True, "Announcement published successfully!"
    except Exception as exc:
        return False, format_db_error(exc)


def update_announcement(ann_id: int, title: str, message: str, category: str, is_pinned: bool) -> Tuple[bool, str]:
    """Update an existing announcement."""
    title = (title or "").strip()
    message = (message or "").strip()
    if len(title) < 3 or len(message) < 5:
        return False, "Title and message are required."
    try:
        execute_query(
            """
            UPDATE announcements
            SET title = %s, message = %s, category = %s, is_pinned = %s
            WHERE announcement_id = %s
            """,
            (title, message, category, 1 if is_pinned else 0, ann_id),
        )
        return True, "Announcement updated successfully!"
    except Exception as exc:
        return False, format_db_error(exc)


def delete_announcement(ann_id: int) -> Tuple[bool, str]:
    """Delete an announcement by ID."""
    try:
        execute_query("DELETE FROM announcements WHERE announcement_id = %s", (ann_id,))
        return True, "Announcement deleted."
    except Exception as exc:
        return False, format_db_error(exc)


# ---------------------------------------------------------------------------
# CSV Report Builders
# ---------------------------------------------------------------------------
def _to_csv_bytes(rows: list[dict[str, Any]]) -> bytes:
    """Convert list of dicts to UTF-8 CSV bytes."""
    df = pd.DataFrame(rows)
    return df.to_csv(index=False).encode("utf-8")


def get_selected_students_report() -> list[dict[str, Any]]:
    return execute_query(
        """
        SELECT s.roll_no AS Roll_No, s.full_name AS Student_Name, s.department AS Department,
               s.batch_year AS Batch, s.email AS Email, s.mobile AS Mobile,
               s.mca_pct AS MCA_Percent, c.company_name AS Company,
               d.job_role AS Job_Role, d.salary_package AS Package_LPA,
               a.updated_at AS Selection_Date, a.remarks AS Remarks
        FROM applications a
        INNER JOIN students s ON s.student_id = a.student_id
        INNER JOIN placement_drives d ON d.drive_id = a.drive_id
        INNER JOIN companies c ON c.company_id = d.company_id
        WHERE a.status = 'Selected'
        ORDER BY d.salary_package DESC, s.full_name ASC
        """,
        fetch="all",
    ) or []


def get_all_students_report() -> list[dict[str, Any]]:
    return execute_query(
        """
        SELECT s.roll_no AS Roll_No, s.full_name AS Student_Name, s.email AS Email,
               s.mobile AS Mobile, s.department AS Department, s.batch_year AS Batch,
               s.tenth_pct AS Tenth_Percent, s.twelfth_pct AS Twelfth_Percent,
               s.grad_pct AS Grad_Percent, s.mca_pct AS MCA_Percent,
               s.backlogs AS Backlogs, s.skills AS Skills,
               COUNT(DISTINCT a.application_id) AS Applications_Submitted,
               SUM(CASE WHEN a.status = 'Selected' THEN 1 ELSE 0 END) AS Offers_Received
        FROM students s
        LEFT JOIN applications a ON a.student_id = s.student_id
        GROUP BY s.student_id
        ORDER BY s.roll_no ASC
        """,
        fetch="all",
    ) or []


def get_all_applications_report() -> list[dict[str, Any]]:
    return execute_query(
        """
        SELECT a.application_id AS Application_ID, s.roll_no AS Roll_No,
               s.full_name AS Student_Name, s.department AS Department,
               c.company_name AS Company, d.job_role AS Job_Role,
               d.salary_package AS Package_LPA, a.status AS Status,
               a.remarks AS Remarks, a.applied_at AS Applied_At, a.updated_at AS Updated_At
        FROM applications a
        INNER JOIN students s ON s.student_id = a.student_id
        INNER JOIN placement_drives d ON d.drive_id = a.drive_id
        INNER JOIN companies c ON c.company_id = d.company_id
        ORDER BY a.applied_at DESC
        """,
        fetch="all",
    ) or []


def get_all_drives_report() -> list[dict[str, Any]]:
    return execute_query(
        """
        SELECT d.drive_id AS Drive_ID, c.company_name AS Company, d.job_role AS Job_Role,
               d.job_type AS Job_Type, d.location AS Location, d.salary_package AS Package_LPA,
               d.min_mca_pct AS Min_MCA_Pct, d.max_backlogs AS Max_Backlogs,
               d.deadline AS Deadline, d.drive_date AS Drive_Date, d.status AS Status,
               COUNT(DISTINCT a.application_id) AS Total_Applicants,
               SUM(CASE WHEN a.status = 'Selected' THEN 1 ELSE 0 END) AS Total_Selected
        FROM placement_drives d
        INNER JOIN companies c ON c.company_id = d.company_id
        LEFT JOIN applications a ON a.drive_id = d.drive_id
        GROUP BY d.drive_id
        ORDER BY d.deadline DESC
        """,
        fetch="all",
    ) or []


# ---------------------------------------------------------------------------
# UI – Placement Reports & Analytics
# ---------------------------------------------------------------------------
def render_reports_page() -> None:
    """Render Admin Placement Statistics & Downloadable CSV Reports."""
    st.markdown(
        """
        <div class="cc-hero">
            <div class="cc-hero-eyebrow">Analytics & Exports</div>
            <h1 class="cc-hero-title">Placement Statistics & Reports</h1>
            <p class="cc-hero-subtitle">
                Analyze recruitment outcomes, salary package trends, and export clean CSV reports for college administration.
            </p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    metrics = get_admin_dashboard_metrics()
    k1, k2, k3, k4 = st.columns(4)
    for col, label, val, icon, accent, bg, sub in [
        (k1, "Placement Rate", f"{metrics['placement_pct']:.1f}%", "📈", "#16A34A", "#DCFCE7", f"{metrics['placed_students']} / {metrics['total_students']} students placed"),
        (k2, "Total Offers", str(metrics["total_offers"]), "🎉", "#2563EB", "#DBEAFE", "Selected application records"),
        (k3, "Highest Package", f"₹{metrics['highest_package']:.2f} LPA", "💎", "#7C3AED", "#EDE9FE", "Top confirmed offer"),
        (k4, "Average Package", f"₹{metrics['avg_package']:.2f} LPA", "💰", "#0EA5E9", "#E0F2FE", "Mean confirmed offer"),
    ]:
        with col:
            st.markdown(
                f"""
                <div class="cc-metric-card" style="--accent:{accent};--icon-bg:{bg};">
                    <div class="cc-metric-top">
                        <span class="cc-metric-label">{label}</span>
                        <span class="cc-metric-icon">{icon}</span>
                    </div>
                    <div class="cc-metric-value" style="font-size:1.55rem;">{val}</div>
                    <div class="cc-metric-sub">{sub}</div>
                </div>
                """,
                unsafe_allow_html=True,
            )

    c1, c2 = st.columns(2, gap="large")
    with c1:
        st.markdown('<div class="cc-section-header"><h3 class="cc-section-title">🏢 Company-Wise Applications & Selections</h3></div>', unsafe_allow_html=True)
        comp_stats = get_company_wise_stats()
        if comp_stats:
            df_c = pd.DataFrame(comp_stats)
            df_c["applications"] = df_c["applications"].astype(int)
            df_c["shortlisted"] = df_c["shortlisted"].astype(int)
            df_c["selected"] = df_c["selected"].astype(int)
            fig = go.Figure()
            fig.add_trace(go.Bar(name="Applications", x=df_c["company_name"], y=df_c["applications"], marker_color="#1E3A8A"))
            fig.add_trace(go.Bar(name="Shortlisted", x=df_c["company_name"], y=df_c["shortlisted"], marker_color="#38BDF8"))
            fig.add_trace(go.Bar(name="Selected", x=df_c["company_name"], y=df_c["selected"], marker_color="#16A34A"))
            fig.update_layout(
                barmode="group", height=320, margin=dict(t=16, b=24, l=16, r=16),
                paper_bgcolor="#FFFFFF", plot_bgcolor="#FFFFFF",
                legend=dict(orientation="h", y=-0.22, x=0.5, xanchor="center"),
            )
            st.plotly_chart(fig, use_container_width=True)
        else:
            st.info("No company statistics available yet.")

    with c2:
        st.markdown('<div class="cc-section-header"><h3 class="cc-section-title">💼 Salary Packages by Drive (LPA)</h3></div>', unsafe_allow_html=True)
        pkg_rows = get_package_by_drive()
        if pkg_rows:
            df_p = pd.DataFrame(pkg_rows)
            df_p["salary_package"] = df_p["salary_package"].astype(float)
            fig_p = px.bar(
                df_p,
                x="salary_package",
                y="company_name",
                color="status",
                orientation="h",
                hover_data=["drive_label"],
                labels={"salary_package": "Package (LPA)", "company_name": "Company", "status": "Status"},
                color_discrete_map={"Active": "#2563EB", "Upcoming": "#0EA5E9", "Closed": "#94A3B8"},
            )
            fig_p.update_layout(
                height=320, margin=dict(t=16, b=24, l=16, r=16),
                paper_bgcolor="#FFFFFF", plot_bgcolor="#FFFFFF",
                yaxis=dict(categoryorder="total ascending"),
                legend=dict(orientation="h", y=-0.22, x=0.5, xanchor="center"),
            )
            st.plotly_chart(fig_p, use_container_width=True)
        else:
            st.info("No placement drive package records yet.")

    # Department breakdown table
    dept_stats = get_department_stats()
    if dept_stats:
        st.markdown('<div class="cc-section-header"><h3 class="cc-section-title">🎓 Department-Wise Placement Summary</h3></div>', unsafe_allow_html=True)
        dept_rows = []
        for r in dept_stats:
            tot = int(r["total_students"] or 0)
            pl = int(r["placed_students"] or 0)
            dept_rows.append(
                {
                    "Department": r["department"],
                    "Total Students": tot,
                    "Placed Students": pl,
                    "Unplaced Students": tot - pl,
                    "Placement %": round((pl / tot) * 100, 1) if tot > 0 else 0.0,
                }
            )
        st.dataframe(pd.DataFrame(dept_rows), use_container_width=True, hide_index=True)

    # Downloadable CSV Reports
    st.markdown('<div class="cc-section-header"><h3 class="cc-section-title">📥 Export Placement Reports (CSV)</h3></div>', unsafe_allow_html=True)
    ts = datetime.now().strftime("%Y%m%d")
    selected_rows = get_selected_students_report()
    students_rows = get_all_students_report()
    apps_rows = get_all_applications_report()
    drives_rows = get_all_drives_report()

    d1, d2, d3, d4 = st.columns(4)
    with d1:
        st.markdown(f"**Selected Students**\n\n{len(selected_rows)} record(s)")
        st.download_button("⬇️ Download CSV", _to_csv_bytes(selected_rows), f"campusconnect_selected_{ts}.csv", "text/csv", use_container_width=True, disabled=not selected_rows)
    with d2:
        st.markdown(f"**All Students**\n\n{len(students_rows)} record(s)")
        st.download_button("⬇️ Download CSV", _to_csv_bytes(students_rows), f"campusconnect_students_{ts}.csv", "text/csv", use_container_width=True, disabled=not students_rows)
    with d3:
        st.markdown(f"**All Applications**\n\n{len(apps_rows)} record(s)")
        st.download_button("⬇️ Download CSV", _to_csv_bytes(apps_rows), f"campusconnect_applications_{ts}.csv", "text/csv", use_container_width=True, disabled=not apps_rows)
    with d4:
        st.markdown(f"**Placement Drives**\n\n{len(drives_rows)} record(s)")
        st.download_button("⬇️ Download CSV", _to_csv_bytes(drives_rows), f"campusconnect_drives_{ts}.csv", "text/csv", use_container_width=True, disabled=not drives_rows)

    st.markdown("#### Preview: Confirmed Placements Report")
    if selected_rows:
        st.dataframe(pd.DataFrame(selected_rows), use_container_width=True, hide_index=True)
    else:
        st.info("No students have been marked as Selected yet.")


# ---------------------------------------------------------------------------
# UI – Announcements Manager (Admin) & Feed (Student)
# ---------------------------------------------------------------------------
def render_announcements_manager(admin_user_id: int) -> None:
    """Render Admin Announcements Management console."""
    st.markdown(
        """
        <div class="cc-hero">
            <div class="cc-hero-eyebrow">Campus Notice Board</div>
            <h1 class="cc-hero-title">Placement Announcements</h1>
            <p class="cc-hero-subtitle">
                Publish drive notifications, deadlines, workshop schedules, and selection results directly to student dashboards.
            </p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    tab_view, tab_new = st.tabs(["📢  Manage Announcements", "➕  Post Announcement"])

    with tab_new:
        with st.form("create_ann_form", clear_on_submit=True):
            title = st.text_input("Announcement Title *", placeholder="e.g., Infosys Pre-Placement Talk Tomorrow")
            c1, c2 = st.columns([1.4, 1.0])
            with c1:
                category = st.selectbox("Category", _ANNOUNCEMENT_CATEGORIES)
            with c2:
                st.write("")
                is_pinned = st.checkbox("📌 Pin to top of notice board")
            message = st.text_area("Message *", height=130, placeholder="Write clear instructions, date/time, venue, or links...")
            if st.form_submit_button("Publish Announcement", type="primary", use_container_width=True):
                ok, msg = create_announcement(title, message, category, is_pinned, admin_user_id)
                (st.success if ok else st.error)(msg)
                if ok:
                    st.rerun()

    with tab_view:
        cat_filter = st.selectbox("Filter Category", ["All", *_ANNOUNCEMENT_CATEGORIES], key="adm_ann_cat")
        anns = get_announcements(category=cat_filter)
        if not anns:
            st.info("No announcements found.")
            return

        for ann in anns:
            pin = "📌 " if ann.get("is_pinned") else ""
            cls = "cc-item-card pinned" if ann.get("is_pinned") else "cc-item-card"
            dt = ann["created_at"].strftime("%d %b %Y, %I:%M %p") if ann.get("created_at") else ""
            st.markdown(
                f"""
                <div class="{cls}" style="margin-bottom:0.45rem;">
                    <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
                        <span class="cc-item-title">{pin}{html.escape(ann['title'])}</span>
                        <span class="cc-badge cc-badge-info">{html.escape(ann['category'])}</span>
                    </div>
                    <div class="cc-item-body">{html.escape(ann['message'])}</div>
                    <div class="cc-item-meta" style="margin-top:0.5rem;">Posted {dt} · by {html.escape(ann.get('author_name') or 'Admin')}</div>
                </div>
                """,
                unsafe_allow_html=True,
            )
            with st.expander(f"Edit / Delete · {ann['title']}"):
                with st.form(f"edit_ann_{ann['announcement_id']}"):
                    et = st.text_input("Title", value=ann["title"])
                    ec1, ec2 = st.columns([1.4, 1.0])
                    with ec1:
                        ecat = st.selectbox(
                            "Category",
                            _ANNOUNCEMENT_CATEGORIES,
                            index=_ANNOUNCEMENT_CATEGORIES.index(ann["category"]),
                        )
                    with ec2:
                        st.write("")
                        epin = st.checkbox("📌 Pin", value=bool(ann.get("is_pinned")))
                    em = st.text_area("Message", value=ann["message"])
                    if st.form_submit_button("Save Changes", type="primary"):
                        ok, msg = update_announcement(ann["announcement_id"], et, em, ecat, epin)
                        (st.success if ok else st.error)(msg)
                        if ok:
                            st.rerun()
                if st.button("🗑️ Delete Announcement", key=f"del_ann_{ann['announcement_id']}"):
                    ok, msg = delete_announcement(ann["announcement_id"])
                    (st.success if ok else st.error)(msg)
                    if ok:
                        st.rerun()


def render_announcements_feed() -> None:
    """Render Student read-only Placement Announcements board."""
    st.markdown(
        """
        <div class="cc-hero">
            <div class="cc-hero-eyebrow">Campus Notice Board</div>
            <h1 class="cc-hero-title">Placement Announcements</h1>
            <p class="cc-hero-subtitle">
                Official updates from the Training & Placement Cell regarding drives, deadlines, workshops, and results.
            </p>
        </div>
        """,
        unsafe_allow_html=True,
    )
    cat_filter = st.selectbox("Filter by Category", ["All", *_ANNOUNCEMENT_CATEGORIES], key="stu_ann_cat")
    anns = get_announcements(category=cat_filter)
    if not anns:
        st.markdown(
            """
            <div class="cc-empty-state">
                <div class="cc-empty-title">No announcements in this category</div>
                Check back later for new placement cell updates.
            </div>
            """,
            unsafe_allow_html=True,
        )
        return

    for ann in anns:
        pin = "📌 PINNED · " if ann.get("is_pinned") else ""
        cls = "cc-item-card pinned" if ann.get("is_pinned") else "cc-item-card"
        dt = ann["created_at"].strftime("%d %b %Y, %I:%M %p") if ann.get("created_at") else ""
        st.markdown(
            f"""
            <div class="{cls}">
                <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
                    <span class="cc-item-title">{pin}{html.escape(ann['title'])}</span>
                    <span class="cc-badge cc-badge-info">{html.escape(ann['category'])}</span>
                </div>
                <div class="cc-item-body">{html.escape(ann['message'])}</div>
                <div class="cc-item-meta" style="margin-top:0.55rem;">Published {dt} · {html.escape(ann.get('author_name') or 'Placement Officer')}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
