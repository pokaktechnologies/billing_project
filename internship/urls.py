from django.urls import path, include
from .views import application, instructor, intern, report_view, internship_admin, recorded_class, live_class, attendance, pending_dashboard
from .views.registration import StudentRegistrationReportView

instructor_patterns = [
    path('course/', instructor.InstructorCourseListCreateAPIView.as_view(), name='instructor-course-list'),
    path('course/<int:pk>/', instructor.InstructorCourseRetrieveUpdateDestroyAPIView.as_view(), name='instructor-course-detail'),
    path('assigned-staff-course/', instructor.InstructorAssignedStaffCourseListCreateAPIView.as_view(), name='instructor-assignedstaffcourse-list'),
    path('assigned-staff-course/<int:pk>/', instructor.InstructorAssignedStaffCourseRetrieveUpdateDestroyAPIView.as_view(), name='instructor-assignedstaffcourse-detail'),
    path('course/<int:course_id>/enrolled-students/', instructor.CourseEnrolledStudentsListAPIView.as_view(), name='instructor-course-enrolled-students'),
    path('students/', instructor.StudentListAPIView.as_view()),
    path('students/<int:pk>/', instructor.StudentProfileInfoAPIView.as_view()),
    path('students/stats/', instructor.StudentsStatsAPIView.as_view()),

    path('study-material/', instructor.StudyMaterialAPIView.as_view(), name='instructor-study-material-list'),
    path('study-material/<int:pk>/', instructor.StudyMaterialDetailAPIView.as_view(), name='instructor-study-material-detail'),

    path('study-material/<int:course_id>/course/', instructor.CourseStudyMaterialListAPIView.as_view(), name='instructor-course-study-material-list'),


    path('tasks/', instructor.TaskListCreateAPIView.as_view()),
    path('tasks/<int:pk>/', instructor.TaskRetrieveUpdateDestroyAPIView.as_view()),
    path('tasks/<int:pk>/detail/', instructor.TaskDetailAPIView.as_view()),
    path('tasks/stats/', instructor.TaskStatsAPIView.as_view()),
    path('tasks/intern/<int:student_id>/stats/', instructor.InternTaskStatsAPIView.as_view()),
    # path('tasks/intern/<int:staff_id>/stats/', instructor.InternTaskStatsAPIView.as_view()),
    path('batch/<int:batch_id>/tasks/', instructor.BatchTaskListAPIView.as_view(), name='instructor-batch-task-list'),
    path('attachments/<int:pk>/', instructor.TaskAttachmentDeleteAPIView.as_view()),

    path('students/<int:student_id>/performance/', instructor.StudentPerformanceStatsAPIView.as_view()),



    path('submissions/', instructor.InstructorSubmissionListAPIView.as_view()),
    path('submissions/<int:pk>/', instructor.InstructorSubmissionDetailAPIView.as_view()),
    path('submissions/<int:pk>/review/', instructor.InstructorSubmissionReviewAPI.as_view()),
    path('submissions/stats/', instructor.SubmissionStatsAPIView.as_view()),

    path('faculty/my-courses/', instructor.FacultyCourseListAPIView.as_view()),
    path('faculty/my-students/', instructor.FacultyStudentsAPIView.as_view()),
    # path('course/<int:course_id>/installments/', instructor.InstallmentListAPIView.as_view()),

    # path("payments/", instructor.CoursePaymentListCreateAPIView.as_view()),
    # path("payments-list/", instructor.CoursePaymentListAPIView.as_view()),
    # path("payments/<int:pk>/", instructor.CoursePaymentRetrieveAPIView.as_view()),
    # path("payments/<int:pk>/delete/", instructor.CoursePaymentDestroyAPIView.as_view()),

    # path("payments/<int:pk>/detail/", instructor.CoursePaymentDetailAPIView.as_view()),

    path('classes/', instructor.MyFacultyClassSectionListAPIView.as_view(), name='faculty-class-section-list'),
    path('sections/<int:section_id>/attendance/', attendance.SectionAttendanceAPIView.as_view(), name='faculty-section-attendance'),
    path('sections/<int:section_id>/attendance-history/', attendance.SectionAttendanceHistoryAPIView.as_view(), name='faculty-section-attendance-history'),

    path('tests/', instructor.TestListCreateAPIView.as_view(), name='test-list-create'),
    path('tests/<int:pk>/', instructor.TestDetailAPIView.as_view(), name='test-detail'),
    path('tests/<int:test_id>/questions/<int:question_id>/upload/', instructor.QuestionFileUploadAPIView.as_view(), name='question-file-upload'),
    path('tests/<int:test_id>/submissions/', instructor.InstructorTestSubmissionListAPIView.as_view(), name='instructor-test-submissions'),
    path('tests/submissions/<int:attempt_id>/', instructor.InstructorTestSubmissionDetailAPIView.as_view(),name='instructor-test-submission-detail'),
    path('tests/submissions/<int:attempt_id>/evaluate/', instructor.InstructorEvaluateSubmissionAPIView.as_view(), name='instructor-evaluate-submission'),


    path('templates/',            instructor.ReportTemplateListCreateView.as_view()),
    path('templates/<int:pk>/',   instructor.ReportTemplateDetailView.as_view()),

    # Instructor Live Classes
    path('live-classes/', live_class.LiveClassListCreateAPIView.as_view(), name='instructor-live-classes-list-create'),
    path('live-classes/<int:pk>/', live_class.LiveClassDetailAPIView.as_view(), name='instructor-live-classes-detail'),
    path('live-classes/<int:pk>/start/', live_class.LiveClassStartAPIView.as_view(), name='instructor-live-classes-start'),
    path('live-classes/<int:pk>/end/', live_class.LiveClassEndAPIView.as_view(), name='instructor-live-classes-end'),
    
    # # Template
    # path('templates/',         instructor.ReportTemplateListCreateView.as_view()),
    # path('templates/<int:pk>/', instructor.ReportTemplateDetailView.as_view()),

    # # Section
    # path('templates/<int:template_id>/sections/', instructor.SectionCreateView.as_view()),
    # path('sections/<int:pk>/',                    instructor.SectionDetailView.as_view()),

    # # Field
    # path('sections/<int:section_id>/fields/', instructor.FieldCreateView.as_view()),
    # path('fields/<int:pk>/',                  instructor.FieldDetailView.as_view()),


    path('report-batches/', instructor.FacultyReportBatchListAPIView.as_view()),
    path('report-batches/<int:batch_id>/students/', instructor.FacultyBatchStudentReportAPIView.as_view()),
    path('reports/',instructor.StudentReportListCreateAPIView.as_view()),
    path('reports/<int:pk>/',instructor.StudentReportDetailAPIView.as_view()),

    # Recorded Classes (Faculty upload & list)
    path('recorded-classes/', recorded_class.RecordedClassListCreateAPIView.as_view(), name='instructor-recorded-classes-list-create'),
    path('recorded-classes/<int:pk>/', recorded_class.RecordedClassDetailAPIView.as_view(), name='instructor-recorded-classes-detail'),

    # Pending Controls Dashboard
    path('pending-dashboard/', pending_dashboard.FacultyPendingDashboardAPIView.as_view(), name='faculty-pending-dashboard'),

]


