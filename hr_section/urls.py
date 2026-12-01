from django.urls import path, include
from rest_framework.routers import DefaultRouter

from .views import (
    EnquiryCreateView,
    EnquiryDetailView,
    EnquiryStatusUpdateView,
    EnquiryStatisticsView,
    SearchEnquiryView,
    ErpEnquiryListCreateView,
    ErpEnquiryDetailView,
    ErpEnquiryStatusUpdateView,
    ErpEnquiryStatisticsView,
    DesignationView,
    DesignationDetailView,
    JobPostingView,
    JobPostingDetailView,
    JobPostingDisplayForUserView,
    JobPostingStats,
    JobApplicationView,
    JobApplicationWithoutJob,
    JobApplicationListView,
    JobApplicationDetailView,
    JobApplicationStatusUpdateView,
    JobApplicationSearchView,
    JobApplicationStatsAPIView,
    OfferLetterListCreateAPIView,
    OfferLetterDetailAPIView,
    OfferLetterShareAPIView,
    OfferLetterAnnexureAPIView,
    HrDashaboardView,
    HrDashboardMetricsAPIView,
    HrDashboardActionItemsAPIView,
    HrDashboardLiveAttendanceAPIView,
    HrDashboardLeavesActiveUpcomingAPIView,
    HrDashboardUpcomingHolidaysAPIView,
    HrDashboardDepartmentsSummaryAPIView,
    HrDashboardMilestonesAPIView,
    HrDashboardRecruitmentJobsSummaryAPIView,
    HrDashboardRecentApplicationsAPIView,
    HrDashboardPayrollStatusAPIView,
    HrDashboardStaffInternsAPIView,
    HrDashboardStaffMilestonesAPIView,
    HrDashboardStaffBirthdaysAPIView,
    HRPolicyViewSet,
    HRPolicySectionCreateView,
    HRPolicySectionDetailView,
    HRPolicySubtitleCreateView,
    HRPolicySubtitleDetailView,
    HRPolicySectionPointCreateView,
    HRPolicySubtitlePointCreateView,
    HRPolicyPointDetailView,
    HrPendingDashboardAPIView,
    CompanyAssetListCreateView,
    CompanyAssetDetailView,
    CompanyAssetAssignView,
    AssetAssignmentReturnView,
    AssetAssignmentListView,
    StaffAssetsView,
    ExitRequestListCreateView,
    ExitRequestDetailView,
    ExitRequestReviewView,
    ExitRequestWithdrawView,
    ExitHandoverListCreateView,
    ExitHandoverDetailView,
    ExitAssetClearanceView,
    ExitSettlementView,
    ExitExperienceCertificateView,
    ExitCompleteView,
)

router = DefaultRouter()
router.register(r'policies', HRPolicyViewSet, basename='hr-policy')

