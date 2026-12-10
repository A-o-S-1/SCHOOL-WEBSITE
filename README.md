# Mater Domini Schools Management System

A modern, cloud-based School Management System designed to simplify student administration, academic records, teacher management, subject allocation, online score entry, result verification and academic result publication.

**Designed and Developed by [YOUR STARTUP NAME]**

---

## Overview

The Mater Domini Schools Management System is a web-based educational administration platform developed to support the academic and administrative operations of Mater Domini Schools.

The platform digitises important school processes, reduces manual administrative work and provides a centralised environment for managing student information, academic sessions, class enrolments, teacher assignments and examination results.

Built with Django and PostgreSQL, the system provides role-based access and structured academic workflows, with a cloud-hosted deployment.

The project also serves as the foundation for a scalable School Management Software-as-a-Service (SaaS) product.

## Key Features

### 1. Student Registration and Management
- Individual student registration.
- Bulk student registration through Excel-compatible files.
- Student information management.
- Class and arm organisation.
- Student academic records.

### 2. Academic Session and Enrolment Management
- Academic session management.
- Term-based academic organisation.
- Student enrolment into classes.
- Student promotion between academic levels.
- Session-specific enrolment records.
- Historical academic record support.

### 3. Subject Management and Allocation
- Subject registration and management.
- Class-specific subject offerings.
- Teacher subject assignments.
- Class and arm-based allocation.
- Support for different academic sections.

### 4. Teacher Account Management
- Teacher account creation and management.
- Role-based access.
- Subject and class assignments.
- Teacher access to assigned academic responsibilities.

### 5. Online Score Entry
- Online continuous assessment (CA) entry.
- Examination score entry.
- Automatic score total calculation.
- Score validation.
- Maximum CA score of 30.
- Maximum examination score of 70.
- Maximum combined score of 100.
- Administrative score-entry permissions.

### 6. Result Verification and Approval
- Teacher verification of assigned subject scores.
- IT staff verification across subject records.
- Administrative result approval.
- Publication restrictions until all offered subjects have been verified.
- Verification and approval audit records.
- Protection against inappropriate modification of verified or published results.

### 7. Academic Result Management
- Term-based result records.
- Result publication workflow.
- Historical academic session support.
- Student academic performance records.
- Result printing and reporting.
- Promotion-related academic records.

---

## Technology Stack

| Component | Technology |
|---|---|
| Backend | Python / Django |
| Database | PostgreSQL |
| Production database hosting | Supabase |
| Application hosting | Render |
| Frontend | HTML, CSS, JavaScript |
| Database development/testing | SQLite |
| Version control | Git / GitHub |

## System Architecture

The application uses Django as its backend framework, PostgreSQL as its production relational database and a cloud-hosted deployment architecture.

**Application flow:**

1. Users access the platform through a web browser.
2. Django handles authentication, permissions, business logic and application requests.
3. PostgreSQL stores student, teacher, academic and result information.
4. The application processes academic workflows and returns the appropriate information to authorised users.

## User Roles and Access

The system supports role-based access for different school responsibilities.

- **Administrators:** Manage school records, academic sessions, subject assignments, score entry, result approval and publication.
- **Teachers:** Access assigned classes and subjects, enter scores and verify their subject results.
- **IT Staff:** Support academic data verification and system operations.
- **Students:** Student records and academic results are managed within the system; access to a dedicated student-facing portal depends on the deployed functionality.

Access to protected operations is controlled through authentication and permissions.

## Project Development Roadmap

The project was developed through seven structured implementation phases.

| Phase | Description |
|---|---|
| Phase 1 | Student registration foundation |
| Phase 2 | Bulk Excel student registration |
| Phase 3 | Student promotion and session enrolments |
| Phase 4 | Teacher accounts and subject assignments |
| Phase 5 | Online score entry |
| Phase 6 | Result verification and approval |
| Phase 7 | Final integration and testing |

## Deployment

The live application is hosted using:

- **Application hosting:** Render
- **Database hosting:** Supabase PostgreSQL

Production credentials and environment variables are managed outside the source code.

## Security and Data Integrity

The application incorporates several controls to support reliable academic data management:

- Role-based permissions.
- Protected administrative operations.
- Session-specific student enrolments.
- Score validation.
- Result verification requirements.
- Approval and publication controls.
- Database-level integrity safeguards.

Production credentials, API keys, database passwords and other sensitive configuration values must never be committed to the repository.

## Local Development

### Requirements

- Python 3
- Git
- Virtual environment support
- PostgreSQL for production-equivalent database testing

### Installation

Clone the repository:

```bash
git clone https://github.com/A-o-S-1/SCHOOL-WEBSITE.git
cd SCHOOL-WEBSITE
```

Create and activate a virtual environment:

```bash
python -m venv venv
```

Windows PowerShell:

```powershell
.\venv\Scripts\Activate.ps1
```

Install dependencies:

```bash
pip install -r requirements.txt
```

Configure the required environment variables using the project's settings and environment configuration.

Run migrations:

```bash
python manage.py migrate
```

Create an administrator account:

```bash
python manage.py createsuperuser
```

Start the development server:

```bash
python manage.py runserver
```

Open:

```text
http://127.0.0.1:8000/
```

### Running Tests

Run the complete Django test suite:

```bash
python manage.py test
```

Run the Phase 6 verification tests:

```bash
python manage.py test apps.results.test_phase6_verification
```

Production database-specific tests should also be validated against PostgreSQL.

---

## Future Product Direction

The system provides a foundation for a broader School Management SaaS platform.

Potential future commercial capabilities include:

- Multi-school account management.
- Isolated school data and tenant permissions.
- Subscription and billing management.
- School-specific branding.
- Automated notifications.
- Parent and student portals.
- Expanded analytics and reporting.
- Dedicated school onboarding workflows.

These capabilities are potential future extensions and should not be interpreted as currently implemented features.

## Live Application

**Mater Domini Schools:**  
https://mater-domini-school.onrender.com

## Developer

**Developed by:** [YOUR STARTUP NAME]  
**Website:** [YOUR STARTUP WEBSITE]  
**Email:** [YOUR BUSINESS EMAIL]

We develop digital solutions that help educational institutions streamline administration, improve academic record management and embrace technology-driven school operations.

---

## Copyright

© 2026 Mater Domini Schools. All rights reserved.

Software design and development by [YOUR STARTUP NAME].

The software and its underlying implementation remain subject to the applicable ownership, licensing and contractual arrangements between the developer and the school.
