from django.urls import path

from . import views
from . import views_admin
from . import views_attendance
from . import views_import
from . import views_reports
from . import views_student
from . import views_users

urlpatterns = [
    # Dashboard Root
    path("", views.academics_dashboard_redirect, name="academics_dashboard"),

    # ==========================================================
    # STUDENT PORTAL (brief §4–§9, §11) — student-only, request.user scoped
    # ==========================================================
    path("student/", views_student.student_home, name="student_home"),
    path("student/attendance/", views_student.student_attendance, name="student_attendance"),
    path("student/routine/", views_student.student_routine, name="student_routine"),
    path("student/subject/<int:subject_id>/", views_student.student_subject_detail, name="student_subject_detail"),
    path("student/leave/", views_student.student_leave, name="student_leave"),
    path("student/profile/", views_student.student_profile, name="student_profile"),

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
    path("attendance/session/<int:session_id>/report/", views_attendance.session_report, name="session_report"),
    path("attendance/session/<int:session_id>/status/set/", views_attendance.set_attendance_status, name="set_attendance_status"),
    path("attendance/scanner/", views_attendance.student_scanner, name="student_scanner"),
    path("attendance/scan/<str:token>/", views_attendance.attendance_scan, name="attendance_scan"),

    # §14 Manual attendance (admin/subadmin = any session/routine; teacher = own sessions only)
    path("attendance/manual/", views_attendance.manual_attendance_sessions, name="manual_attendance_sessions"),
    path("attendance/manual/start/", views_attendance.start_manual_session, name="start_manual_session"),
    path("attendance/manual/<int:session_id>/", views_attendance.manual_attendance, name="manual_attendance"),

    # APIs
    path("api/session/<int:session_id>/qr/", views_attendance.api_session_qr, name="api_session_qr"),
    path("api/session/<int:session_id>/status/", views_attendance.api_session_status, name="api_session_status"),
    path("api/checkin/", views_attendance.api_student_checkin, name="api_student_checkin"),
    path("api/device/register/", views_attendance.api_register_device, name="api_register_device"),

    # Phase 5 Import & Report Routes
    path('imports/', views_import.upload_import, name='upload_import'),
    path('imports/<int:job_id>/map/', views_import.map_import, name='map_import'),
    path('imports/<int:job_id>/preview/', views_import.preview_import, name='preview_import'),
    path('imports/<int:job_id>/results/', views_import.import_results, name='import_results'),
    
    # User Management
    path('users/', views_users.manage_users_list, name='manage_users_list'),
    path('users/add/', views_users.add_user, name='add_user'),
    path('users/<int:user_id>/edit/', views_users.edit_user, name='edit_user'),
    path('users/<int:user_id>/role/', views_users.change_role, name='change_role'),
    path('users/bulk-delete/', views_users.bulk_delete_users, name='bulk_delete_users'),
    path('users/teacher/<int:user_id>/remove-subject/<int:subject_id>/', views_users.remove_teacher_subject_permission, name='remove_teacher_subject_permission'),
    path('users/student/new/', views_users.add_student, name='add_student'),
    path('users/student/<int:user_id>/edit/', views_users.edit_student, name='edit_student'),
    path('users/teacher/new/', views_users.add_teacher, name='add_teacher'),
    path('users/teacher/<int:user_id>/edit/', views_users.edit_teacher, name='edit_teacher'),
    
    # Reports
    path('reports/dashboard/', views_reports.admin_dashboard, name='admin_reports_dashboard'),
    path('reports/sections/', views_reports.admin_section_report, name='admin_section_report'),
    path('reports/student/', views_reports.student_dashboard, name='student_dashboard'),
    path('reports/teacher/', views_reports.teacher_dashboard, name='teacher_report_dashboard'),
    path('reports/export/', views_reports.export_risk_report, name='export_risk_report'),

    # ==========================================================
    # Phase 9 — Custom Admin CRUD (management console)
    # ==========================================================
    path('manage/', views_admin.admin_control_center, name='admin_control_center'),
    path('manage/bulk-delete/<str:model_name>/', views_admin.bulk_delete_manage, name='admin_bulk_delete'),

    path('manage/sections/', views_admin.section_list, name='admin_section_list'),
    path('manage/sections/new/', views_admin.section_create, name='admin_section_create'),
    path('manage/sections/<int:pk>/edit/', views_admin.section_edit, name='admin_section_edit'),
    path('manage/sections/<int:pk>/delete/', views_admin.section_delete, name='admin_section_delete'),

    path('manage/subjects/', views_admin.subject_list, name='admin_subject_list'),
    path('manage/subjects/new/', views_admin.subject_create, name='admin_subject_create'),
    path('manage/subjects/<int:pk>/edit/', views_admin.subject_edit, name='admin_subject_edit'),
    path('manage/subjects/<int:pk>/delete/', views_admin.subject_delete, name='admin_subject_delete'),

    path('manage/groups/', views_admin.teachinggroup_list, name='admin_teachinggroup_list'),
    path('manage/groups/new/', views_admin.teachinggroup_create, name='admin_teachinggroup_create'),
    path('manage/groups/<int:pk>/edit/', views_admin.teachinggroup_edit, name='admin_teachinggroup_edit'),
    path('manage/groups/<int:pk>/delete/', views_admin.teachinggroup_delete, name='admin_teachinggroup_delete'),

    path('manage/routines/', views_admin.routine_list, name='admin_routine_list'),
    path('manage/routines/new/', views_admin.routine_create, name='admin_routine_create'),
    path('manage/routines/<int:pk>/edit/', views_admin.routine_edit, name='admin_routine_edit'),
    path('manage/routines/<int:pk>/delete/', views_admin.routine_delete, name='admin_routine_delete'),

    path('manage/networks/', views_admin.network_list, name='admin_network_list'),
    path('manage/networks/new/', views_admin.network_create, name='admin_network_create'),
    path('manage/networks/<int:pk>/edit/', views_admin.network_edit, name='admin_network_edit'),
    path('manage/networks/<int:pk>/delete/', views_admin.network_delete, name='admin_network_delete'),

    path('manage/domains/', views_admin.domain_list, name='admin_domain_list'),
    path('manage/domains/new/', views_admin.domain_create, name='admin_domain_create'),
    path('manage/domains/<int:pk>/edit/', views_admin.domain_edit, name='admin_domain_edit'),
    path('manage/domains/<int:pk>/delete/', views_admin.domain_delete, name='admin_domain_delete'),

    path('manage/devices/', views_admin.device_list, name='admin_device_list'),
    path('manage/devices/<int:pk>/revoke/', views_admin.device_revoke, name='admin_device_revoke'),

    path('manage/audit/', views_admin.audit_list, name='admin_audit_list'),
    path('manage/settings/', views_admin.system_settings, name='admin_system_settings'),
]

