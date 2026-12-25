"""
Company management module for CampusConnect.
Provides full CRUD for Admin/Placement Officer and a recruiting showcase for Students.
"""

from __future__ import annotations

import html
from typing import Any, Optional, Tuple

import pandas as pd
import pymysql
import streamlit as st

from database.db_connection import execute_query, format_db_error
from modules.authentication import normalize_mobile, validate_email, validate_mobile


# ---------------------------------------------------------------------------
# Database Operations
# ---------------------------------------------------------------------------
def get_all_companies(search: str = "", industry: str = "All") -> list[dict[str, Any]]:
    """Fetch companies with drive counts, optionally filtered by search/industry."""
    clauses: list[str] = []
    params: list[Any] = []

    if search.strip():
        like = f"%{search.strip()}%"
        clauses.append("(c.company_name LIKE %s OR c.location LIKE %s OR c.hr_name LIKE %s)")
        params.extend([like, like, like])
    if industry and industry != "All":
        clauses.append("c.industry = %s")
        params.append(industry)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    query = f"""
        SELECT c.*,
               COUNT(DISTINCT d.drive_id) AS total_drives,
               SUM(CASE WHEN d.status = 'Active' THEN 1 ELSE 0 END) AS active_drives,
               MAX(d.salary_package) AS top_package
        FROM companies c
        LEFT JOIN placement_drives d ON d.company_id = c.company_id
        {where_sql}
        GROUP BY c.company_id
        ORDER BY c.company_name ASC
    """
    return execute_query(query, params, fetch="all") or []


def get_company_industries() -> list[str]:
    """Return distinct industries present in the companies table."""
    rows = execute_query("SELECT DISTINCT industry FROM companies ORDER BY industry", fetch="all") or []
    return [r["industry"] for r in rows if r.get("industry")]


def get_company_by_id(company_id: int) -> Optional[dict[str, Any]]:
    """Fetch a single company record by primary key."""
    return execute_query(
        "SELECT * FROM companies WHERE company_id = %s LIMIT 1",
        (company_id,),
        fetch="one",
    )


