# AURA — Phase 9 Verification & Acceptance Checklist

**Techspire College · AURA Attendance**
Run these steps locally to confirm Phase 9 (Final Application UI & Full Integration) works end-to-end. The isolated build sandbox was unavailable, so nothing below has been executed for you — this is the acceptance pass to run on your machine.

All commands are run from the `aura/` directory (the one that contains `manage.py`).

---

## 0. One-time setup

```bash
cd aura

# (recommended) activate your virtualenv first
pip install -r requirements.txt

# opencv is only needed for the QR-image decode test; installing it means that
# test actually runs instead of being skipped.
pip install opencv-python-headless
```

---

## 1. Database safety — migrations are clean

The Phase 9 work changed only **labels/help_text** (Portuguese → English), never columns or data. Two metadata-only migrations record that drift. The later **Final Academic Structure** work added one more migration — `academics/0008_subject_professors.py` — which is **purely additive**: it creates the join table for the new optional `Subject.professors` many-to-many and **touches no existing column or row** (a plain M2M lives in its own table; the `Subject` table itself is not rewritten). Confirm nothing else is pending:

```bash
python manage.py makemigrations --check --dry-run
```

- [ ] Prints **"No changes detected"** and exits 0.
      *(0008 was hand-written while the build sandbox was down. If this instead wants to create a migration, stop and tell me — send the diff; don't apply it blindly.)*

Apply migrations against your existing database (this is safe — no destructive operations):

```bash
python manage.py migrate
```

- [ ] Applies `academics.0007_alter_classgroup_name`, `users.0004_alter_user_role`, and `academics.0008_subject_professors` (or reports them already applied).
- [ ] `db.sqlite3` is untouched otherwise — existing users, sections, routines and attendance records are all still present.

> The two label migrations are `AlterField` operations that only update choice labels and `help_text` in Django's migration state. `0008` is a single `AddField` for a many-to-many, which creates a new join table and leaves every existing table and row intact. SQLite's `subject` table is **not** rewritten and **no rows are modified**.

---

## 2. Automated tests

Run the whole suite:

```bash
python manage.py test
```

- [ ] All tests pass (0 failures, 0 errors). Skips are OK — the QR-decode test skips if `opencv` isn't installed.

Or run the suites individually if you want to see them grouped:

```bash
python manage.py test academics.tests_phase9      # app-level integration (routing, authz, CRUD)
python manage.py test academics.tests_commands     # create_test_users + seed_test_data
python manage.py test academics.tests_final_integration  # NEW — login-without-Google, Subject.professors, today's-classes, eligibility E2E, CSV smart-merge
python manage.py test academics.tests_ui_qr        # dashboards render + QR image decodes
python manage.py test academics.tests_attendance   # check-in engine + security rules
python manage.py test academics.tests_reports      # report gating
python manage.py test academics.tests_imports      # (if present) importer
```

**What `tests_phase9.py` proves (the Phase 9 gaps):**

- [ ] `LoginPageTests` — `/login/` renders the branded page with a username/password form, a **"Continue with Google"** button, and a working **"Forgot password?"** link. *(brief item 2)*
- [ ] `RoleRoutingTests` — `/` sends an **anonymous** visitor straight to `/login/` (never a public marketing page and never an internal screen); an authenticated visitor is routed on to `/dashboard/`; **admin → Admin Control Center**, **professor → professor overview**, **student → student overview**; logout returns to `/login/`. *(brief items 1, 2 & 14)*
- [ ] `AuthorizationTests` — every admin console + report URL, **including the Admin Control Center**, returns **403** for a student and for a professor, and **302 → login** for anonymous users; an admin gets **200** on all of them. Server-side enforcement, not hidden buttons. *(brief items 14, 15 & 17)*
- [ ] `AdminCrudTests` — creating a Section through the console **persists the row** and **writes an AuditLog** entry; creating a **Subject with only a code + name persists it with NO professor**, and the create form offers **no professor field** at all. *(brief items 3, 6, 7 & 8)*
- [ ] `StructuredCheckinApiTests` — the scan endpoint returns a **structured** result (subject, subject code, group, teacher, date, time, status, status label), **never echoes the signed QR payload**, persists a PRESENT record, and refuses a non-student with 405. *(brief item 9)*

**What `tests_commands.py` proves (the local-testing enablers):**

- [ ] `CreateTestUsersCommandTests` — `create_test_users` provisions exactly the three role accounts (admin/professor/student) with **hashed** passwords (never plaintext), the correct roles/flags, activates the required email domains, and is **idempotent** (a second run creates no duplicates). *(brief item 5)*
- [ ] `SeedTestDataCommandTests` — `seed_test_data` builds the full **F251 / Professor Test / Student Test / Data Structures (CS201, no professor) / "Data Structures — F251" / today's all-day routine** dataset, is **idempotent**, and the routine is **live right now** (`get_active_routine` returns it and the student is eligible). The default run **does not weaken** any security setting; `--relax-security` flips only the same toggles an admin controls from Settings. *(brief items 7, 8, 13, 20 & 21)*

**What `tests_final_integration.py` proves (Final Academic Structure + integration hardening):**

- [ ] `LoginPageRendersWithoutGoogleTests` — `/login/` returns **200** and renders even with **no Google `SocialApp`** configured: the context flag `google_login_configured` is `False` and the page shows **"Google sign-in is not configured"** (no `provider_login_url` crash), while still offering the local username/password form. *(integration §1)*
- [ ] `SubjectProfessorsM2MTests` — a Subject is valid with **only code + name**; it can carry **many** professors; the field is **optional on edit**; and setting `Subject.professors` **does not change attendance eligibility** (eligibility stays driven by the routine's teaching group). *(academic-structure prompt)*
- [ ] `ClassStatusHelperTests` / `TodayClassesDashboardTests` — `_class_row` returns **upcoming / live / finished** correctly, and both dashboards expose a `today_classes` context: the professor sees today's live routine, the student sees it for their section, and a student **outside** the section sees nothing.
- [ ] `EligibilityScenarioTests` — the brief's exact E2E: CS101 **lecture** for F251+F252+F253 includes s251/s252/s253 and **excludes** s257; the CS101 **practical** for F251 only includes s251 and **excludes** s252/s253/s257. *(server-authoritative eligibility)*
- [ ] `RoutineImportSmartMergeTests` — three CSV rows differing **only by section** merge into **one** routine whose group spans all three sections; a genuine **double-booking** (same teacher/timeslot, different subject) is rejected with "already occupied"; and **distinct timeslots** (08:00 lecture vs 09:00 practical) stay as **two** routines. *(CSV smart-merge)*

**What the existing suites still guarantee (kept intact):**

- [ ] `tests_ui_qr.py` — the generated QR PNG **decodes** back to the expected signed payload, and every dashboard renders with no `NoReverseMatch`. *(brief item 19 — the "decode the real QR" test)*
- [ ] `tests_attendance.py` — device binding, GPS distance, network checks, signed-QR validation and expiry are all still enforced. *(the security core — unchanged)*

---

## 3. Manual click-through

First, provision local accounts and a ready-to-test dataset (both commands are idempotent and safe to re-run):

```bash
python manage.py create_dev_users     # spec'd local accounts on test.techspire.edu.np (activates that dev domain)
python manage.py seed_test_data
# add --relax-security to seed_test_data if you want to test the scan on a
# desktop without GPS/campus-network/device constraints (LOCAL DEV ONLY).
```

Dev credentials (local testing only — passwords are hashed, never stored in plaintext). You can sign in with **either the email or the username** (login accepts both), plus the password. `create_dev_users` provisions the accounts the integration brief specifies:

| Role      | Username  | Email                            | Password   |
|-----------|-----------|----------------------------------|------------|
| ADMIN     | `admin`   | `admin@test.techspire.edu.np`    | `12345678` |
| PROFESSOR | `teacher` | `teacher@test.techspire.edu.np`  | `12345678` |
| ALUNO     | `student` | `student@test.techspire.edu.np`  | `12345678` |

> The older `create_test_users` command is still available and provisions the same three roles on the production-style `techspire.edu.np` domain (`admin` / `professor` / `student`, password `12345678`); `seed_test_data` reuses those `professor` / `student` accounts. Use whichever you prefer.

Start the server:

```bash
python manage.py runserver
```

Open **http://127.0.0.1:8000/** — as an anonymous visitor you should be sent straight to the branded **AURA login page**, never the Django admin or a reporting screen.

### Landing & authentication *(brief items 2, 3, 4)*
- [ ] `/` while logged out **redirects to `/login/`** (302), showing the branded Techspire/AURA login (red `#E31E24` accent, not Bootstrap default blue) — the literal heading **"Sign in to AURA"**.
- [ ] `/login/` shows: email/username + password fields, a **Sign In** button, a **"Continue with Google"** button, and a **"Forgot password?"** link.
- [ ] Submitting a wrong password shows an inline error; the button shows a **loading state** while submitting.
- [ ] **"Forgot password?"** opens allauth's password-reset flow.
- [ ] **"Continue with Google"** behaves correctly for your environment:
  - **No Google `SocialApp` configured** (default fresh install) → the button is shown **disabled** with the note **"Google sign-in is not configured for this environment."**, and `/login/` still renders fine (no `SocialApp.DoesNotExist` crash). This is the integration §1 fix.
  - **A Google `SocialApp` configured** (bound to Site `SITE_ID=1`) → the button is enabled and starts the Google OAuth flow. OAuth was not removed, and the `AllowedEmailDomain` restriction to Techspire still applies.

### Role-based routing *(brief items 2, 14)*
- [ ] Logged in as **admin** → `/` and `/dashboard/` send you to the **Admin Control Center** (the management hub) — **not** `/academics/reports/dashboard/`, which remains reachable *from* the console.
- [ ] Logged in as **professor** → sends you to the **professor overview**.
- [ ] Logged in as **student** → sends you to the **student overview**.
- [ ] The top nav shows only the links appropriate to your role.
- [ ] **Log out** returns you to `/login/`.

### Professor flow *(brief items 4, 6)*
- [ ] Professor overview lists the professor's classes/timetable.
- [ ] A **"Today's classes"** panel lists the professor's routines scheduled for today, each with a status pill (**Upcoming / Live / Finished**); the currently-live one shows a **[Start attendance]** action. *(This status is display-only — it never gates check-in.)*
- [ ] During a scheduled class, **"Start attendance"** requests GPS and opens a **live QR** session (button shows a spinner while locating).
- [ ] The QR on screen **auto-refreshes** on the interval from `SystemSetting.qr_expiry_seconds` (change it in the admin console and confirm the refresh cadence changes).
- [ ] Outside a scheduled class, the page explains no class is running rather than erroring.

### Student flow *(brief items 5, 7, 9, 10)*
- [ ] Student overview shows attendance summary + recent history.
- [ ] A **"Today's classes"** panel lists the classes scheduled today **for the student's section**, each with an **Upcoming / Live / Finished** pill; a live class shows a **[Scan QR]** action. A student not assigned to any section (or with no class today) sees a friendly empty state.
- [ ] **"Scan QR Code"** opens the camera scanner.
- [ ] A successful scan shows a **friendly, structured confirmation** — subject name, group, teacher, time, and a **Present** status pill — **not** raw JSON and **not** the signed token.
- [ ] A failed scan (expired QR / wrong device / too far away) shows a clear, human error message.
- [ ] Per-subject attendance history is viewable from the student's full report.

### Admin console (custom CRUD) *(brief items 3, 6, 8)*
- [ ] After logging in as admin you land on the **Admin Control Center** — a management hub with at-a-glance counts and cards linking to every admin area (distinct from the analytics **Reports** dashboard).
- [ ] `/academics/manage/…` shows the **custom AURA admin console** (branded), not Django's `/admin/`.
- [ ] You can **create / edit / delete**: Sections, Subjects, Teaching Groups, Routines, Allowed Networks, Allowed Domains.
- [ ] Creating a **Subject** requires only **Code + Name** — you are **never forced to pick a professor** (teacher assignment lives on the Routine). An **optional "Professors" multi-select** is offered for informational association only; leaving it empty is valid, and whatever you choose there **does not affect attendance eligibility**.
- [ ] Creating a **User** lets you set name, email, role **and a password** (with confirmation); the password is stored hashed.
- [ ] You can view Devices (and revoke one), the Audit log, and edit System Settings.
- [ ] Creating/editing a record writes an entry visible in the **Audit log**.

### QR attendance — real, signed, rotating *(brief items 10, 11, 21)*
- [ ] As **professor**, starting a session shows a **real, camera-scannable QR image** (not a fake/hardcoded graphic). It is generated server-side; the browser only ever receives the signed payload + PNG, never the signing secret.
- [ ] The QR **rotates** on the `SystemSetting.qr_expiry_seconds` cadence; the polling browser always shows a fresh, still-valid code.
- [ ] As **student**, scanning the **current** QR checks you in and creates an `AttendanceRecord`; scanning an **expired** or **tampered** QR is rejected with a clear English message ("QR code expired…", "Invalid QR Code.").

### Cross-role authorization spot-check *(brief item 17)*
While logged in as a **student**, paste an admin URL directly into the address bar, e.g.:

```
http://127.0.0.1:8000/academics/manage/
http://127.0.0.1:8000/academics/manage/sections/
http://127.0.0.1:8000/academics/reports/dashboard/
```

- [ ] All return **403 Forbidden** (server-side), even though the nav link was hidden.
- [ ] While logged out, the same URLs redirect to `/login/`.

### Branding *(brief items 11, 18)*
- [ ] Colors come from CSS variables in the central stylesheet (Techspire Red `#E31E24`, Dark Red `#B91C1C`, Black `#111111`, White `#FFFFFF`, Light Gray `#F5F5F5`).
- [ ] The UI is **English throughout** — no leftover Portuguese strings.
- [ ] The logo is a swappable placeholder (no invented final logo baked into markup).

---

## 4. If something fails

- **`makemigrations --check` wants a new migration** → a model field changed beyond the two recorded drifts. Send me the diff it prints; don't apply it blindly.
- **A test fails** → copy the failing test name + traceback here and I'll fix the code (not the test) unless the test itself is wrong.
- **Google button 404s / errors** → confirm a Google `SocialApp` exists in the DB and is bound to your Site (SITE_ID=1). The app doesn't ship credentials.
- **QR won't scan** → camera access requires `https://` or `localhost`; `127.0.0.1` counts as a secure origin, a LAN IP does not.

---

*Nothing in Phase 9 rewrote the signing/crypto, device binding, GPS/network verification, signed-QR validation, or the Section / TeachingGroup / Routine model logic. The signing secret stays server-side; the browser only ever receives the signed payload, never the secret.*
