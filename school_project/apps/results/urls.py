from django.urls import path

from . import views

app_name = "results"

urlpatterns = [
    path("staff/login/", views.StaffLoginView.as_view(), name="staff_login"),
    path("staff/logout/", views.StaffLogoutView.as_view(), name="staff_logout"),
    path("staff/dashboard/", views.StaffDashboardView.as_view(), name="staff_dashboard"),
    path("staff/register-student/", views.StaffStudentRegistrationView.as_view(), name="register_student"),
    path("staff/enrollment/<int:enrollment_id>/subjects/", views.EnrollmentSubjectOfferingView.as_view(), name="enrollment_subjects"),
    path("staff/bulk-register/", views.StudentCSVRegistrationView.as_view(), name="bulk_register"),
    path("staff/bulk-register/confirm/", views.StudentCSVRegistrationConfirmView.as_view(), name="bulk_register_confirm"),
    path("staff/bulk-register/template/", views.StudentCSVTemplateView.as_view(), name="bulk_register_template"),
    path("staff/access-denied/", views.StaffAccessDeniedView.as_view(), name="access_denied"),
    path("staff/master-sheet/", views.MasterSheetView.as_view(), name="master_sheet"),
    path("staff/promotion-results/", views.PromotionResultView.as_view(), name="promotion_results"),
    path("staff/result/<int:student_id>/<int:term_id>/", views.StaffResultPrintView.as_view(), name="staff_result_print"),
    path("staff/class-results/", views.StaffClassResultsPrintView.as_view(), name="staff_class_results_print"),
]
