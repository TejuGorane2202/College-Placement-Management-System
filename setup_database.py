"""
Database schema creator and sample data seeder for CampusConnect.

Creates the `campusconnect_db` database (if missing) and all required tables:
    1. users
    2. students
    3. companies
    4. placement_drives
    5. applications
    6. announcements
    7. application_status_history (audit trail of status transitions)

Run directly to initialize the database from the command line:
    python database/setup_database.py
"""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import sys
from datetime import date, timedelta
from typing import Tuple

# Ensure project root is importable when executed as a standalone script.
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from database.db_connection import format_db_error, get_connection, get_db_name

_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9_]+$")


def _hash_password_for_seed(password: str, iterations: int = 200_000) -> str:
    """Hash a password with PBKDF2-HMAC-SHA256 matching modules.authentication."""
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), iterations)
    return f"pbkdf2_sha256${iterations}${salt}${dk.hex()}"


def _table_statements() -> list[str]:
    """Return ordered DDL statements creating all CampusConnect tables."""
    return [
        """
        CREATE TABLE IF NOT EXISTS users (
            user_id INT AUTO_INCREMENT PRIMARY KEY,
            full_name VARCHAR(120) NOT NULL,
            email VARCHAR(150) NOT NULL UNIQUE,
            password_hash VARCHAR(255) NOT NULL,
            role ENUM('student', 'admin') NOT NULL DEFAULT 'student',
            is_active TINYINT(1) NOT NULL DEFAULT 1,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            INDEX idx_users_role (role),
            INDEX idx_users_email (email)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
        """,
        """
        CREATE TABLE IF NOT EXISTS students (
            student_id INT AUTO_INCREMENT PRIMARY KEY,
            user_id INT NOT NULL UNIQUE,
            roll_no VARCHAR(40) NOT NULL UNIQUE,
            full_name VARCHAR(120) NOT NULL,
            email VARCHAR(150) NOT NULL UNIQUE,
            mobile VARCHAR(15) NOT NULL,
            dob DATE NULL,
            gender ENUM('Male', 'Female', 'Other', 'Prefer not to say') NULL,
            address VARCHAR(300) NULL,
            department VARCHAR(80) NOT NULL DEFAULT 'MCA',
            batch_year INT NOT NULL DEFAULT 2026,
            tenth_pct DECIMAL(5, 2) NULL,
            twelfth_pct DECIMAL(5, 2) NULL,
            grad_pct DECIMAL(5, 2) NULL,
            mca_pct DECIMAL(5, 2) NULL,
            backlogs INT NOT NULL DEFAULT 0,
            skills TEXT NULL,
            bio TEXT NULL,
            resume_path VARCHAR(255) NULL,
            resume_name VARCHAR(180) NULL,
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            CONSTRAINT fk_students_user
                FOREIGN KEY (user_id) REFERENCES users(user_id)
                ON DELETE CASCADE ON UPDATE CASCADE,
            CONSTRAINT chk_tenth_pct CHECK (tenth_pct IS NULL OR (tenth_pct >= 0 AND tenth_pct <= 100)),
            CONSTRAINT chk_twelfth_pct CHECK (twelfth_pct IS NULL OR (twelfth_pct >= 0 AND twelfth_pct <= 100)),
            CONSTRAINT chk_grad_pct CHECK (grad_pct IS NULL OR (grad_pct >= 0 AND grad_pct <= 100)),
            CONSTRAINT chk_mca_pct CHECK (mca_pct IS NULL OR (mca_pct >= 0 AND mca_pct <= 100)),
            CONSTRAINT chk_backlogs CHECK (backlogs >= 0),
            INDEX idx_students_dept_batch (department, batch_year),
            INDEX idx_students_mca_pct (mca_pct)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
        """,
        """
        CREATE TABLE IF NOT EXISTS companies (
            company_id INT AUTO_INCREMENT PRIMARY KEY,
            company_name VARCHAR(150) NOT NULL UNIQUE,
            industry VARCHAR(100) NOT NULL,
            website VARCHAR(200) NULL,
            location VARCHAR(120) NOT NULL,
            hr_name VARCHAR(120) NULL,
            hr_email VARCHAR(150) NULL,
            hr_phone VARCHAR(20) NULL,
            description TEXT NULL,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            INDEX idx_companies_industry (industry)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
        """,
        """
        CREATE TABLE IF NOT EXISTS placement_drives (
            drive_id INT AUTO_INCREMENT PRIMARY KEY,
            company_id INT NOT NULL,
            job_role VARCHAR(150) NOT NULL,
            job_type ENUM('Full-Time', 'Internship', 'Internship + PPO') NOT NULL DEFAULT 'Full-Time',
            location VARCHAR(120) NOT NULL,
            salary_package DECIMAL(6, 2) NOT NULL COMMENT 'Annual package in LPA',
            min_tenth_pct DECIMAL(5, 2) NOT NULL DEFAULT 60.00,
            min_twelfth_pct DECIMAL(5, 2) NOT NULL DEFAULT 60.00,
            min_grad_pct DECIMAL(5, 2) NOT NULL DEFAULT 60.00,
            min_mca_pct DECIMAL(5, 2) NOT NULL DEFAULT 60.00,
            max_backlogs INT NOT NULL DEFAULT 0,
            required_skills VARCHAR(300) NULL,
            job_description TEXT NULL,
            deadline DATE NOT NULL,
            drive_date DATE NULL,
            status ENUM('Active', 'Upcoming', 'Closed') NOT NULL DEFAULT 'Active',
            created_by INT NULL,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            CONSTRAINT fk_drives_company
                FOREIGN KEY (company_id) REFERENCES companies(company_id)
                ON DELETE CASCADE ON UPDATE CASCADE,
            CONSTRAINT fk_drives_creator
                FOREIGN KEY (created_by) REFERENCES users(user_id)
                ON DELETE SET NULL ON UPDATE CASCADE,
            INDEX idx_drives_status_deadline (status, deadline),
            INDEX idx_drives_company (company_id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
        """,
        """
        CREATE TABLE IF NOT EXISTS applications (
            application_id INT AUTO_INCREMENT PRIMARY KEY,
            student_id INT NOT NULL,
            drive_id INT NOT NULL,
            status ENUM('Pending', 'Shortlisted', 'Selected', 'Rejected') NOT NULL DEFAULT 'Pending',
            remarks VARCHAR(300) NULL,
            applied_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            UNIQUE KEY uq_student_drive (student_id, drive_id),
            CONSTRAINT fk_applications_student
                FOREIGN KEY (student_id) REFERENCES students(student_id)
                ON DELETE CASCADE ON UPDATE CASCADE,
            CONSTRAINT fk_applications_drive
                FOREIGN KEY (drive_id) REFERENCES placement_drives(drive_id)
                ON DELETE CASCADE ON UPDATE CASCADE,
            INDEX idx_applications_status (status),
            INDEX idx_applications_drive (drive_id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
        """,
        """
        CREATE TABLE IF NOT EXISTS application_status_history (
            history_id INT AUTO_INCREMENT PRIMARY KEY,
            application_id INT NOT NULL,
            old_status ENUM('Pending', 'Shortlisted', 'Selected', 'Rejected') NULL,
            new_status ENUM('Pending', 'Shortlisted', 'Selected', 'Rejected') NOT NULL,
            remarks VARCHAR(300) NULL,
            changed_by INT NULL,
            changed_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CONSTRAINT fk_history_application
                FOREIGN KEY (application_id) REFERENCES applications(application_id)
                ON DELETE CASCADE ON UPDATE CASCADE,
            CONSTRAINT fk_history_user
                FOREIGN KEY (changed_by) REFERENCES users(user_id)
                ON DELETE SET NULL ON UPDATE CASCADE,
            INDEX idx_history_application (application_id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
        """,
        """
        CREATE TABLE IF NOT EXISTS announcements (
            announcement_id INT AUTO_INCREMENT PRIMARY KEY,
            title VARCHAR(180) NOT NULL,
            message TEXT NOT NULL,
            category ENUM('General', 'Drive Update', 'Deadline', 'Result', 'Event') NOT NULL DEFAULT 'General',
            is_pinned TINYINT(1) NOT NULL DEFAULT 0,
            created_by INT NULL,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            CONSTRAINT fk_announcements_creator
                FOREIGN KEY (created_by) REFERENCES users(user_id)
                ON DELETE SET NULL ON UPDATE CASCADE,
            INDEX idx_announcements_pinned_created (is_pinned, created_at)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
        """,
    ]


