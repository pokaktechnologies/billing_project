from django.urls import path
from . import views
from . import pending_dashboard

urlpatterns = [
    # path('generate/', views.CertificateListCreateView.as_view(), name='certificate-list-create'),
    # path('generate/<int:pk>/', views.CertificateDetailView.as_view(), name='certificate-detail'),
    # path('generate/<int:pk>/proof/', views.CertificateProofView.as_view(), name='certificate-proof'),
    # path('generate/<int:pk>/data/', views.CertificateDataView.as_view(), name='certificate-data'),
    # path('generate/<int:pk>/send/', views.CertificateSendView.as_view(), name='certificate-send'),
    # path('generate/<int:pk>/download/', views.CertificateDownloadView.as_view(), name='certificate-download'),
    # # Staff endpoints
    # path('staff/', views.StaffListView.as_view(), name='staff-list'),
    # path('staff/<int:id>/', views.StaffDetailView.as_view(), name='staff-detail'),
    # path('employee-certificates/', views.EmployeeCertificateCreateView.as_view(), name='employee-certificate-create'),

    # # Management Staff Signature 
    # path("management-signatures/", views.ManagementSignatureListView.as_view()),

    # #Reports
    # path("reports/certificate/", views.CertificateReportView.as_view(),name="certificate-report"),
    # # Public Request
    # path('public-request/', views.PublicCertificateRequestView.as_view(), name='public-certificate-request'),

    # # Certificate History
    # path('history/', views.CertificateHistoryListCreateView.as_view(), name='certificate-history-list-create'),


        # Certificate
    path('certificates/', views.CertificateListCreateAPIView.as_view()),
    path('certificates/<int:pk>/', views.CertificateDetailAPIView.as_view()),
    path('certificates/<int:pk>/send/', views.CertificateSendView.as_view(), name='certificate-send'),
    path('certificates/number-preview/', views.CertificateNumberPreviewView.as_view()),

    # Signatory
    path('signatories/', views.SignatoryPersonListCreateAPIView.as_view()),
    path('signatories/<int:pk>/', views.SignatoryPersonDetailAPIView.as_view()),

    path('eligible-students/', views.CompletedStudentsForCertificateView.as_view()),
    path('eligible-staff/', views.EligibleStaffForCertificateView.as_view()),

    # Pending Controls Dashboard
    path('pending-dashboard/', pending_dashboard.CertificatePendingDashboardAPIView.as_view(), name='certificate-pending-dashboard'),

    # NEW REPORT
    path('certificate-report/', views.CertificateRecordReportView.as_view(), name='certificate-report'),
]