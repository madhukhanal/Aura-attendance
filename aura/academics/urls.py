from django.urls import path

from . import views
from . import views_attendance
from . import views_import
from . import views_reports
from . import views_users

urlpatterns = [
    # Existing Routes
    path("professor/", views.professor_overview, name="professor_overview"),
    path("aluno/", views.aluno_overview, name="aluno_overview"),
    path("subjects/new/", views.subject_create, name="subject_create"),
    path("classes/new/", views.classgroup_create, name="classgroup_create"),
    path("schedules/new/", views.schedule_create, name="schedule_create"),
    path("enrollments/new/", views.enrollment_create, name="enrollment_create"),
    
    # Phase 4 Attendance Routes
    path("attendance/dashboard/", views_attendance.teacher_dashboard, name="teacher_dashboard"),
    path("attendance/start/", views_attendance.start_session, name="start_session"),
    path("attendance/session/<int:session_id>/", views_attendance.active_session, name="active_session"),
    path("attendance/session/<int:session_id>/end/", views_attendance.end_session, name="end_session"),
    path("attendance/scanner/", views_attendance.student_scanner, name="student_scanner"),
    
    # APIs
    path("api/session/<int:session_id>/qr/", views_attendance.api_session_qr, name="api_session_qr"),
    path("api/session/<int:session_id>/status/", views_attendance.api_session_status, name="api_session_status"),
    path("api/checkin/", views_attendance.api_student_checkin, name="api_student_checkin"),

    # Phase 5 Import & Report Routes
    path('imports/', views_import.upload_import, name='upload_import'),
    path('imports/<int:job_id>/map/', views_import.map_import, name='map_import'),
    path('imports/<int:job_id>/preview/', views_import.preview_import, name='preview_import'),
    path('imports/<int:job_id>/results/', views_import.import_results, name='import_results'),
    
    # User Management
    path('users/', views_users.manage_users_list, name='manage_users_list'),
    path('users/student/new/', views_users.add_student, name='add_student'),
    path('users/student/<int:user_id>/edit/', views_users.edit_student, name='edit_student'),
    path('users/teacher/new/', views_users.add_teacher, name='add_teacher'),
    path('users/teacher/<int:user_id>/edit/', views_users.edit_teacher, name='edit_teacher'),
    
    # Reports
    path('reports/dashboard/', views_reports.admin_dashboard, name='admin_reports_dashboard'),
    path('reports/student/', views_reports.student_dashboard, name='student_dashboard'),
    path('reports/teacher/', views_reports.teacher_dashboard, name='teacher_report_dashboard'),
    path('reports/export/', views_reports.export_risk_report, name='export_risk_report'),
]
