from django.urls import path

from .views import legacy

# Legacy commented-out certificate routes isolated from active urls.py.
# Not included in core/urls.py.
legacy_urlpatterns = [
    path('generate/', legacy.CertificateListCreateView.as_view(), name='certificate-list-create'),
    path('generate/<int:pk>/', legacy.CertificateDetailView.as_view(), name='certificate-detail'),
    path('generate/<int:pk>/proof/', legacy.CertificateProofView.as_view(), name='certificate-proof'),
    path('generate/<int:pk>/data/', legacy.CertificateDataView.as_view(), name='certificate-data'),
    path('generate/<int:pk>/download/', legacy.CertificateDownloadView.as_view(), name='certificate-download'),

    # Staff endpoints
    path('staff/', legacy.StaffListView.as_view(), name='staff-list'),
    path('staff/<int:id>/', legacy.StaffDetailView.as_view(), name='staff-detail'),
    path('employee-certificates/', legacy.EmployeeCertificateCreateView.as_view(), name='employee-certificate-create'),

    # Management Staff Signature
    path('management-signatures/', legacy.ManagementSignatureListView.as_view()),

    # Reports
    path('reports/certificate/', legacy.CertificateReportView.as_view(), name='legacy-certificate-report'),

    # Public Request
    path('public-request/', legacy.PublicCertificateRequestView.as_view(), name='public-certificate-request'),

    # Certificate History
    path('history/', legacy.CertificateHistoryListCreateView.as_view(), name='certificate-history-list-create'),
]
