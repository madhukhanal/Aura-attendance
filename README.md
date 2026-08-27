# AURA — Automated University Roll-call and Attendance

> A comprehensive web-based attendance management system built for educational institutions, utilizing Dynamic QR Codes, GPS geolocation, device binding, and stringent network controls. Developed with Django and Django REST Framework.

---

## Project Overview

AURA is an academic attendance system built to automate roll calls and prevent attendance fraud. It utilizes multiple layers of security to guarantee that only physically present students can register their attendance. 

**Security Layers:**
- **Dynamic QR Code** — Server-authoritative signed payloads that automatically expire.
- **GPS Geolocation** — Haversine distance calculation to ensure the student is within an allowed radius of the classroom.
- **Device Binding** — "One active device" policy per student, with robust device token hashing and admin-controlled reset procedures.
- **Network CIDR Validation** — Limits attendance registration to specific allowed IP subnets.

---

## Features (Role-Based Architecture)

### 1. Admin / Administrator
- Import/Export Workflows (CSV & Excel) for Students, Teachers, and Routines.
- Global Attendance and At-Risk Reporting Dashboard.
- User Management and Access Control.
- System Configurations: Allowed Email Domains, Authorized Networks (CIDRs), and GPS settings.
- Device Revocations and resets.
- Audit Logging to track all sensitive actions across the system.

### 2. Teacher / Professor
- Role-specific Dashboard to track daily schedules and routines.
- Start and end live Attendance Sessions.
- Project dynamic QR Codes for students to scan in real-time.
- View live attendance lists updating dynamically.
- Monitor student histories.

### 3. Student
- View their current academic standing and attendance percentage.
- Mobile-friendly, responsive QR Scanner.
- Real-time client-side checks for Camera and GPS permissions before validating with the server.

---

## Technology Stack

- **Language**: Python 3.14
- **Backend Framework**: Django 5.0+, Django REST Framework
- **Database**: SQLite (Development) / Ready for PostgreSQL (Production)
- **Frontend**: Django Templates, Bootstrap 5, Custom CSS Variables (Dark Theme)
- **Authentication**: `django-allauth` for Google OAuth and standard authentication.
- **Configuration**: `python-dotenv` for secure environment variable management.

---

## How to Run Locally

### Prerequisites
- Python 3.11+
- Git

### Installation

```bash
# Clone the repository
git clone https://github.com/PauloKT/aura.git
cd aura

# Create and activate a virtual environment
python -m venv venv

# Windows
venv\Scripts\activate
# Mac/Linux
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Apply database migrations
python manage.py migrate
```

### Environment Configuration (.env)
Create a `.env` file in the root directory (alongside `manage.py`) based on the `.env.example`:

```env
SECRET_KEY="your-very-secret-key"
DEBUG=True
ALLOWED_HOSTS="localhost,127.0.0.1"
SECURE_COOKIES=False
```

### Seeding Demo Data
To quickly test the platform without manually setting up the entire academic structure, you can generate fictional demonstration data:

```bash
python manage.py seed_demo_data
```
This command generates an Admin (`admin@example.edu`), Teacher (`teacher@example.edu`), and two Students (`student1@example.edu`, `student2@example.edu`) with pre-configured routines and sections. Password for all demo accounts: `demo123`.

### Start the Server
```bash
python manage.py runserver
```
Access the system at `http://127.0.0.1:8000`

---

## Production Deployment Notes

Before deploying AURA to a live environment, ensure the following steps are taken:
1. **Database Migration**: Swap the default `SQLite` database to a production-grade RDBMS like PostgreSQL by modifying the `DATABASES` dictionary in `settings.py` and updating `.env` credentials.
2. **Security**: Ensure `DEBUG=False` and `SECURE_COOKIES=True` in your `.env` file to activate HSTS, Secure Cookies, and CSRF protection.
3. **Web Server**: Serve static files using `WhiteNoise` or a dedicated web server like Nginx/Apache.
4. **HTTPS**: The system mandates HTTPS in production for Geolocation APIs and Secure Cookies to function.

---

## Known Limitations (V1)
- The application currently assumes that the teacher's device is physically present in the classroom to define the base GPS coordinates.
- Reporting exports currently only support standard `.csv` and `.xlsx` structural mappings.

---

## License

This project was originally developed for academic purposes.