import os
import time
from collections import Counter

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'core.settings')
import django
django.setup()

from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.db import connection
from django.contrib.auth import get_user_model

User = get_user_model()


def measure(label, route_name, user_name=None):
    client = Client(HTTP_HOST='localhost')
    if user_name:
        client.force_login(User.objects.get(username=user_name))
    path = reverse(route_name)
    connection.close()
    start = time.perf_counter()
    with CaptureQueriesContext(connection) as ctx:
        resp = client.get(path, HTTP_HOST='localhost')
    elapsed = time.perf_counter() - start
    qs = ctx.captured_queries
    duplicate_count = sum(v - 1 for v in Counter(q['sql'] for q in qs).values() if v > 1)
    slowest = sorted(qs, key=lambda q: q['time'], reverse=True)[:5]
    print(f'PAGE={label} PATH={path} STATUS={resp.status_code} RESPONSE={elapsed:.4f}s QUERIES={len(qs)} DUPLICATES={duplicate_count}')
    for q in slowest:
        sql = str(q['sql']).replace(chr(10), ' ')[:220]
        print(f"  {float(q['time']):.4f}s :: {sql}")
    print('---')

measure('simple_page', 'login')
measure('student_dashboard', 'student_home', 'student')
measure('teacher_dashboard', 'teacher_dashboard', 'teacher')
measure('student_report', 'student_dashboard', 'student')
measure('reports_dashboard', 'admin_reports_dashboard', 'admin')
measure('admin_management', 'admin_control_center', 'admin')

connection.close()
start = time.perf_counter()
cur = connection.cursor()
cur.execute('SELECT 1')
print('SELECT1_RESULT', cur.fetchone())
elapsed = time.perf_counter() - start
print(f'SELECT1_LATENCY={elapsed:.6f}s')
