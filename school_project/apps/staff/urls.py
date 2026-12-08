from django.urls import path

from . import views

app_name = "staff"

urlpatterns = [
    path("staff/", views.StaffDirectoryView.as_view(), name="directory"),
    path("management/", views.ManagementView.as_view(), name="management"),
    path("teacher/login/", views.TeacherLoginView.as_view(), name="teacher_login"),
    path("teacher/dashboard/", views.teacher_dashboard, name="teacher_dashboard"),
    path("teacher/class-results/<int:assignment_id>/publish/", views.class_teacher_publish, name="class_teacher_publish"),
    path("staff/bulk-teaching-assignments/", views.bulk_teaching_assignments, name="bulk_teaching_assignments"),
    path("teacher/scores/<int:assignment_id>/", views.teacher_score_entry, name="teacher_score_entry"),
    path("staff/admin-score-assignments/", views.admin_score_assignments, name="admin_score_assignments"),
    path("staff/admin-score-assignments/<int:assignment_id>/scores/", views.admin_score_entry, name="admin_score_entry"),
    path("teacher/password-change/", views.TeacherPasswordChangeView.as_view(), name="teacher_password_change"),
    path("teacher/password-change/done/", views.TeacherPasswordChangeDoneView.as_view(), name="teacher_password_change_done"),
]