def _seed_sample_data(cursor) -> None:
    """Populate realistic sample records if tables are currently empty (idempotent)."""
    # 1. Default Admin account
    cursor.execute("SELECT user_id FROM users WHERE email = %s", ("admin@campusconnect.edu",))
    admin_row = cursor.fetchone()
    if admin_row:
        admin_id = admin_row["user_id"]
    else:
        cursor.execute(
            """
            INSERT INTO users (full_name, email, password_hash, role)
            VALUES (%s, %s, %s, 'admin')
            """,
            (
                "Dr. Meera Nair (Placement Officer)",
                "admin@campusconnect.edu",
                _hash_password_for_seed("Admin@123"),
            ),
        )
        admin_id = cursor.lastrowid

    # 2. Sample Students (only seed if no student users exist yet)
    cursor.execute("SELECT COUNT(*) AS cnt FROM students")
    student_ids: list[int] = []
    if cursor.fetchone()["cnt"] == 0:
        sample_students = [
            {
                "full_name": "Aarav Sharma",
                "email": "aarav.sharma@student.edu",
                "roll_no": "MCA2026001",
                "mobile": "9876543210",
                "dob": "2002-04-14",
                "gender": "Male",
                "address": "14 MG Road, Bengaluru, Karnataka",
                "department": "MCA",
                "batch_year": 2026,
                "tenth_pct": 89.4,
                "twelfth_pct": 86.2,
                "grad_pct": 81.5,
                "mca_pct": 84.5,
                "backlogs": 0,
                "skills": "Python, SQL, Django, React, Git, REST APIs",
                "bio": "Aspiring full-stack software engineer focused on scalable Python backends and modern web apps.",
            },
            {
                "full_name": "Priya Patel",
                "email": "priya.patel@student.edu",
                "roll_no": "MCA2026002",
                "mobile": "9823456789",
                "dob": "2002-09-22",
                "gender": "Female",
                "address": "88 Satellite Road, Ahmedabad, Gujarat",
                "department": "MCA",
                "batch_year": 2026,
                "tenth_pct": 92.0,
                "twelfth_pct": 90.5,
                "grad_pct": 86.8,
                "mca_pct": 88.2,
                "backlogs": 0,
                "skills": "Python, Machine Learning, Pandas, SQL, Power BI, TensorFlow",
                "bio": "Data science enthusiast with project experience in predictive analytics and NLP.",
            },
            {
                "full_name": "Rohan Verma",
                "email": "rohan.verma@student.edu",
                "roll_no": "MCA2026003",
                "mobile": "9811223344",
                "dob": "2001-12-03",
                "gender": "Male",
                "address": "22 Civil Lines, Pune, Maharashtra",
                "department": "MCA",
                "batch_year": 2026,
                "tenth_pct": 78.6,
                "twelfth_pct": 75.0,
                "grad_pct": 73.4,
                "mca_pct": 76.0,
                "backlogs": 0,
                "skills": "Java, Spring Boot, MySQL, Docker, HTML/CSS, JavaScript",
                "bio": "Backend Java developer interested in enterprise cloud systems and microservices.",
            },
            {
                "full_name": "Ananya Iyer",
                "email": "ananya.iyer@student.edu",
                "roll_no": "MCA2026004",
                "mobile": "9845098765",
                "dob": "2002-06-18",
                "gender": "Female",
                "address": "5 Adyar Main Road, Chennai, Tamil Nadu",
                "department": "MCA",
                "batch_year": 2026,
                "tenth_pct": 82.0,
                "twelfth_pct": 74.5,
                "grad_pct": 68.2,
                "mca_pct": 69.5,
                "backlogs": 1,
                "skills": "HTML, CSS, JavaScript, Bootstrap, UI/UX, Python",
                "bio": "Creative frontend learner passionate about responsive UI design and accessibility.",
            },
        ]
        demo_pw_hash = _hash_password_for_seed("Student@123")
        for s in sample_students:
            cursor.execute(
                """
                INSERT INTO users (full_name, email, password_hash, role)
                VALUES (%s, %s, %s, 'student')
                """,
                (s["full_name"], s["email"], demo_pw_hash),
            )
            uid = cursor.lastrowid
            cursor.execute(
                """
                INSERT INTO students (
                    user_id, roll_no, full_name, email, mobile, dob, gender, address,
                    department, batch_year, tenth_pct, twelfth_pct, grad_pct, mca_pct,
                    backlogs, skills, bio
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    uid, s["roll_no"], s["full_name"], s["email"], s["mobile"],
                    s["dob"], s["gender"], s["address"], s["department"],
                    s["batch_year"], s["tenth_pct"], s["twelfth_pct"],
                    s["grad_pct"], s["mca_pct"], s["backlogs"], s["skills"], s["bio"],
                ),
            )
            student_ids.append(cursor.lastrowid)
    else:
        cursor.execute("SELECT student_id FROM students ORDER BY student_id LIMIT 4")
        student_ids = [r["student_id"] for r in cursor.fetchall()]

    # 3. Sample Companies
    cursor.execute("SELECT COUNT(*) AS cnt FROM companies")
    company_map: dict[str, int] = {}
    if cursor.fetchone()["cnt"] == 0:
        sample_companies = [
            (
                "TCS Digital",
                "IT Services & Consulting",
                "https://www.tcs.com",
                "Bengaluru / Mumbai / Hyderabad",
                "Rajesh Kulkarni",
                "campus@tcs.com",
                "9800011122",
                "Global IT services, digital transformation, and enterprise consulting leader recruiting MCA graduates for software and cloud engineering roles.",
            ),
            (
                "Infosys",
                "IT Services & Software",
                "https://www.infosys.com",
                "Bengaluru / Mysuru / Pune",
                "Kavita Menon",
                "talent.acquisition@infosys.com",
                "9800022233",
                "Next-generation digital services and consulting firm offering strong training programs and career tracks in cloud, AI, and full-stack engineering.",
            ),
            (
                "Deloitte USI",
                "Consulting & Analytics",
                "https://www2.deloitte.com",
                "Hyderabad / Gurugram / Bengaluru",
                "Siddharth Rao",
                "university.hiring@deloitte.com",
                "9800033344",
                "Leading professional services network hiring technology analysts and cloud consultants across analytics, ERP, and cybersecurity teams.",
            ),
            (
                "Accenture",
                "Technology & Consulting",
                "https://www.accenture.com",
                "Pune / Chennai / Noida",
                "Neha Kapoor",
                "careers.india@accenture.com",
                "9800044455",
                "Global technology consulting company partnering with enterprises on cloud, AI, and application engineering initiatives.",
            ),
            (
                "Wipro",
                "IT Services & Engineering",
                "https://www.wipro.com",
                "Bengaluru / Kochi / Kolkata",
                "Arjun Deshmukh",
                "campus.connect@wipro.com",
                "9800055566",
                "Global information technology, consulting, and business process services company building modern digital solutions.",
            ),
            (
                "Cognizant",
                "Digital & IT Services",
                "https://www.cognizant.com",
                "Chennai / Coimbatore / Hyderabad",
                "Divya Krishnan",
                "genc.hiring@cognizant.com",
                "9800066677",
                "Digital engineering powerhouse offering GenC Next and Programmer Analyst roles for postgraduate computer science talent.",
            ),
        ]
        for comp in sample_companies:
            cursor.execute(
                """
                INSERT INTO companies (
                    company_name, industry, website, location,
                    hr_name, hr_email, hr_phone, description
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                comp,
            )
            company_map[comp[0]] = cursor.lastrowid
    else:
        cursor.execute("SELECT company_id, company_name FROM companies")
        for r in cursor.fetchall():
            company_map[r["company_name"]] = r["company_id"]

    # 4. Sample Placement Drives
    cursor.execute("SELECT COUNT(*) AS cnt FROM placement_drives")
    drive_ids: list[int] = []
    if cursor.fetchone()["cnt"] == 0 and company_map:
        today = date.today()
        sample_drives = [
            (
                company_map.get("TCS Digital"),
                "Digital Software Engineer",
                "Full-Time",
                "Bengaluru / Hyderabad",
                7.50, 70.0, 70.0, 70.0, 72.0, 0,
                "Python, Java, SQL, Data Structures, Cloud Basics",
                "Design, build, and maintain enterprise web applications and APIs for global banking and retail clients.",
                today + timedelta(days=20),
                today + timedelta(days=28),
                "Active",
                admin_id,
            ),
            (
                company_map.get("Deloitte USI"),
                "Technology Analyst – Cloud & Data",
                "Full-Time",
                "Hyderabad / Bengaluru",
                9.20, 75.0, 75.0, 70.0, 75.0, 0,
                "Python, SQL, Power BI, Cloud, Analytics",
                "Work with cross-functional consulting teams to architect analytics pipelines, dashboards, and cloud-native applications.",
                today + timedelta(days=15),
                today + timedelta(days=24),
                "Active",
                admin_id,
            ),
            (
                company_map.get("Infosys"),
                "Specialist Programmer",
                "Full-Time",
                "Bengaluru / Mysuru",
                9.50, 65.0, 65.0, 65.0, 70.0, 0,
                "Java, Python, Spring Boot, React, Algorithms",
                "Join the elite engineering cohort building high-throughput platforms, AI assistants, and distributed microservices.",
                today + timedelta(days=25),
                today + timedelta(days=34),
                "Active",
                admin_id,
            ),
            (
                company_map.get("Accenture"),
                "Associate Software Engineer",
                "Full-Time",
                "Pune / Chennai / Noida",
                5.80, 60.0, 60.0, 60.0, 60.0, 1,
                "Java, Python, SQL, HTML/CSS, JavaScript",
                "Collaborate with delivery teams to develop, test, and deploy modern enterprise web solutions.",
                today + timedelta(days=18),
                today + timedelta(days=26),
                "Active",
                admin_id,
            ),
            (
                company_map.get("Wipro"),
                "Project Engineer – Turbo",
                "Internship + PPO",
                "Bengaluru / Kochi",
                6.50, 60.0, 60.0, 60.0, 65.0, 0,
                "Python, Java, Docker, Linux, SQL",
                "6-month paid engineering internship leading to a full-time Project Engineer offer based on performance.",
                today + timedelta(days=35),
                today + timedelta(days=45),
                "Upcoming",
                admin_id,
            ),
            (
                company_map.get("Cognizant"),
                "GenC Next Developer",
                "Full-Time",
                "Chennai / Hyderabad",
                6.75, 60.0, 60.0, 60.0, 65.0, 0,
                "Java, SQL, REST APIs, React, Git",
                "Full-stack engineering role focusing on cloud migration, REST APIs, and responsive frontend experiences.",
                today + timedelta(days=12),
                today + timedelta(days=19),
                "Active",
                admin_id,
            ),
            (
                company_map.get("Infosys"),
                "Systems Engineer (Early Drive)",
                "Full-Time",
                "Mysuru / Pune",
                4.50, 60.0, 60.0, 60.0, 60.0, 0,
                "C, Java, Python, DBMS",
                "Concluded campus early-bird hiring drive for MCA batch 2026.",
                today - timedelta(days=10),
                today - timedelta(days=5),
                "Closed",
                admin_id,
            ),
        ]
        for drv in sample_drives:
            if drv[0] is not None:
                cursor.execute(
                    """
                    INSERT INTO placement_drives (
                        company_id, job_role, job_type, location, salary_package,
                        min_tenth_pct, min_twelfth_pct, min_grad_pct, min_mca_pct,
                        max_backlogs, required_skills, job_description,
                        deadline, drive_date, status, created_by
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    drv,
                )
                drive_ids.append(cursor.lastrowid)
    else:
        cursor.execute("SELECT drive_id FROM placement_drives ORDER BY drive_id")
        drive_ids = [r["drive_id"] for r in cursor.fetchall()]

    # 5. Sample Applications & Status History
    cursor.execute("SELECT COUNT(*) AS cnt FROM applications")
    if cursor.fetchone()["cnt"] == 0 and len(student_ids) >= 4 and len(drive_ids) >= 7:
        sample_apps = [
            # (student_idx, drive_idx, final_status, remarks)
            (0, 0, "Selected", "Strong DSA and backend system design round performance."),
            (0, 1, "Shortlisted", "Cleared online aptitude & coding test. Technical interview scheduled."),
            (0, 5, "Pending", "Application submitted and awaiting HR screening."),
            (1, 1, "Selected", "Impressed panel with ML capstone project and SQL optimization."),
            (1, 2, "Shortlisted", "Shortlisted for final technical discussion."),
            (1, 6, "Selected", "Offer extended during early placement drive."),
            (2, 3, "Shortlisted", "Qualified technical assessment; HR round next week."),
            (2, 0, "Rejected", "Could not clear the advanced algorithms coding round."),
            (2, 5, "Pending", "Resume under review by Cognizant talent team."),
            (3, 3, "Pending", "Application received. Screening in progress."),
        ]
        for s_idx, d_idx, status, remarks in sample_apps:
            sid = student_ids[s_idx]
            did = drive_ids[d_idx]
            cursor.execute(
                """
                INSERT INTO applications (student_id, drive_id, status, remarks)
                VALUES (%s, %s, %s, %s)
                """,
                (sid, did, status, remarks),
            )
            app_id = cursor.lastrowid
            # Audit trail entry for submission
            cursor.execute(
                """
                INSERT INTO application_status_history (application_id, old_status, new_status, remarks, changed_by)
                VALUES (%s, NULL, 'Pending', 'Application submitted by student.', NULL)
                """,
                (app_id,),
            )
            if status in ("Shortlisted", "Selected", "Rejected"):
                cursor.execute(
                    """
                    INSERT INTO application_status_history (application_id, old_status, new_status, remarks, changed_by)
                    VALUES (%s, 'Pending', 'Shortlisted', 'Cleared initial screening round.', %s)
                    """,
                    (app_id, admin_id),
                )
            if status in ("Selected", "Rejected"):
                cursor.execute(
                    """
                    INSERT INTO application_status_history (application_id, old_status, new_status, remarks, changed_by)
                    VALUES (%s, 'Shortlisted', %s, %s, %s)
                    """,
                    (app_id, status, remarks, admin_id),
                )

    # 6. Sample Announcements
    cursor.execute("SELECT COUNT(*) AS cnt FROM announcements")
    if cursor.fetchone()["cnt"] == 0:
        sample_announcements = [
            (
                "Deloitte USI & TCS Digital Drives Now Open!",
                "Applications are officially open for MCA 2026 batch students. Please ensure your academic percentages and latest PDF resume are updated before applying. Pre-placement talks will be conducted in Auditorium A.",
                "Drive Update",
                1,
                admin_id,
            ),
            (
                "Mandatory Resume Format & Profile Verification",
                "All registered students must upload a single-page PDF resume (max 5 MB) and complete 100% of their academic profile details to avoid disqualification during automated recruiter shortlisting.",
                "Deadline",
                1,
                admin_id,
            ),
            (
                "Congratulations to Early Drive Selected Students!",
                "Heartiest congratulations to Aarav Sharma (TCS Digital) and Priya Patel (Deloitte USI) on securing placement offers. Let us keep the momentum going for the upcoming drives!",
                "Result",
                0,
                admin_id,
            ),
            (
                "Mock Interview & Resume Review Workshop",
                "The Training & Placement Cell is hosting a hands-on technical mock interview and DSA clinic this Saturday from 10:00 AM to 1:00 PM in Lab 3. Bring a printed copy of your resume.",
                "Event",
                0,
                admin_id,
            ),
        ]
        for ann in sample_announcements:
            cursor.execute(
                """
                INSERT INTO announcements (title, message, category, is_pinned, created_by)
                VALUES (%s, %s, %s, %s, %s)
                """,
                ann,
            )


def initialize_database(seed_sample_data: bool = True) -> Tuple[bool, str]:
    """
    Create the `campusconnect_db` database, create all tables, and optionally seed sample data.
    Returns (success, message).
    """
    db_name = get_db_name()
    if not _IDENTIFIER_RE.match(db_name):
        return False, f"Invalid database name '{db_name}'. Use letters, numbers, and underscores only."

    conn = None
    try:
        # Step 1: Connect without selecting a database and create campusconnect_db if needed.
        conn = get_connection(include_db=False)
        with conn.cursor() as cursor:
            cursor.execute(
                f"CREATE DATABASE IF NOT EXISTS `{db_name}` "
                "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
            )
        conn.commit()
        conn.close()
        conn = None

        # Step 2: Reconnect targeting campusconnect_db and create all tables.
        conn = get_connection(include_db=True)
        with conn.cursor() as cursor:
            for ddl in _table_statements():
                cursor.execute(ddl)
            if seed_sample_data:
                _seed_sample_data(cursor)
        conn.commit()
        return True, f"Database '{db_name}' and all tables are ready."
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


if __name__ == "__main__":
    print("Initializing CampusConnect MySQL database...")
    ok, msg = initialize_database(seed_sample_data=True)
    status = "SUCCESS" if ok else "FAILED"
    print(f"[{status}] {msg}")
    sys.exit(0 if ok else 1)