intern_patterns = [
    # Recorded Classes for enrolled students
    path('recorded-classes/', recorded_class.StudentRecordedClassListAPIView.as_view(), name='intern-recorded-classes-list'),
    path('course/', intern.MyCourseView.as_view(), name='intern-course-list'),
    path('course/<int:pk>/', intern.MyCourseDetailView.as_view(), name='intern-course-detail'),
    path('course/<int:course_id>/study-materials/', intern.MyCourseStudyMaterialListAPIView.as_view(), name='intern-course-study-material-list'),
    path('study-material/<int:pk>/', intern.MyStudyMaterialDetailView.as_view(), name='intern-study-material-detail'),
    path("my-study-materials/", intern.MyStudyMaterialListAPIView.as_view()),

    path("tasks/", intern.MyTaskViewSet.as_view({'get': 'list'})),
    path("tasks/<int:pk>/", intern.MyTaskViewSet.as_view({'get': 'retrieve'})),
    path('tasks/stats/', intern.MyTaskStatsAPIView.as_view()),

    path('submissions/', intern.TaskSubmissionListCreateAPI.as_view()),
    path('submissions/<int:pk>/', intern.TaskSubmissionDetailAPI.as_view()),
    path('submission-attachments/<int:pk>/', intern.DeleteTaskSubmissionAttachmentAPI.as_view()),

    path('payments/', intern.MyCoursePaymentListAPIView.as_view()),
    path('classes/', intern.MyClassSectionListAPIView.as_view(), name='intern-class-section-list'),
    path('my-attendance/', attendance.StudentMyAttendanceAPIView.as_view(), name='intern-my-attendance'),


    path('tests/', intern.StudentTestListAPIView.as_view(), name='student-test-list'),
    path('tests/<int:test_id>/', intern.StudentTestDetailAPIView.as_view(), name='student-test-detail'),
    path('tests/<int:test_id>/start/', intern.StartTestAPIView.as_view(), name='student-test-start'),
    path('attempts/<int:attempt_id>/answer/', intern.SaveAnswerAPIView.as_view(), name='student-save-answer'),
    path('attempts/<int:attempt_id>/submit/', intern.SubmitTestAPIView.as_view(), name='student-submit-test'),
    path('attempts/<int:attempt_id>/result/', intern.TestResultAPIView.as_view(), name='student-test-result'),


    path('my-reports/', intern.MyStudentReportListAPIView.as_view(), name='my-student-reports'),
    path('my-reports/<int:pk>/', intern.MyStudentReportDetailAPIView.as_view(), name='my-student-report-detail'),

    #Dashboard
    path('dashaboard/',intern.InternDashboardAPIView.as_view()),

    # Intern Live Classes
    path('live-classes/', live_class.StudentLiveClassListAPIView.as_view(), name='intern-live-classes-list'),
    path('live-classes/<int:pk>/join/', live_class.StudentLiveClassJoinAPIView.as_view(), name='intern-live-classes-join'),
]