def add_company(
    company_name: str,
    industry: str,
    location: str,
    website: str = "",
    hr_name: str = "",
    hr_email: str = "",
    hr_phone: str = "",
    description: str = "",
) -> Tuple[bool, str]:
    """Validate and insert a new recruiting company."""
    company_name = (company_name or "").strip()
    industry = (industry or "").strip()
    location = (location or "").strip()
    website = (website or "").strip()
    hr_email = (hr_email or "").strip()
    hr_phone_clean = normalize_mobile(hr_phone) if hr_phone and hr_phone.strip() else ""

    if len(company_name) < 2:
        return False, "Company name is required (at least 2 characters)."
    if not industry:
        return False, "Industry sector is required."
    if not location:
        return False, "Company location is required."
    if hr_email and not validate_email(hr_email):
        return False, "Please enter a valid HR email address."
    if hr_phone_clean and not validate_mobile(hr_phone_clean):
        return False, "Please enter a valid 10-digit HR mobile number."
    if website and not website.startswith(("http://", "https://")):
        website = f"https://{website}"

    try:
        execute_query(
            """
            INSERT INTO companies (
                company_name, industry, website, location,
                hr_name, hr_email, hr_phone, description
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                company_name,
                industry,
                website or None,
                location,
                (hr_name or "").strip() or None,
                hr_email or None,
                hr_phone_clean or None,
                (description or "").strip() or None,
            ),
            fetch="lastrowid",
        )
        return True, f"Company '{company_name}' added successfully!"
    except pymysql.err.IntegrityError:
        return False, f"A company named '{company_name}' already exists."
    except Exception as exc:
        return False, format_db_error(exc)


def update_company(
    company_id: int,
    company_name: str,
    industry: str,
    location: str,
    website: str = "",
    hr_name: str = "",
    hr_email: str = "",
    hr_phone: str = "",
    description: str = "",
) -> Tuple[bool, str]:
    """Validate and update an existing company."""
    company_name = (company_name or "").strip()
    industry = (industry or "").strip()
    location = (location or "").strip()
    website = (website or "").strip()
    hr_email = (hr_email or "").strip()
    hr_phone_clean = normalize_mobile(hr_phone) if hr_phone and hr_phone.strip() else ""

    if len(company_name) < 2:
        return False, "Company name is required."
    if not industry:
        return False, "Industry sector is required."
    if not location:
        return False, "Company location is required."
    if hr_email and not validate_email(hr_email):
        return False, "Please enter a valid HR email address."
    if hr_phone_clean and not validate_mobile(hr_phone_clean):
        return False, "Please enter a valid 10-digit HR mobile number."
    if website and not website.startswith(("http://", "https://")):
        website = f"https://{website}"

    try:
        execute_query(
            """
            UPDATE companies
            SET company_name = %s, industry = %s, website = %s, location = %s,
                hr_name = %s, hr_email = %s, hr_phone = %s, description = %s
            WHERE company_id = %s
            """,
            (
                company_name,
                industry,
                website or None,
                location,
                (hr_name or "").strip() or None,
                hr_email or None,
                hr_phone_clean or None,
                (description or "").strip() or None,
                company_id,
            ),
        )
        return True, f"Company '{company_name}' updated successfully!"
    except pymysql.err.IntegrityError:
        return False, f"Another company named '{company_name}' already exists."
    except Exception as exc:
        return False, format_db_error(exc)


def delete_company(company_id: int) -> Tuple[bool, str]:
    """Delete a company (cascades to its placement drives and applications)."""
    try:
        comp = get_company_by_id(company_id)
        if not comp:
            return False, "Company record not found."
        execute_query("DELETE FROM companies WHERE company_id = %s", (company_id,))
        return True, f"Company '{comp['company_name']}' deleted successfully."
    except Exception as exc:
        return False, format_db_error(exc)


# ---------------------------------------------------------------------------
# Admin UI – Full CRUD
# ---------------------------------------------------------------------------
def render_company_management() -> None:
    """Render Admin Company Management console."""
    st.markdown(
        """
        <div class="cc-hero">
            <div class="cc-hero-eyebrow">Admin Workspace</div>
            <h1 class="cc-hero-title">Company Management</h1>
            <p class="cc-hero-subtitle">
                Manage recruiting partners, HR contact information, industry sectors, and linked placement drives.
            </p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    tab_dir, tab_add, tab_edit = st.tabs(["🏢  Company Directory", "➕  Add New Company", "✏️  Edit / Delete Company"])

    with tab_dir:
        fcol1, fcol2, fcol3 = st.columns([2.2, 1.3, 0.8])
        with fcol1:
            search = st.text_input("Search companies", placeholder="Search by name, location, or HR contact...", label_visibility="collapsed")
        with fcol2:
            industries = ["All"] + get_company_industries()
            industry_filter = st.selectbox("Industry", industries, label_visibility="collapsed")
        with fcol3:
            view_mode = st.selectbox("View", ["Cards", "Table"], label_visibility="collapsed")

        companies = get_all_companies(search=search, industry=industry_filter)
        if not companies:
            st.markdown(
                """
                <div class="cc-empty-state">
                    <div class="cc-empty-title">No companies found</div>
                    Try clearing your search filters or add a new recruiting company.
                </div>
                """,
                unsafe_allow_html=True,
            )
        elif view_mode == "Table":
            df = pd.DataFrame(
                [
                    {
                        "Company": c["company_name"],
                        "Industry": c["industry"],
                        "Location": c["location"],
                        "HR Contact": c.get("hr_name") or "—",
                        "HR Email": c.get("hr_email") or "—",
                        "Total Drives": int(c.get("total_drives") or 0),
                        "Active Drives": int(c.get("active_drives") or 0),
                        "Top Package (LPA)": float(c["top_package"]) if c.get("top_package") is not None else 0.0,
                    }
                    for c in companies
                ]
            )
            st.dataframe(df, use_container_width=True, hide_index=True)
        else:
            for c in companies:
                active = int(c.get("active_drives") or 0)
                total = int(c.get("total_drives") or 0)
                top_pkg = f"₹{float(c['top_package']):.2f} LPA" if c.get("top_package") else "No drives yet"
                website_html = (
                    f'<a href="{html.escape(c["website"])}" target="_blank" style="color:#2563EB;text-decoration:none;font-weight:600;">Visit Website ↗</a>'
                    if c.get("website")
                    else ""
                )
                hr_info = " · ".join(
                    x for x in [
                        html.escape(c["hr_name"]) if c.get("hr_name") else "",
                        html.escape(c["hr_email"]) if c.get("hr_email") else "",
                        html.escape(c["hr_phone"]) if c.get("hr_phone") else "",
                    ]
                    if x
                ) or "No HR contact listed"
                st.markdown(
                    f"""
                    <div class="cc-item-card">
                        <div style="display:flex;justify-content:space-between;align-items:flex-start;flex-wrap:wrap;gap:10px;">
                            <div>
                                <div class="cc-item-title">🏢 {html.escape(c['company_name'])}</div>
                                <div class="cc-item-meta">
                                    {html.escape(c['industry'])} &nbsp;·&nbsp; 📍 {html.escape(c['location'])}
                                </div>
                            </div>
                            <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
                                <span class="cc-badge cc-badge-info">{total} Drive(s) · {active} Active</span>
                                <span class="cc-package">{top_pkg}</span>
                            </div>
                        </div>
                        <div class="cc-item-body">{html.escape(c.get('description') or 'No company overview added yet.')}</div>
                        <div style="margin-top:0.75rem;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;font-size:0.82rem;color:#64748B;">
                            <span><strong>HR:</strong> {hr_info}</span>
                            <span>{website_html}</span>
                        </div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )

    with tab_add:
        with st.form("add_company_form", clear_on_submit=True):
            st.markdown("#### Register a Recruiting Company")
            c1, c2 = st.columns(2)
            with c1:
                name = st.text_input("Company Name *", placeholder="e.g., Microsoft India")
                industry = st.text_input("Industry Sector *", placeholder="e.g., Software & Cloud")
                location = st.text_input("Headquarters / Job Locations *", placeholder="e.g., Bengaluru / Hyderabad")
                website = st.text_input("Website URL", placeholder="https://www.company.com")
            with c2:
                hr_name = st.text_input("HR / Recruiter Name", placeholder="e.g., Sunita Rao")
                hr_email = st.text_input("HR Email", placeholder="careers@company.com")
                hr_phone = st.text_input("HR Phone (10 digits)", placeholder="9876543210")
            description = st.text_area("Company Overview", placeholder="Brief description about the company, culture, and roles offered...")
            submitted = st.form_submit_button("Add Company", type="primary", use_container_width=True)
            if submitted:
                ok, msg = add_company(name, industry, location, website, hr_name, hr_email, hr_phone, description)
                if ok:
                    st.success(msg)
                    st.rerun()
                else:
                    st.error(msg)

    with tab_edit:
        companies_all = get_all_companies()
        if not companies_all:
            st.info("No companies available to edit yet. Add a company first.")
            return

        options = {f"{c['company_name']} ({c['industry']})": c for c in companies_all}
        selected_label = st.selectbox("Select Company to Edit or Delete", list(options.keys()))
        comp = options[selected_label]

        with st.form(f"edit_company_form_{comp['company_id']}"):
            c1, c2 = st.columns(2)
            with c1:
                u_name = st.text_input("Company Name *", value=comp["company_name"])
                u_industry = st.text_input("Industry Sector *", value=comp["industry"])
                u_location = st.text_input("Location *", value=comp["location"])
                u_website = st.text_input("Website URL", value=comp.get("website") or "")
            with c2:
                u_hr_name = st.text_input("HR Name", value=comp.get("hr_name") or "")
                u_hr_email = st.text_input("HR Email", value=comp.get("hr_email") or "")
                u_hr_phone = st.text_input("HR Phone", value=comp.get("hr_phone") or "")
            u_desc = st.text_area("Company Overview", value=comp.get("description") or "")
            save_btn = st.form_submit_button("Save Changes", type="primary", use_container_width=True)
            if save_btn:
                ok, msg = update_company(
                    comp["company_id"], u_name, u_industry, u_location,
                    u_website, u_hr_name, u_hr_email, u_hr_phone, u_desc,
                )
                if ok:
                    st.success(msg)
                    st.rerun()
                else:
                    st.error(msg)

        st.markdown("##### Danger Zone")
        linked = int(comp.get("total_drives") or 0)
        if linked > 0:
            st.warning(
                f"Deleting **{comp['company_name']}** will also permanently remove **{linked}** linked placement drive(s) and their applications."
            )
        confirm_del = st.checkbox(f"I understand and want to permanently delete {comp['company_name']}", key=f"del_chk_{comp['company_id']}")
        if st.button("🗑️ Delete Company", disabled=not confirm_del, key=f"del_btn_{comp['company_id']}"):
            ok, msg = delete_company(comp["company_id"])
            if ok:
                st.success(msg)
                st.rerun()
            else:
                st.error(msg)


# ---------------------------------------------------------------------------
# Student UI – Read-Only Recruiting Partners Showcase
# ---------------------------------------------------------------------------
def render_company_showcase() -> None:
    """Display recruiting partner companies for students."""
    st.markdown(
        """
        <div class="cc-hero">
            <div class="cc-hero-eyebrow">Campus Recruiters</div>
            <h1 class="cc-hero-title">Participating Companies</h1>
            <p class="cc-hero-subtitle">
                Explore organizations partnering with our college placement cell and view active openings.
            </p>
        </div>
        """,
        unsafe_allow_html=True,
    )
    fcol1, fcol2 = st.columns([2.2, 1.2])
    with fcol1:
        search = st.text_input("Search recruiting companies", placeholder="Search by name or location...", label_visibility="collapsed")
    with fcol2:
        industry_filter = st.selectbox("Filter by industry", ["All"] + get_company_industries(), label_visibility="collapsed")

    companies = get_all_companies(search=search, industry=industry_filter)
    if not companies:
        st.markdown(
            """
            <div class="cc-empty-state">
                <div class="cc-empty-title">No matching companies found</div>
                Try a different keyword or industry filter.
            </div>
            """,
            unsafe_allow_html=True,
        )
        return

    cols = st.columns(2, gap="medium")
    for idx, c in enumerate(companies):
        active = int(c.get("active_drives") or 0)
        top_pkg = f"Up to ₹{float(c['top_package']):.2f} LPA" if c.get("top_package") else "Upcoming Drives"
        website_html = (
            f'<a href="{html.escape(c["website"])}" target="_blank" style="color:#2563EB;text-decoration:none;font-weight:600;">Company Website ↗</a>'
            if c.get("website")
            else ""
        )
        with cols[idx % 2]:
            st.markdown(
                f"""
                <div class="cc-item-card">
                    <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;flex-wrap:wrap;">
                        <div>
                            <div class="cc-item-title">🏢 {html.escape(c['company_name'])}</div>
                            <div class="cc-item-meta">{html.escape(c['industry'])} · 📍 {html.escape(c['location'])}</div>
                        </div>
                        <span class="cc-badge {'cc-badge-active' if active > 0 else 'cc-badge-upcoming'}">
                            {active} Active Drive(s)
                        </span>
                    </div>
                    <div class="cc-item-body">{html.escape(c.get('description') or 'Recruiting partner of CampusConnect.')}</div>
                    <div style="margin-top:0.8rem;display:flex;justify-content:space-between;align-items:center;font-size:0.82rem;">
                        <span class="cc-package">{top_pkg}</span>
                        <span>{website_html}</span>
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )
