from django.urls import path

from .views import (
    certificate,
    eligibility,
    pending_dashboard,
    report,
    signatory,
)

urlpatterns = [
    # Certificate
    path('certificates/', certificate.CertificateListCreateAPIView.as_view()),
    path('certificates/<int:pk>/', certificate.CertificateDetailAPIView.as_view()),
    path('certificates/<int:pk>/send/', certificate.CertificateSendView.as_view(), name='certificate-send'),
    path('certificates/number-preview/', certificate.CertificateNumberPreviewView.as_view()),

    # Signatory
    path('signatories/', signatory.SignatoryPersonListCreateAPIView.as_view()),
    path('signatories/<int:pk>/', signatory.SignatoryPersonDetailAPIView.as_view()),

    # Eligibility
    path('eligible-students/', eligibility.CompletedStudentsForCertificateView.as_view()),
    path('eligible-staff/', eligibility.EligibleStaffForCertificateView.as_view()),

    # Pending Controls Dashboard
    path('pending-dashboard/', pending_dashboard.CertificatePendingDashboardAPIView.as_view(), name='certificate-pending-dashboard'),

    # Report
    path('certificate-report/', report.CertificateRecordReportView.as_view(), name='certificate-report'),
]