internship_admin_patterns = [
    path('course/', internship_admin.CourseListCreateAPIView.as_view(), name='instructor-course-list'),
    path('course/<int:pk>/', internship_admin.CourseRetrieveUpdateDestroyAPIView.as_view(), name='instructor-course-detail'),
    path("installment-plan/", internship_admin.InstallmentListAPIView.as_view()),
    path("installment-plan/<int:pk>/", internship_admin.InstallmentPlanUpdateAPIView.as_view()),

    path('course/<int:course_id>/installments/', internship_admin.InstallmentSelectionListAPIView.as_view()),

    #Faculty
    path('faculty/', internship_admin.FacultyListCreateAPIView.as_view(), name='faculty-list'),
    path('faculty/<int:pk>/', internship_admin.FacultyRetrieveUpdateDestroyAPIView.as_view(), name='faculty-detail'),
    # path('course-faculty/', internship_admin.FacultyListCreateAPIView.as_view(), name='course-faculty-list'),
    # path('course-faculty/<int:pk>/', internship_admin.FacultyRetrieveUpdateDestroyAPIView.as_view(), name='course-faculty-detail'),
    path('faculties/dropdown/', internship_admin.AvailableFacultyListAPIView.as_view(), name='available-faculty-list'),
    path("faculty/batches/",internship_admin.FacultyBatchListAPIView.as_view(),name="faculty-batch-list",),

    #Batch
    path('batch/preview/', internship_admin.BatchNumberPreviewAPIView.as_view(), name='batch-number-preview'),
    path('batch/', internship_admin.BatchListCreateAPIView.as_view(), name='batch-list'),
    path('batch/<int:pk>/', internship_admin.BatchRetrieveUpdateDestroyAPIView.as_view(), name='batch-detail'),

    path("students/", internship_admin.StudentListCreateAPIView.as_view(), name="student-list-create"),
    path("students/<int:id>/", internship_admin.StudentRetrieveUpdateDestroyAPIView.as_view(), name="student-detail"),
    path("students/<int:pk>/profile/", internship_admin.StudentProfileDetailAPIView.as_view()),
    path("students/<int:pk>/credentials/", internship_admin.StudentCredentialsAPIView.as_view(), name="student-credentials"),
    path("students-count/", internship_admin.StudentCountAPIView.as_view(), name="student-count"),
    path("batch-information/", internship_admin.BatchInformationAPIView.as_view()),
    path("students-manage-count/", internship_admin.StudentManageCountAPIView.as_view(), name="student-manage-count"),


    path("enrollments/", internship_admin.StudentCourseEnrollmentView.as_view(), name="student-course-enrollment-list-create"),
    path("enrollments/<int:pk>/", internship_admin.StudentCourseEnrollmentDetailView.as_view(), name="student-course-enrollment-detail"),

    path("centers/", internship_admin.CenterListCreateAPIView.as_view(), name="center-list-create"),
    path("centers/<int:pk>/", internship_admin.CenterRetrieveUpdateDestroyAPIView.as_view(), name="center-detail"),

    path("payments/", internship_admin.CoursePaymentListCreateAPIView.as_view()),
    path("payments/<int:pk>/detail/", internship_admin.StudentPaymentDetailAPIView.as_view()),
    path("payments/<int:pk>/delete/", internship_admin.CoursePaymentDestroyAPIView.as_view()),
    path("payments/<int:pk>/", internship_admin.CoursePaymentRetrieveAPIView.as_view()),
    path("payments-list/", internship_admin.StudentPaymentListAPIView.as_view()),

    path("class/", internship_admin.ClassListCreateAPIView.as_view()),
    path("class/<int:pk>/", internship_admin.ClassRetrieveUpdateDestroyAPIView.as_view()),
    path("sections/", internship_admin.SectionListCreateAPIView.as_view()),
    path("sections/<int:pk>/", internship_admin.SectionRetrieveUpdateDeleteAPIView.as_view()),

    path('students/available/', internship_admin.AvailableStudentsView.as_view(), name='available-students'),

    # report 
    path('admin/reports/', internship_admin.AdminStudentReportListAPIView.as_view()),
    path('admin/reports/<int:pk>/', internship_admin.AdminStudentReportDetailAPIView.as_view()),

    # dashboard
    path("dashboard/academic/", internship_admin.AcademicDashboardAPIView.as_view()),
    path("dashboard/pending/", pending_dashboard.AcademicPendingDashboardAPIView.as_view(), name="academic-pending-dashboard"),
    path("pending-works/", pending_dashboard.AcademicPendingDashboardAPIView.as_view(), name="academic-pending-works"),
    path("batches/<int:batch_id>/unassigned-students/", internship_admin.BatchUnassignedStudentsAPIView.as_view(), name="batch-unassigned-students",),
    path("batches/<int:batch_id>/assign-students/", internship_admin.BatchAssignStudentsAPIView.as_view(), name="batch-assign-students",),

    # reciept
    path(
        "students/payment-receipt/<int:pk>/",
        internship_admin.StudentAdmissionReceiptAPIView.as_view(),
    ),
]

