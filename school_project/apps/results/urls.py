from django.urls import path

from . import views

app_name = "results"

urlpatterns = [
    path("staff/login/", views.StaffLoginView.as_view(), name="staff_login"),
    path("staff/logout/", views.StaffLogoutView.as_view(), name="staff_logout"),
    path("staff/dashboard/", views.StaffDashboardView.as_view(), name="staff_dashboard"),
    path("staff/verification/", __import__("apps.results.verification", fromlist=["verification_dashboard"]).verification_dashboard, name="verification_dashboard"),
    path("staff/verification/<int:entry_id>/verify/", __import__("apps.results.verification", fromlist=["verify_result_entry"]).verify_result_entry, name="verify_result_entry"),
    path("staff/register-student/", views.StaffStudentRegistrationView.as_view(), name="register_student"),
    path("staff/enrollment/<int:enrollment_id>/subjects/", views.EnrollmentSubjectOfferingView.as_view(), name="enrollment_subjects"),
    path("staff/bulk-register/", views.StudentCSVRegistrationView.as_view(), name="bulk_register"),
    path("staff/bulk-register/confirm/", views.StudentCSVRegistrationConfirmView.as_view(), name="bulk_register_confirm"),
    path("staff/bulk-register/template/", views.StudentCSVTemplateView.as_view(), name="bulk_register_template"),
    path("staff/access-denied/", views.StaffAccessDeniedView.as_view(), name="access_denied"),
    path("staff/master-sheet/", views.MasterSheetView.as_view(), name="master_sheet"),
    path("staff/promotion-results/", views.PromotionResultView.as_view(), name="promotion_results"),
    path("staff/promotions/", views.PromotionWorkflowView.as_view(), name="promotion_workflow"),
    path("staff/promotions/<int:batch_id>/", views.PromotionBatchDetailView.as_view(), name="promotion_batch_detail"),
    path("staff/promotions/<int:batch_id>/decision/<int:decision_id>/", views.PromotionDecisionOverrideView.as_view(), name="promotion_decision_override"),
    path("staff/promotions/<int:batch_id>/confirm/", views.PromotionBatchConfirmView.as_view(), name="promotion_batch_confirm"),
    path("staff/promotions/<int:batch_id>/cancel/", views.PromotionBatchCancelView.as_view(), name="promotion_batch_cancel"),
    path("staff/promotions/<int:batch_id>/export.csv", views.PromotionBatchCSVView.as_view(), name="promotion_batch_export"),
    path("staff/result/<int:student_id>/<int:term_id>/", views.StaffResultPrintView.as_view(), name="staff_result_print"),
    path("staff/class-results/", views.StaffClassResultsPrintView.as_view(), name="staff_class_results_print"),
]