urlpatterns = [
    # HR Policies - granular section / subtitle / point endpoints
    path('policies/<int:policy_id>/sections/', HRPolicySectionCreateView.as_view(), name='hr-policy-section-create'),
    path('policies/sections/<int:pk>/', HRPolicySectionDetailView.as_view(), name='hr-policy-section-detail'),
    path('policies/sections/<int:section_id>/subtitles/', HRPolicySubtitleCreateView.as_view(), name='hr-policy-subtitle-create'),
    path('policies/sections/<int:section_id>/points/', HRPolicySectionPointCreateView.as_view(), name='hr-policy-section-point-create'),
    path('policies/subtitles/<int:pk>/', HRPolicySubtitleDetailView.as_view(), name='hr-policy-subtitle-detail'),
    path('policies/subtitles/<int:subtitle_id>/points/', HRPolicySubtitlePointCreateView.as_view(), name='hr-policy-subtitle-point-create'),
    path('policies/points/<int:pk>/', HRPolicyPointDetailView.as_view(), name='hr-policy-point-detail'),

    # HR Policies (CRUD)
    path('', include(router.urls)),

    # Enquiry
    path('enquiry/', EnquiryCreateView.as_view(), name='enquiry'),
    path('enquiry/<int:pk>/', EnquiryDetailView.as_view(), name='enquiry_detail'),
    path('enquiry/<int:pk>/status/', EnquiryStatusUpdateView.as_view(), name='enquiry_status_update'),
    path('enquiry/statistics/', EnquiryStatisticsView.as_view(), name='enquiry_statistics'),
    path('enquiry/search/', SearchEnquiryView.as_view(), name='enquiry_search'),

    # ERP Enquiry
    path('erp/enquiry/', ErpEnquiryListCreateView.as_view(), name='erp-enquiry'),
    path('erp/enquiry/<int:pk>/', ErpEnquiryDetailView.as_view(), name='erp-enquiry-detail'),
    path('erp/enquiry/<int:pk>/status/', ErpEnquiryStatusUpdateView.as_view(), name='erp-enquiry-status-update'),
    path('erp/enquiry/statistics/', ErpEnquiryStatisticsView.as_view(), name='erp-enquiry-statistics'),

    # Designation & Recruitment
    path('designation/', DesignationView.as_view(), name='designation_list'),
    path('designation/<int:pk>/', DesignationDetailView.as_view(), name='designation_detail'),
    path('job_posting/', JobPostingView.as_view(), name='job_posting'),
    path('job_posting/<int:pk>/', JobPostingDetailView.as_view(), name='job_posting_detail'),
    path('job_posting/<int:job_id>/apply/', JobApplicationView.as_view(), name='job-apply'),
    path('job_posting/apply/', JobApplicationWithoutJob.as_view(), name='job_application_without_job'),
    path('job_posting/stats/', JobPostingStats.as_view(), name='job_posting_stats'),

    path('job_posting/user/', JobPostingDisplayForUserView.as_view(), name='job_posting_display_for_user'),
    path('job_posting/user/<int:job_id>/', JobPostingDisplayForUserView.as_view(), name='job_posting_display_for_user_detail'),

    path('job_application/', JobApplicationListView.as_view(), name='job_application_list'),
    path('job_application/<int:application_id>/', JobApplicationDetailView.as_view(), name='job_application_detail'),
    path('job_application/<int:application_id>/status/', JobApplicationStatusUpdateView.as_view(), name='job_application_status_update'),
    path('job_application/search/', JobApplicationSearchView.as_view(), name='job_application_resume'),
    path('job_application/stats/', JobApplicationStatsAPIView.as_view(), name='job_application_stats'),

    # Offer Letter
    path("offer-letters/", OfferLetterListCreateAPIView.as_view(), name="offer-letter-list-create"),
    path("offer-letters/<int:pk>/", OfferLetterDetailAPIView.as_view(), name="offer-letter-detail"),
    path("offer-letters/<int:pk>/share/", OfferLetterShareAPIView.as_view(), name="offer-letter-share"),
    path("offer-letters/<int:pk>/annexure/", OfferLetterAnnexureAPIView.as_view(), name="offer-letter-annexure"),
    
    # Dashboard
    path('dashboard/', HrDashaboardView.as_view(), name='hr_dashboard_overview'),
    path('dashboard/metrics/', HrDashboardMetricsAPIView.as_view(), name='hr_dashboard_metrics'),
    path('dashboard/action-items/', HrDashboardActionItemsAPIView.as_view(), name='hr_dashboard_action_items'),
    path('dashboard/attendance-live/', HrDashboardLiveAttendanceAPIView.as_view(), name='hr_dashboard_attendance_live'),
    path('dashboard/leaves/active-upcoming/', HrDashboardLeavesActiveUpcomingAPIView.as_view(), name='hr_dashboard_leaves_active_upcoming'),
    path('dashboard/holidays/upcoming/', HrDashboardUpcomingHolidaysAPIView.as_view(), name='hr_dashboard_holidays_upcoming'),
    path('dashboard/departments-summary/', HrDashboardDepartmentsSummaryAPIView.as_view(), name='hr_dashboard_departments_summary'),
    path('dashboard/employee-milestones/', HrDashboardMilestonesAPIView.as_view(), name='hr_dashboard_milestones'),
    path('dashboard/recruitment/jobs-summary/', HrDashboardRecruitmentJobsSummaryAPIView.as_view(), name='hr_dashboard_recruitment_jobs'),
    path('dashboard/recruitment/recent-applications/', HrDashboardRecentApplicationsAPIView.as_view(), name='hr_dashboard_recent_applications'),
    path('dashboard/payroll/current-status/', HrDashboardPayrollStatusAPIView.as_view(), name='hr_dashboard_payroll_status'),
    path('dashboard/staff-interns/', HrDashboardStaffInternsAPIView.as_view(), name='hr_dashboard_staff_interns'),
    path('dashboard/staff-milestones/', HrDashboardStaffMilestonesAPIView.as_view(), name='hr_dashboard_staff_milestones'),
    path('dashboard/staff-birthdays/', HrDashboardStaffBirthdaysAPIView.as_view(), name='hr_dashboard_staff_birthdays'),

    # Pending Controls Dashboard
    path('pending-dashboard/', HrPendingDashboardAPIView.as_view(), name='hr_pending_dashboard'),

    # Asset Management
    path('assets/', CompanyAssetListCreateView.as_view(), name='hr-asset-list-create'),
    path('assets/<int:pk>/', CompanyAssetDetailView.as_view(), name='hr-asset-detail'),
    path('assets/<int:pk>/assign/', CompanyAssetAssignView.as_view(), name='hr-asset-assign'),
    path('assets/assignments/', AssetAssignmentListView.as_view(), name='hr-asset-assignment-list'),
    path('assets/assignments/<int:assignment_id>/return/', AssetAssignmentReturnView.as_view(), name='hr-asset-assignment-return'),
    path('assets/staff/<int:staff_id>/', StaffAssetsView.as_view(), name='hr-asset-staff-detail'),

    # Exit Management
    path('exit-management/', ExitRequestListCreateView.as_view(), name='hr-exit-list-create'),
    path('exit-management/<int:pk>/', ExitRequestDetailView.as_view(), name='hr-exit-detail'),
    path('exit-management/<int:pk>/review/', ExitRequestReviewView.as_view(), name='hr-exit-review'),
    path('exit-management/<int:pk>/withdraw/', ExitRequestWithdrawView.as_view(), name='hr-exit-withdraw'),
    path('exit-management/<int:pk>/handovers/', ExitHandoverListCreateView.as_view(), name='hr-exit-handover-list-create'),
    path('exit-management/handovers/<int:item_id>/', ExitHandoverDetailView.as_view(), name='hr-exit-handover-detail'),
    path('exit-management/<int:pk>/asset-clearance/', ExitAssetClearanceView.as_view(), name='hr-exit-asset-clearance'),
    path('exit-management/<int:pk>/settlement/', ExitSettlementView.as_view(), name='hr-exit-settlement'),
    path('exit-management/<int:pk>/experience-certificate/', ExitExperienceCertificateView.as_view(), name='hr-exit-experience-certificate'),
    path('exit-management/<int:pk>/complete/', ExitCompleteView.as_view(), name='hr-exit-complete'),
]