report_patterns = [
    path('reports-task/', report_view.TaskReportAPIView.as_view()),  # changed to student based
    path('reports-intern_performance/', report_view.InternTaskPerformanceReportView.as_view()),
    path('report-task-submission/', report_view.TaskSubmissionReportAPIView.as_view()), # changed to student based
    path("reports-intern-payment-summary/", report_view.InternPaymentSummaryReportAPIView.as_view()),
    path("reports-intern-summary/", report_view.InternSummaryReportAPIView.as_view()),
    path("report-enrollment/", report_view.EnrollmentReportAPIView.as_view()),

    path("center/", report_view.CenterReportsView.as_view(), name="center-reports"),
    path("center/<int:pk>/", report_view.CenterDetailReportView.as_view(), name="center-detail-report"),

    path("batch/", report_view.BatchReportAPIView.as_view(), name="batch-reports"),
    path("batch/<int:pk>/", report_view.BatchDetailReportAPIView.as_view(), name="batch-detail-report"),

    path("course/", report_view.CourseReportAPIView.as_view(), name="course-reports"),
    path("course/<int:pk>/", report_view.CourseDetailReportAPIView.as_view(), name="course-detail-report"),

    path('counsellors/', report_view.CounsellorListAPIView.as_view()),
    path('counsellors/<int:counsellor_id>/students/', report_view.CounsellorStudentsAPIView.as_view()),
    path('counsellors/<int:counsellor_id>/conversion/', report_view.CounsellorConversionReportAPIView.as_view()),
    path('counsellors/<int:counsellor_id>/proceed-to-hr/', report_view.CounsellorProceedToHRAPIView.as_view()),

    path('hr/counsellor-submissions/', report_view.HRSubmissionsListAPIView.as_view()),
    path('hr/counsellor-submissions/<int:pk>/', report_view.HRSubmissionDetailAPIView.as_view()),
    path('hr/counsellor-submissions/<int:pk>/action/', report_view.HRSubmissionActionAPIView.as_view()),

    path("faculty/", report_view.FacultyReportAPIView.as_view(), name="faculty-reports"),
    path("faculty/<int:pk>/", report_view.FacultyDetailReportAPIView.as_view(), name="faculty-detail-report"),

    

    path("registration/", report_view.RegistrationReportAPIView.as_view(), name="registration-report"),
    path("payment-report/", internship_admin.PaymentReportListAPIView.as_view()),

    path("student-registration/", StudentRegistrationReportView.as_view(), name="student-registration-report"),
    path("application-report/", application.InternshipApplicationReportView.as_view(), name="internship-application-report"),
    path("application-report/summary/",application.InternshipApplicationSummaryView.as_view(),name="internship-application-report-summary",),

    # Breakdown Standalone Reports (Pure Lists)
    path("admissions/", report_view.AdmissionsReportListAPIView.as_view(), name="report-admissions"),
    path("admissions/summary/", report_view.AdmissionsSummaryReportAPIView.as_view(), name="report-admissions-summary"),
    path("registrations/", report_view.RegistrationsReportListAPIView.as_view(), name="report-registrations"),
    path("payments/", report_view.PaymentsReportListAPIView.as_view(), name="report-payments"),
]

