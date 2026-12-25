"""
Executive Admin / Placement Officer Dashboard for CampusConnect.
Displays 6 KPI metric cards, interactive Plotly charts, recent applications, and quick actions.
"""

from __future__ import annotations

import html
from typing import Any

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from modules.applications import get_all_applications
from modules.reports import (
    get_admin_dashboard_metrics,
    get_announcements,
    get_company_wise_stats,
    get_status_breakdown,
)


def render_admin_dashboard(user: dict[str, Any]) -> None:
    """Render the Admin / Placement Officer Executive Dashboard."""
    metrics = get_admin_dashboard_metrics()
    status_rows = get_status_breakdown()
    company_stats = get_company_wise_stats()
    recent_apps = get_all_applications()[:8]
    recent_anns = get_announcements(limit=3)

    st.markdown(
        f"""
        <div class="cc-hero">
            <div class="cc-hero-eyebrow">Admin Control Center · Placement Cell</div>
            <h1 class="cc-hero-title">Welcome, {html.escape(user.get('full_name', 'Placement Officer'))}</h1>
            <p class="cc-hero-subtitle">
                Monitor live campus recruitment metrics, active drives, student applications, and confirmed placement offers at a glance.
            </p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # Row 1: 3 Primary KPIs | Row 2: 3 Secondary KPIs (6 required metrics)
    r1 = st.columns(3, gap="medium")
    r2 = st.columns(3, gap="medium")

    row1_cards = [
        (r1[0], "Total Registered Students", str(metrics["total_students"]), "🎓", "#2563EB", "#DBEAFE", "Across all active batches"),
        (r1[1], "Total Companies", str(metrics["total_companies"]), "🏢", "#0F2347", "#E2E8F0", "Registered recruiting partners"),
        (r1[2], "Active Placement Drives", str(metrics["active_drives"]), "🚀", "#0EA5E9", "#E0F2FE", f"{metrics['total_drives']} total drives created"),
    ]
    row2_cards = [
        (r2[0], "Total Applications", str(metrics["total_applications"]), "📝", "#7C3AED", "#EDE9FE", "Submitted across all drives"),
        (r2[1], "Selected Students", str(metrics["placed_students"]), "🏆", "#16A34A", "#DCFCE7", f"{metrics['total_offers']} total offer letter(s)"),
        (r2[2], "Placement Percentage", f"{metrics['placement_pct']:.1f}%", "📈", "#059669", "#D1FAE5", f"Avg pkg: ₹{metrics['avg_package']:.2f} LPA · Top: ₹{metrics['highest_package']:.2f} LPA"),
    ]

    for col, label, val, icon, accent, bg, sub in row1_cards + row2_cards:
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

    # Quick Navigation Actions
    qa1, qa2, qa3, qa4 = st.columns(4)
    if qa1.button("➕ Manage Companies", use_container_width=True):
        st.session_state["nav_page"] = "Companies"
        st.rerun()
    if qa2.button("🚀 Placement Drives", use_container_width=True):
        st.session_state["nav_page"] = "Placement Drives"
        st.rerun()
    if qa3.button("📋 Review Applications", type="primary", use_container_width=True):
        st.session_state["nav_page"] = "Applications"
        st.rerun()
    if qa4.button("📥 Placement Reports", use_container_width=True):
        st.session_state["nav_page"] = "Reports & Analytics"
        st.rerun()

    st.markdown("<div style='height:0.5rem'></div>", unsafe_allow_html=True)

    # Interactive Charts Row
    ch1, ch2 = st.columns([1.0, 1.35], gap="large")
    with ch1:
        st.markdown('<div class="cc-section-header"><h3 class="cc-section-title">🎯 Application Status Distribution</h3></div>', unsafe_allow_html=True)
        if status_rows:
            color_map = {
                "Pending": "#F59E0B",
                "Shortlisted": "#2563EB",
                "Selected": "#16A34A",
                "Rejected": "#DC2626",
            }
            labels = [r["status"] for r in status_rows]
            values = [int(r["count"]) for r in status_rows]
            colors = [color_map.get(lbl, "#64748B") for lbl in labels]
            fig_pie = go.Figure(
                data=[
                    go.Pie(
                        labels=labels,
                        values=values,
                        hole=0.58,
                        marker=dict(colors=colors, line=dict(color="#FFFFFF", width=2)),
                        textinfo="label+value",
                        hovertemplate="%{label}: <b>%{value}</b> (%{percent})<extra></extra>",
                    )
                ]
            )
            fig_pie.update_layout(
                height=315,
                margin=dict(t=16, b=16, l=16, r=16),
                paper_bgcolor="#FFFFFF",
                plot_bgcolor="#FFFFFF",
                legend=dict(orientation="h", y=-0.12, x=0.5, xanchor="center"),
            )
            st.plotly_chart(fig_pie, use_container_width=True)
        else:
            st.info("No applications recorded yet.")

    with ch2:
        st.markdown('<div class="cc-section-header"><h3 class="cc-section-title">🏢 Company-Wise Applications & Selections</h3></div>', unsafe_allow_html=True)
        if company_stats:
            df_cs = pd.DataFrame(company_stats)
            df_cs["applications"] = df_cs["applications"].astype(int)
            df_cs["shortlisted"] = df_cs["shortlisted"].astype(int)
            df_cs["selected"] = df_cs["selected"].astype(int)
            fig_bar = go.Figure()
            fig_bar.add_trace(
                go.Bar(
                    name="Applications",
                    x=df_cs["company_name"],
                    y=df_cs["applications"],
                    marker_color="#0F2347",
                )
            )
            fig_bar.add_trace(
                go.Bar(
                    name="Shortlisted",
                    x=df_cs["company_name"],
                    y=df_cs["shortlisted"],
                    marker_color="#2563EB",
                )
            )
            fig_bar.add_trace(
                go.Bar(
                    name="Selected",
                    x=df_cs["company_name"],
                    y=df_cs["selected"],
                    marker_color="#16A34A",
                )
            )
            fig_bar.update_layout(
                barmode="group",
                height=315,
                margin=dict(t=16, b=24, l=16, r=16),
                paper_bgcolor="#FFFFFF",
                plot_bgcolor="#FFFFFF",
                legend=dict(orientation="h", y=-0.2, x=0.5, xanchor="center"),
                yaxis=dict(gridcolor="#E2E8F0"),
            )
            st.plotly_chart(fig_bar, use_container_width=True)
        else:
            st.info("Add companies and drives to view recruiting analytics.")

    # Bottom Row: Recent Applications & Recent Announcements
    b1, b2 = st.columns([1.45, 1.0], gap="large")
    with b1:
        st.markdown('<div class="cc-section-header"><h3 class="cc-section-title">🕒 Recent Applications</h3></div>', unsafe_allow_html=True)
        if recent_apps:
            df_ra = pd.DataFrame(
                [
                    {
                        "Student": a["student_name"],
                        "Roll No": a["roll_no"],
                        "Company": a["company_name"],
                        "Role": a["job_role"],
                        "Package (LPA)": float(a["salary_package"]),
                        "Status": a["status"],
                        "Applied": a["applied_at"].strftime("%d %b %Y") if a.get("applied_at") else "",
                    }
                    for a in recent_apps
                ]
            )
            st.dataframe(df_ra, use_container_width=True, hide_index=True)
        else:
            st.info("No student applications submitted yet.")

    with b2:
        st.markdown('<div class="cc-section-header"><h3 class="cc-section-title">📢 Latest Announcements</h3></div>', unsafe_allow_html=True)
        if recent_anns:
            for ann in recent_anns:
                pin = "📌 " if ann.get("is_pinned") else ""
                cls = "cc-item-card pinned" if ann.get("is_pinned") else "cc-item-card"
                dt = ann["created_at"].strftime("%d %b %Y") if ann.get("created_at") else ""
                st.markdown(
                    f"""
                    <div class="{cls}" style="padding:0.85rem 1.05rem;">
                        <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
                            <span style="font-weight:700;color:#0F2347;font-size:0.88rem;">{pin}{html.escape(ann['title'])}</span>
                            <span class="cc-badge cc-badge-info">{html.escape(ann['category'])}</span>
                        </div>
                        <div style="font-size:0.79rem;color:#64748B;margin-top:0.35rem;">{dt}</div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
        else:
            st.info("No announcements posted yet.")
