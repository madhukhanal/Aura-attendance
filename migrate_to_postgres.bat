@echo off
setlocal enabledelayedexpansion
REM ============================================================================
REM  AURA / Techspire College
REM  SQLite  ->  PostgreSQL   data-preserving migration
REM
REM  HOW TO RUN (from a shell with your virtualenv ACTIVATED):
REM      cd /d D:\aura-attendance\aura
REM      ..\migrate_to_postgres.bat
REM
REM  DO THESE FIRST:
REM    1) Install + start PostgreSQL on localhost:5433
REM    2) psql -U postgres -f ..\setup_postgres.sql     (creates db + user)
REM    3) pip install -r requirements.txt               (installs psycopg)
REM
REM  SAFETY: this script only READS db.sqlite3 (via dumpdata) and never deletes
REM  or edits it. It writes ..\.env ONLY after loaddata succeeds, so if anything
REM  fails you are left exactly as you are now, on SQLite.
REM ============================================================================

cd /d D:\aura-attendance\aura

echo.
echo === Preflight: is the PostgreSQL driver installed in this venv? ===
python -c "import psycopg" 2>NUL
if errorlevel 1 (
  echo [FAIL] psycopg not found. Activate your venv, then: pip install -r requirements.txt
  goto :error
)
echo   psycopg OK

echo.
set /p DB_PASSWORD="Enter the aura_user password from setup_postgres.sql: "
if "!DB_PASSWORD!"=="" (
  echo [FAIL] No password entered. Aborting - nothing changed.
  goto :error
)

echo.
echo === Step 1/5: Back up db.sqlite3 -^> db.sqlite3.bak ===
copy /Y db.sqlite3 db.sqlite3.bak
if errorlevel 1 goto :error

echo.
echo === Step 2/5: Dump data FROM SQLite (read-only) -^> aura_data.json ===
REM  DB_NAME is NOT set yet, so Django reads SQLite for this step.
python manage.py dumpdata --natural-foreign --natural-primary -e contenttypes -e auth.permission -e admin.logentry -e sessions.session --indent 2 -o aura_data.json
if errorlevel 1 goto :error

echo.
echo --- SQLite baseline row counts (write these down) ---
python manage.py shell -c "from django.contrib.auth import get_user_model as g; from academics.models import AttendanceRecord, AttendanceSession, Routine, Subject; print('  users   ', g().objects.count()); print('  records ', AttendanceRecord.objects.count()); print('  sessions', AttendanceSession.objects.count()); print('  routines', Routine.objects.count()); print('  subjects', Subject.objects.count())"

echo.
echo === Step 3/5: Point THIS shell at PostgreSQL ===
set DB_ENGINE=django.db.backends.postgresql
set DB_NAME=aura
set DB_USER=aura_user
set DB_HOST=localhost
set DB_PORT=5433
set DB_CONN_MAX_AGE=600
echo   Verifying the connection to PostgreSQL...
python manage.py shell -c "from django.db import connection; connection.ensure_connection(); print('  connected to:', connection.vendor)"
if errorlevel 1 (
  echo [FAIL] Could not connect to PostgreSQL. Check that the server is running,
  echo        that setup_postgres.sql was run, and that the password is correct.
  goto :error
)

echo.
echo === Step 4/5: Build the schema on PostgreSQL (migrate) ===
python manage.py migrate
if errorlevel 1 goto :error

echo.
echo === Step 5/5: Load your data into PostgreSQL (loaddata) ===
python manage.py loaddata aura_data.json
if errorlevel 1 goto :error

echo.
echo --- PostgreSQL row counts (must match the SQLite baseline above) ---
python manage.py shell -c "from django.contrib.auth import get_user_model as g; from academics.models import AttendanceRecord, AttendanceSession, Routine, Subject; print('  users   ', g().objects.count()); print('  records ', AttendanceRecord.objects.count()); print('  sessions', AttendanceSession.objects.count()); print('  routines', Routine.objects.count()); print('  subjects', Subject.objects.count())"

echo.
echo === Writing D:\aura-attendance\.env so every future run uses PostgreSQL ===
> ..\.env echo # AURA - PostgreSQL connection (written by migrate_to_postgres.bat)
>> ..\.env echo DB_ENGINE=django.db.backends.postgresql
>> ..\.env echo DB_NAME=aura
>> ..\.env echo DB_USER=aura_user
>> ..\.env echo DB_PASSWORD=!DB_PASSWORD!
>> ..\.env echo DB_HOST=localhost
>> ..\.env echo DB_PORT=5433
>> ..\.env echo DB_CONN_MAX_AGE=600

echo.
echo ============================================================================
echo  SUCCESS.
echo   - Compare the two count blocks above; they MUST match.
echo   - Your app now uses PostgreSQL (via the new ..\.env).
echo   - db.sqlite3 is UNCHANGED. Backup saved as db.sqlite3.bak.
echo   - To roll back: delete ..\.env (app falls back to SQLite).
echo.
echo  Next, verify:  python manage.py check
echo                 python manage.py runserver   (log in, take attendance)
echo ============================================================================
goto :done

:error
echo.
echo ############################################################################
echo  MIGRATION STOPPED - see the error just above.
echo  No .env was written, so your app is STILL on SQLite and db.sqlite3 is
echo  untouched. Fix the reported problem and simply re-run this script.
echo ############################################################################

:done
endlocal
echo.
pause