urlpatterns = [
    path('instructor/', include((instructor_patterns))),
    path('intern/', include((intern_patterns))),
    path('', include((internship_admin_patterns))),
    path('applications/', application.InternshipApplicationAPIView.as_view(), name='internship-application-list-create'),
    path('applications/<int:pk>/', application.InternshipApplicationAPIView.as_view(), name='internship-application-detail'),
    # path('applications/<int:pk>/confirm-slot/', application.InternshipSlotConfirmationAPIView.as_view(), name="confirm_internship_slot"),
    path('applications/<int:pk>/slot-confirmation/', application.InternshipSlotConfirmationAPIView.as_view(), name="internship_slot_confirmation"),
    path('applications/<int:pk>/convert/', application.ConvertApplicationToStudentAPIView.as_view(), name="convert_application_to_student"),
    path('public/courses/', application.PublicCourseListAPIView.as_view(), name='public-course-list'),
    path('public/counsellors/', application.PublicCounsellorListAPIView.as_view(), name='public-counsellor-list'),
    path('report/', include(report_patterns)),
    path('recorded-classes/', recorded_class.RecordedClassListCreateAPIView.as_view(), name='admin-recorded-classes-list-create'),
    path('recorded-classes/<int:pk>/', recorded_class.RecordedClassDetailAPIView.as_view(), name='admin-recorded-classes-detail'),

    # Admin Live Classes & Webhook
    path('live-classes/', live_class.LiveClassListCreateAPIView.as_view(), name='admin-live-classes-list-create'),
    path('live-classes/<int:pk>/', live_class.LiveClassDetailAPIView.as_view(), name='admin-live-classes-detail'),
    path('live-classes/<int:pk>/start/', live_class.LiveClassStartAPIView.as_view(), name='admin-live-classes-start'),
    path('live-classes/<int:pk>/end/', live_class.LiveClassEndAPIView.as_view(), name='admin-live-classes-end'),
    path('live-classes/webhook/', live_class.LiveClassWebhookAPIView.as_view(), name='livekit-webhook'),
]

