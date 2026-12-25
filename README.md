# CampusConnect – College Placement Management System

A modern, full-stack **College Placement Management System** built as an MCA mini project using **Streamlit, Python, MySQL 8.0, PyMySQL, Plotly, and custom CSS**.

CampusConnect provides a single SaaS-style workspace for **Students** and **Admin / Placement Officers** to manage profiles, resumes, recruiting companies, placement drives, eligibility checks, job applications, announcements, and placement reports.

---

## Features

### Student Portal
- Secure registration and login with **PBKDF2-HMAC-SHA256** salted password hashing.
- Personalized **Student Dashboard** with profile completion progress, KPI cards, application status chart, recommended eligible drives, and recent announcements.
- Tabbed **My Profile** editor covering:
  - Personal information (name, mobile, DOB, gender, department, batch, address)
  - Academic details (10th, 12th, Graduation, MCA %, active backlogs) with validation
  - Technical skills with tag preview & career summary
  - **PDF Resume upload** (strict `.pdf` extension, `%PDF-` header check, 5 MB limit)
  - Password change
- **Placement Opportunities** portal with search, filters, automatic eligibility badges, and one-click apply.
- **Application Tracker** preventing duplicates and displaying a chronological status history timeline (`Pending` → `Shortlisted` → `Selected` / `Rejected`).
- Recruiting **Companies** showcase and **Announcements** notice board.

### Admin / Placement Officer Portal
- Executive **Admin Dashboard** with 6 KPI cards:
  1. Total Registered Students
  2. Total Companies
  3. Active Placement Drives
  4. Total Applications
  5. Selected Students
  6. Placement Percentage
- Interactive **Plotly** charts (application status donut, company-wise grouped bars, salary package distribution).
- **Registered Students** directory with search, department, min-MCA %, and placement status filters plus resume downloads.
- **Company Management** (add, search, filter, view toggle, edit, and safe delete).
- **Placement Drive Management** (create, edit, delete drives with role, package in LPA, academic cutoffs, max backlogs, deadlines, and status).
- **Application Management** (review submissions, download resumes, shortlist / select / reject / reset pending with remarks and full audit trail).
- **Placement Reports & Analytics** with 4 downloadable **CSV exports** (Selected Students, All Students, All Applications, Placement Drives).
- **Announcements Manager** (create, pin/unpin, categorize, edit, delete).

---

## Project Structure

```text
CampusConnect/
├── app.py                     # Main Streamlit entry point & router
├── .env.example               # MySQL configuration template
├── requirements.txt           # Python dependencies
├── README.md                  # Documentation & setup guide
├── database/
│   ├── __init__.py
│   ├── db_connection.py       # PyMySQL connection & query helpers
│   └── setup_database.py      # Auto-creates campusconnect_db, tables & seed data
├── modules/
│   ├── __init__.py
│   ├── authentication.py      # Hashing, validation, login & registration UI
│   ├── student.py             # Student dashboard, profile, resume upload, directory
│   ├── admin.py               # Admin executive dashboard
│   ├── companies.py           # Company CRUD & student showcase
│   ├── placements.py          # Drives CRUD & eligibility engine
│   ├── applications.py        # Apply, status transitions & history timeline
│   └── reports.py             # Analytics, CSV reports & announcements CRUD
├── assets/
│   └── style.css              # Custom navy/blue/white SaaS theme
└── uploads/                   # Runtime storage for student PDF resumes
```

---

## Database Schema (`campusconnect_db`)

Created automatically on first run (or via `python database/setup_database.py`):

1. `users` — login credentials, hashed password, role (`student` / `admin`)
2. `students` — student personal info, academic percentages, backlogs, skills, resume path
3. `companies` — recruiting partner directory & HR contacts
4. `placement_drives` — job roles, salary packages (LPA), eligibility cutoffs, deadlines, status
5. `applications` — student-to-drive applications with `UNIQUE(student_id, drive_id)` constraint
6. `application_status_history` — audit trail recording every status transition and remark
7. `announcements` — categorized and pinnable placement notices

---

## Installation & Setup Guide

### Prerequisites
- **Python 3.10 – 3.13** recommended (for prebuilt binary wheels of `pandas` / `pyarrow` / `streamlit`)
- **MySQL 8.0** installed and running locally (e.g., MySQL Installer, XAMPP, or MariaDB/MySQL Service)

### 1. Navigate to the Project Folder
```powershell
cd C:\Users\Tejaswini\.gemini\antigravity\scratch\CampusConnect
```

### 2. Install Dependencies
```powershell
pip install -r requirements.txt
```

### 3. Configure MySQL Credentials
Copy `.env.example` to `.env` and enter your MySQL 8.0 password:
```env
DB_HOST=localhost
DB_PORT=3306
DB_USER=root
DB_PASSWORD=your_mysql_password
DB_NAME=campusconnect_db
```
*(Alternatively, you can launch the app directly and enter credentials right inside the guided Database Setup screen in your browser!)*

### 4. Initialize the Database (Optional — also runs automatically on startup)
```powershell
python database/setup_database.py
```

### 5. Run CampusConnect
```powershell
streamlit run app.py
```
Open your browser at `http://localhost:8501`.

---

## Sample Login Credentials

| Role | Email | Password |
| :--- | :--- | :--- |
| **Admin / Placement Officer** | `admin@campusconnect.edu` | `Admin@123` |
| **Student (Aarav Sharma)** | `aarav.sharma@student.edu` | `Student@123` |
| **Student (Priya Patel)** | `priya.patel@student.edu` | `Student@123` |
| **Student (Rohan Verma)** | `rohan.verma@student.edu` | `Student@123` |
| **Student (Ananya Iyer)** | `ananya.iyer@student.edu` | `Student@123` |

*(You can also register brand-new students from the **Student Registration** tab.)*

---

## Troubleshooting

- **Cannot connect to MySQL server (2003):** Ensure the MySQL 8.0 service is started (`services.msc` → `MySQL80` → Start).
- **Access denied (1045):** Check `DB_USER` and `DB_PASSWORD` inside `.env` or on the guided connection screen.
- **Resume upload rejected:** Ensure the file is a valid `.pdf` document under 5 MB.
- **Windows Python alias warning:** If `python` fails with "cannot be accessed", run using the full path to your installed Python executable or a virtual environment (`python -m venv .venv`).
