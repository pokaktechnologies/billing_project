from django.shortcuts import get_object_or_404
from rest_framework import generics,filters, status
from rest_framework.response import Response
from internship.utils import is_attempt_fully_evaluated
from internship.serializers.intern import TestResultSerializer
from internship.models import Course, Student, Faculty
from internship.serializers.instructor import CourseSerializer
from internship.models import AssignedStaffCourse
from internship.serializers.instructor import *
from accounts.permissions import HasModulePermission
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView
from django.db.models import Q, Prefetch
from attendance.models import DailyAttendance
from django_filters.rest_framework import DjangoFilterBackend
from decimal import Decimal
from datetime import timedelta
from rest_framework.filters import SearchFilter
from accounts.models import StaffProfile
from internship.serializers.internship_admin import StudentSerializer
from django.db.models import Count

# ===== Course Views ======
class InstructorCourseListCreateAPIView(generics.ListCreateAPIView):
    queryset = Course.objects.prefetch_related("installments", "department").order_by('-created_at')
    serializer_class = CourseSerializer
    permission_classes = [IsAuthenticated]



class InstructorCourseRetrieveUpdateDestroyAPIView(
    generics.RetrieveUpdateDestroyAPIView
):
    queryset = Course.objects.prefetch_related("installments", "department")
    serializer_class = CourseSerializer
    permission_classes = [IsAuthenticated]



# class InstallmentListAPIView(generics.ListAPIView):
#     serializer_class = CourseInstallmentSerializer
#     permission_classes = [IsAuthenticated]


#     def get_queryset(self):
#         course_id = self.kwargs.get("course_id")
#         return InstallmentPlan.objects.filter(course_id=course_id).order_by("due_days")


class InstructorAssignedStaffCourseListCreateAPIView(generics.ListCreateAPIView):
    queryset = AssignedStaffCourse.objects.select_related("staff", "course").order_by("-assigned_date")
    permission_classes = [IsAuthenticated]


    def get_serializer_class(self):
        if self.request.method == "POST":
            return AssignedStaffCourseCreateSerializer
        return AssignedStaffCourseSerializer

    def create(self, request, *args, **kwargs):
        serializer = AssignedStaffCourseCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        created_objects = serializer.save()

        # return full details
        data = AssignedStaffCourseSerializer(created_objects, many=True).data
        return Response(data, status=201)


class InstructorAssignedStaffCourseRetrieveUpdateDestroyAPIView(
    generics.RetrieveUpdateDestroyAPIView
):
    queryset = AssignedStaffCourse.objects.select_related("staff", "course")
    serializer_class = AssignedStaffCourseDetailSerializer
    permission_classes = [IsAuthenticated]



#list staff inter by course id (Enrolled Students(count))
class CourseEnrolledStudentsListAPIView(APIView):
    permission_classes = [IsAuthenticated]


    def get(self, request, course_id):

        #search by student name
        student_name_search = request.query_params.get("student_name")

        #filter by enrollment date range
        enrollment_date_from = request.query_params.get("date_from")
        enrollment_date_to = request.query_params.get("date_to")

        #filter by course
        try:
            course = Course.objects.get(id=course_id)
        except Course.DoesNotExist:
            return Response({"detail": "Course not found."}, status=404)

        assigned_staff_courses = AssignedStaffCourse.objects.filter(course=course).select_related("staff__user")

        #search by student name (first name) if query param provided
        if student_name_search:
            assigned_staff_courses = assigned_staff_courses.filter(
                staff__user__first_name__icontains=student_name_search
            )

        #filter by enrollment date range if query params provided
        if enrollment_date_from:
            assigned_staff_courses = assigned_staff_courses.filter(assigned_date__gte=enrollment_date_from)
        if enrollment_date_to:
            assigned_staff_courses = assigned_staff_courses.filter(assigned_date__lte=enrollment_date_to)

        serializer = AssignedStaffCourseSerializer(assigned_staff_courses, many=True)
        return Response(
            {
                 "enrolled_students_count": assigned_staff_courses.count(),
                "enrolled_students": serializer.data,
            }
        )


# ===== Intern Views ======

class StudentListAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        course_id = request.query_params.get("course")
        name = request.query_params.get("name")
        status = request.query_params.get("status")
        batch_id = request.query_params.get("batch")

        staff_profile = getattr(request.user, "staff_profile", None)
        faculty = getattr(staff_profile, "faculty_profile", None)

        qs = Student.objects.select_related(
            "profile__user",
            "course",
            "batch",
            "center"
        ).order_by("-created_at", "-id")
        

        if faculty:
            qs = qs.filter(enrollments__batch__faculties=faculty)
        else:
            qs = qs.none()

        # batch filter
        if batch_id:
            qs = qs.filter(batch_id=batch_id)

        # course filter
        if course_id:
            qs = qs.filter(course_id=course_id)

        # active/inactive
        if status:

            if status == "active":
                qs = qs.filter(status='active')
            elif status == "inactive":
                qs = qs.filter(status='inactive')
            elif status == "completed":
                qs = qs.filter(status='completed')

        # name filter
        if name:
            qs = qs.filter(
                Q(profile__user__first_name__icontains=name) |
                Q(profile__user__last_name__icontains=name) |
                Q(profile__user__email__icontains=name)
            )

        qs = qs.order_by("-created_at", "-id")

        serializer = StudentSerializer(qs, many=True)
        return Response(serializer.data)


class StudentProfileInfoAPIView(generics.RetrieveAPIView):
    permission_classes = [IsAuthenticated]

    serializer_class = StudentSerializer
    queryset = Student.objects.select_related(
        "profile__user",
        "course",
        "batch",
        "center",
        "payment_type",
        "councellor"
    )


class StudentsStatsAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):

        try:
            faculty = request.user.staff_profile.faculty_profile
        except AttributeError:
            return Response(
                {"error": "Logged-in user is not a faculty"},
                status=403
            )

        # faculty batches
        faculty_batches = faculty.batches.all()

        # students under faculty
        students = Student.objects.filter(
            enrollments__batch__in=faculty_batches
        ).distinct()

        total = students.count()
        active = students.filter(status='active').count()
        inactive = students.filter(status='inactive').count()
        completed = students.filter(status='completed').count()

        return Response({
            "total_students": total,
            "active_students": active,
            "inactive_students": inactive,
            "completed_students": completed,
        })


# ====== Study Material ViewSet ======

class StudyMaterialAPIView(generics.ListCreateAPIView):

    serializer_class = StudyMaterialSerializer
    permission_classes = [IsAuthenticated]

    filter_backends = [DjangoFilterBackend, SearchFilter]

    filterset_fields = [
        'course',
        'batches',
        'material_type'
    ]

    search_fields = [
        'title',
        'description'
    ]

    def get_queryset(self):

        return (
            StudyMaterial.objects
            .filter(
                batches__isnull=False
            )
            .distinct()
            .order_by("-created_at")
        )


class StudyMaterialDetailAPIView(generics.RetrieveUpdateDestroyAPIView):
    queryset = StudyMaterial.objects.all()
    serializer_class = StudyMaterialSerializer
    permission_classes = [IsAuthenticated]



# list study materials by course
class CourseStudyMaterialListAPIView(generics.ListAPIView):
    serializer_class = StudyMaterialSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        course_id = self.kwargs.get("course_id")
        batch_id = self.kwargs.get("batch_id")

        title = self.request.query_params.get("title")
        material_type = self.request.query_params.get("type")

        queryset = StudyMaterial.objects.all()

        if course_id:
            queryset = queryset.filter(course_id=course_id)

        if batch_id:
            queryset = queryset.filter(batches__id=batch_id)

        if title:
            queryset = queryset.filter(title__icontains=title)

        if material_type:
            queryset = queryset.filter(material_type=material_type)

        return queryset.order_by("-created_at")

    def list(self, request, *args, **kwargs):
        queryset = self.get_queryset()
        serializer = self.get_serializer(queryset, many=True)
        return Response({
            "count": queryset.count(),
            "results": serializer.data
        })


# ===== Task Views ======

from internship.models import Task
class TaskListCreateAPIView(generics.ListCreateAPIView):
    serializer_class = TaskSerializer
    permission_classes = [IsAuthenticated]
    queryset = Task.objects.all().order_by('-id')

    def get_queryset(self):
        qs = Task.objects.all().order_by('-id')

        title = self.request.query_params.get("title")
        student_ids = self.request.query_params.get("student")
        course = self.request.query_params.get("course")
        batch = self.request.query_params.get("batch")
        status = self.request.query_params.get("status")

        assigned_from = self.request.query_params.get("assigned_from")
        assigned_to = self.request.query_params.get("assigned_to")

        due_from = self.request.query_params.get("due_from")
        due_to = self.request.query_params.get("due_to")

        # base fltr
        if course:
            qs = qs.filter(course_id=course)

        if batch:
            qs = qs.filter(batch_id=batch)

        if title:
            qs = qs.filter(title__icontains=title)

        # std flt
        if student_ids:
            student_ids = [int(x) for x in student_ids.split(",") if x.isdigit()]
            qs = qs.filter(assignments__student_id__in=student_ids)

        # sts fltr
        if status:
            qs = qs.filter(assignments__status=status)

        # asn dt
        if assigned_from:
            qs = qs.filter(assignments__assigned_at__date__gte=assigned_from)

        if assigned_to:
            qs = qs.filter(assignments__assigned_at__date__lte=assigned_to)

        # due dt
        if due_from:
            qs = qs.filter(assignments__revision_due_date__gte=due_from)

        if due_to:
            qs = qs.filter(assignments__revision_due_date__lte=due_to)

        return qs.distinct()

class TaskRetrieveUpdateDestroyAPIView(generics.RetrieveUpdateDestroyAPIView):
    queryset = Task.objects.all()
    serializer_class = TaskSerializer
    permission_classes = [IsAuthenticated]

class TaskDetailAPIView(generics.RetrieveAPIView):
    queryset = Task.objects.all()
    serializer_class = InstructorTaskDetailSerializer
    permission_classes = [IsAuthenticated]


class BatchTaskListAPIView(generics.ListAPIView):
    serializer_class = TaskSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        batch_id = self.kwargs.get("batch_id")
        return Task.objects.filter(batch_id=batch_id).order_by('-id')


class TaskAttachmentDeleteAPIView(generics.DestroyAPIView):
    queryset = TaskAttachment.objects.all()
    permission_classes = [IsAuthenticated]


class TaskStatsAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, format=None):
        from django.db import models

        total_tasks = Task.objects.count()
        total_task_assignments = TaskAssignment.objects.count()   # <-- THIS

        status_counts = (
            TaskAssignment.objects
            .values('status')
            .annotate(count=models.Count('id'))
        )

        stats = {
            "total_tasks": total_tasks,
            "total_task_assignments": total_task_assignments,   # <-- ADDED
            "pending": 0,
            "submitted": 0,
            "revision_required": 0,
            "completed": 0,
        }

        for row in status_counts:
            stats[row["status"]] = row["count"]

        return Response(stats)


class StudentPerformanceStatsAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, student_id):
        qs = TaskAssignment.objects.filter(student_id=student_id)
        student = Student.objects.select_related("profile").get(id=student_id)
        total = qs.count()
        completed = qs.filter(status="completed").count()
        pending = qs.filter(status="pending").count()
        submitted = qs.filter(status="submitted").count()
        revision = qs.filter(status="revision_required").count()

        # ---- Attendance (if students have attendance) ----
        attendance_qs = DailyAttendance.objects.filter(staff=student.profile)

        total_days = attendance_qs.count()

        if total_days > 0:
            full_days = attendance_qs.filter(status="full_day").count()
            half_days = attendance_qs.filter(status="half_day").count()

            attend_score = full_days * 1 + half_days * 0.5
            attendance_percentage = round((attend_score / total_days) * 100, 2)
        else:
            attendance_percentage = None

        # ---- Performance Status ----
        if attendance_percentage is None:
            performance_status = "No attendance data"
        elif attendance_percentage >= 90:
            performance_status = "Excellent"
        elif 75 <= attendance_percentage < 90:
            performance_status = "Good"
        elif 50 <= attendance_percentage < 75:
            performance_status = "Average"
        else:
            performance_status = "Poor"

        return Response({
            "group1": {
                "tasks_completed": completed,
            },
            "group2": {
                "pending_tasks": pending,
            },
            "group3": {
                "attendance_percentage": attendance_percentage,
                "performance_status": performance_status,
            }
        })

from django.db.models import Subquery, OuterRef, F
from django.utils.timezone import now

from collections import defaultdict
from django.utils.timezone import now

class InternTaskStatsAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, student_id, format=None):

        # 🔹 pull ALL assignments for that student
        assignments = (
            TaskAssignment.objects
            .filter(student_id=student_id)
            .select_related("task")
            .order_by("task_id", "-assigned_at")
        )

        # 🔹 pick latest assignment per task
        latest_by_task = {}
        for a in assignments:
            if a.task_id not in latest_by_task:
                latest_by_task[a.task_id] = a

        latest = latest_by_task.values()

        # 🔹 counts
        total_tasks = len(latest)
        completed = sum(1 for a in latest if a.status == "completed")
        pending = sum(1 for a in latest if a.status == "pending")
        submitted = sum(1 for a in latest if a.status == "submitted")
        revision = sum(1 for a in latest if a.status == "revision_required")

        # 🔹 overdue check
        today = now().date()
        overdue = sum(
            1 for a in latest
            if a.task.due_date < today and a.status != "completed"
        )

        return Response({
            "total_tasks": total_tasks,
            "pending": pending,
            "submitted": submitted,
            "revision_required": revision,
            "completed": completed,
            "overdue": overdue,
        })


# ===== Submission Views ======

class InstructorSubmissionListAPIView(generics.ListAPIView):

    serializer_class = InstructorSubmissionSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):

        try:
            faculty = self.request.user.staff_profile.faculty_profile

        except AttributeError:
            return TaskSubmission.objects.none()

        # faculty batches
        faculty_batches = faculty.batches.all()

        # students under faculty batches
        student_ids = Student.objects.filter(
            enrollments__batch__in=faculty_batches
        ).values_list("id", flat=True)

        # submissions only from those students
        qs = TaskSubmission.objects.select_related(
            "assignment__task",
            "assignment__student__profile__user",
            "assignment__staff__user"
        ).filter(
            assignment__student_id__in=student_ids
        )

        title = self.request.query_params.get("title")
        student = self.request.query_params.get("student")
        status = self.request.query_params.get("status")
        search = self.request.query_params.get("search")

        # title filter
        if title:
            qs = qs.filter(
                assignment__task__title__icontains=title
            )

        # status filter
        if status:
            qs = qs.filter(
                assignment__status=status
            )

        # student filter
        if student:

            if student.isdigit():

                qs = qs.filter(
                    assignment__student_id=int(student)
                )

            else:

                qs = qs.filter(
                    Q(
                        assignment__student__profile__user__first_name__icontains=student
                    ) |
                    Q(
                        assignment__student__profile__user__last_name__icontains=student
                    ) |
                    Q(
                        assignment__student__profile__user__email__icontains=student
                    )
                )

        # global search
        if search:

            qs = qs.filter(
                Q(
                    assignment__task__title__icontains=search
                ) |
                Q(
                    assignment__student__profile__user__first_name__icontains=search
                ) |
                Q(
                    assignment__student__profile__user__last_name__icontains=search
                )
            )

        return qs.order_by("-id").distinct()


# detail view to review a submission
class InstructorSubmissionDetailAPIView(generics.RetrieveAPIView):
    serializer_class = InstructorSubmissionDetailSerializer
    permission_classes = [IsAuthenticated]   # add your instructor permission

    def get_queryset(self):
        return TaskSubmission.objects.all()

class InstructorSubmissionReviewAPI(generics.UpdateAPIView):
    serializer_class = InstructorSubmissionReviewSerializer
    permission_classes = [IsAuthenticated]   # add your instructor permission

    def get_queryset(self):
        return TaskSubmission.objects.all()


class SubmissionStatsAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, format=None):
        # Get all task assignments (each assignment represents one staff-task pair)
        assignments = TaskAssignment.objects.all()

        stats = {
            "total_assignments": assignments.count(),
            "pending": 0,
            "submitted": 0,
            "revision_required": 0,
            "completed": 0,
        }

        for assignment in assignments:
            # Use assignment.status, because the status lives here — not in submissions
            status = assignment.status

            # Validate status exists in stats (just safety)
            if status in stats:
                stats[status] += 1

        return Response(stats)

# course under the faculy with id passing
# class FacultyCourseListAPIView(APIView):
#     def get(self, request, faculty_id):
#         courses = Course.objects.filter(
#             batches__faculties__id=faculty_id,
#             is_active=True
#         ).select_related(
#             "department", "tax_settings"
#         ).prefetch_related(
#             "batches__faculties",
#             "installment_plans__items"
#         ).distinct()
#
#         serializer = CourseSerializer(courses, many=True)
#         return Response(serializer.data, status=status.HTTP_200_OK)

# course under faculty with requst.user
class FacultyCourseListAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        try:
            faculty = request.user.staff_profile.faculty_profile
        except AttributeError:
            return Response(
                {"error": "Logged-in user is not a faculty"},
                status=403
            )

        courses = (
            Course.objects.filter(
                batches__faculties=faculty,
                is_active=True
            )
            .select_related(
                "department",
                "tax_settings"
            )
            .prefetch_related(
                "batches__faculties",
                "installment_plans__items"
            )
            .annotate(
                enrolled_student_count=Count(
                    "enrollments__student",
                    distinct=True
                )
            )
            .distinct()
        )

        serializer = CourseSerializer(courses, many=True)
        return Response(serializer.data)

# students under faculty with id
# class FacultyStudentsAPIView(APIView):
#
#     def get(self, request, faculty_id):
#         try:
#             faculty = Faculty.objects.get(id=faculty_id)
#         except Faculty.DoesNotExist:
#             return Response({"error": "Faculty not found"}, status=404)
#
#         # Get batches handled by faculty
#         batches = faculty.batches.all()
#
#         # Get students in those batches
#         students = Student.objects.filter(batch__in=batches)
#
#         serializer = StudentSerializer(students, many=True)
#         return Response(serializer.data, status=status.HTTP_200_OK)

# students under faculty with request.user
class FacultyStudentsAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        try:
            faculty = request.user.staff_profile.faculty_profile
        except AttributeError:
            return Response(
                {"error": "Logged-in user is not a faculty"},
                status=403
            )

        # base queryset (students under faculty batches)
        batches = faculty.batches.all()

        # use enrollment instead of student.batch
        enrollments = StudentCourseEnrollment.objects.select_related(
            "student__profile__user",
            "batch",
            "course"
        ).filter(
            batch__in=batches
        )

        # extract students
        students = Student.objects.filter(
            id__in=enrollments.values_list("student_id", flat=True)
        ).select_related(
            "profile__user", "course", "batch"
        ).distinct()

        # filters
        name = request.query_params.get("search")
        status = request.query_params.get("status")
        course = request.query_params.get("course")
        department = request.query_params.get("department")
        batch = request.query_params.get("batch")

        if name:
            students = students.filter(
                Q(profile__user__first_name__icontains=name) |
                Q(profile__user__last_name__icontains=name) |
                Q(profile__user__email__icontains=name)
            )

        if status:
            if status.lower() == "active":
                students = students.filter(status='active')
            elif status.lower() == "inactive":
                students = students.filter(status='inactive')
            elif status.lower() == "completed":
                students = students.filter(status='completed')

        if course:
            students = students.filter(enrollments__course_id=course)

        if department:
            students = students.filter(enrollments__course__department_id=department)

        if batch:
            students = students.filter(enrollments__batch_id=batch)

        students = students.order_by("-created_at", "-id")

        serializer = StudentSerializer(students.distinct(), many=True)
        return Response(serializer.data)
    

class MyFacultyClassSectionListAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        # Get faculty profile for logged-in user
        try:
            faculty = Faculty.objects.get(user__user=request.user, is_active=True)
        except Faculty.DoesNotExist:
            return Response(
                {"detail": "User has no faculty profile"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        class_id = request.query_params.get("class")
        if class_id:
            try:
                class_id = int(class_id)
            except (TypeError, ValueError):
                return Response(
                    {"class": "Class must be a valid integer."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        day = request.query_params.get("day")
        valid_days = {value for value, _label in SectionDay.DAYS}
        if day and day not in valid_days:
            return Response(
                {"day": f"Invalid day. Allowed values: {', '.join(sorted(valid_days))}."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        today = timezone.now().date()
        sections = (
            Section.objects
            .filter(
                batch__faculties=faculty,        # Faculty assigned to batch
                batch__is_active=True,
                batch__end_date__gte=today,
            )
            .select_related("class_obj", "class_obj__center", "batch", "batch__course")
            .prefetch_related("days")
            .order_by("class_obj__name", "class_obj_id", "start_time", "id")
            .distinct()
        )

        if class_id:
            sections = sections.filter(class_obj_id=class_id)

        if day:
            sections = sections.filter(days__day=day).distinct()

        classes = (
            Class.objects
            .filter(id__in=sections.values("class_obj_id"))
            .select_related("center")
            .prefetch_related(
                Prefetch(
                    "sections",
                    queryset=sections,
                    to_attr="faculty_sections",
                )
            )
            .order_by("name", "id")
        )

        serializer = FacultyClassSectionSerializer(
            classes,
            many=True,
            context={"request": request},
        )
        return Response(serializer.data)
    

# views.py

from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.parsers import JSONParser, MultiPartParser
from django.shortcuts import get_object_or_404
from ..serializers.instructor import TestSerializer


class TestListCreateAPIView(APIView):
    permission_classes = [IsAuthenticated]
    parser_classes = [JSONParser]

    def get(self, request):
        tests = Test.objects.select_related('course', 'batch') \
                            .prefetch_related(
                                'sections__questions__options'
                            )

        # Filters
        course_id = request.query_params.get('course')
        batch_id = request.query_params.get('batch')
        status_filter = request.query_params.get('status')

        if course_id:
            tests = tests.filter(course_id=course_id)
        if batch_id:
            tests = tests.filter(batch_id=batch_id)
        if status_filter:
            tests = tests.filter(status=status_filter)

        serializer = TestSerializer(tests, many=True)
        return Response(serializer.data)

    def post(self, request):
        serializer = TestSerializer(data=request.data)
        if serializer.is_valid():
            test = serializer.save()
            return Response(TestSerializer(test).data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class TestDetailAPIView(APIView):
    permission_classes = [IsAuthenticated]
    parser_classes = [JSONParser]

    def _get_test(self, pk):
        return get_object_or_404(
            Test.objects.prefetch_related('sections__questions__options'),
            pk=pk
        )

    def get(self, request, pk):
        test = self._get_test(pk)
        return Response(TestSerializer(test).data)

    def patch(self, request, pk):
        test = self._get_test(pk)
        serializer = TestSerializer(test, data=request.data, partial=True)
        if serializer.is_valid():
            test = serializer.save()
            return Response(TestSerializer(test).data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    def delete(self, request, pk):
        test = get_object_or_404(Test, pk=pk)
        test.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class QuestionFileUploadAPIView(APIView):
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser]

    def post(self, request, test_id, question_id):
        question = get_object_or_404(
            TestQuestion,
            id=question_id,
            section__test_id=test_id  # security check
        )

        file = request.FILES.get('file')
        if not file:
            return Response(
                {"detail": "file is required."},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Old file cleanup
        if question.file:
            question.file.delete(save=False)

        question.file = file
        question.save()
        return Response({"file_url": question.file.url})

    def delete(self, request, test_id, question_id):
        question = get_object_or_404(
            TestQuestion,
            id=question_id,
            section__test_id=test_id
        )

        if question.file:
            question.file.delete(save=False)
            question.file = None
            question.save()

        return Response(status=status.HTTP_204_NO_CONTENT)


class InstructorTestSubmissionListAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, test_id):

        faculty = request.user.staff_profile.faculty_profile

        test = get_object_or_404(
            Test,
            id=test_id,
            batch__faculties=faculty
        )

        attempts = TestAttempt.objects.filter(
            test=test,
            status='submitted'
        ).select_related(
            "student__profile__user"
        ).prefetch_related(
            "answers__selected_option",
            "answers__question"
        )

        # search
        search = request.query_params.get("search")
        if search:
            attempts = attempts.filter(
                Q(student__profile__user__first_name__icontains=search) |
                Q(student__profile__user__last_name__icontains=search) |
                Q(student__profile__user__email__icontains=search)
            )

        total = attempts.count()
        evaluated_count = 0

        response_data = []

        total_questions = TestQuestion.objects.filter(
            section__test=test
        ).count()

        for attempt in attempts:

            user = attempt.student.profile.user

            # MCQ score
            correct = 0
            for answer in attempt.answers.all():
                if answer.selected_option and answer.selected_option.is_correct:
                    correct += 1

            # evaluation check 
            evaluated = is_attempt_fully_evaluated(attempt)

            if evaluated:
                evaluated_count += 1

            response_data.append({
                "attempt_id": attempt.id,
                "student_name": f"{user.first_name} {user.last_name}",
                "email": user.email,
                "score": f"{correct}/{total_questions}",
                "time_taken": attempt.time_taken_seconds,
                "status": "evaluated" if evaluated else "pending",
                "submitted_at": attempt.submitted_at
            })

        return Response({
            "summary": {
                "total": total,
                "evaluated": evaluated_count,
                "pending": total - evaluated_count
            },
            "submissions": response_data
        })
    

class InstructorTestSubmissionDetailAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, attempt_id):

        faculty = request.user.staff_profile.faculty_profile

        attempt = get_object_or_404(
            TestAttempt.objects.select_related(
                "test",
                "student__profile__user"
            ).prefetch_related(
                'test__sections__questions__options',
                'answers__question__section',
                'answers__question__options',
                'answers__selected_option',
            ),
            id=attempt_id,
            test__batch__faculties=faculty,
            status='submitted'
        )

        serializer = TestResultSerializer(attempt)

        user = attempt.student.profile.user

        return Response({
            "student": {
                "name": f"{user.first_name} {user.last_name}",
                "email": user.email
            },
            "test": serializer.data,
            "final_score": f"{serializer.data['scored_marks']}/{serializer.data['total_marks']}"
        })
    

class InstructorEvaluateSubmissionAPIView(APIView):

    permission_classes = [IsAuthenticated]

    def patch(self, request, attempt_id):

        faculty = request.user.staff_profile.faculty_profile
        attempt = get_object_or_404(
            TestAttempt,
            id=attempt_id,
            test__batch__faculties=faculty,
            status='submitted'
        )
        answers_data = request.data.get("answers", [])
        overall_feedback = request.data.get("overall_feedback")

        for item in answers_data:
            answer = get_object_or_404(
                TestAnswer,
                id=item.get("answer_id"),
                attempt=attempt
            )
            serializer = TestAnswerEvaluationSerializer(
                answer,
                data={
                    "marks_awarded": item.get("marks_awarded"),
                    "feedback": item.get("feedback"),
                },
                partial=True
            )

            serializer.is_valid(raise_exception=True)
            updated_answer = serializer.save(
                reviewed_at=timezone.now()
            )

        # overall remarks
        if overall_feedback is not None:
            attempt.overall_feedback = overall_feedback
            attempt.save()

        return Response({
            "message": "Evaluation completed successfully",
            "evaluated": is_attempt_fully_evaluated(attempt)
        })
    



# views/instructor.py

from rest_framework import generics
from rest_framework.exceptions import ValidationError

from ..models import ReportTemplate
from ..serializers.instructor import (
    ReportTemplateListSerializer,
    ReportTemplateDetailSerializer,
    ReportTemplateWriteSerializer,
)


class ReportTemplateListCreateView(generics.ListCreateAPIView):
    """
    GET  /api/templates/?course=<id>  → list
    POST /api/templates/              → create (with sections & fields)
    """

    def get_serializer_class(self):
        if self.request.method == 'POST':
            return ReportTemplateWriteSerializer
        return ReportTemplateListSerializer

    def get_queryset(self):
        qs = ReportTemplate.objects.all().order_by('-created_at')
        course_id = self.request.query_params.get('course')
        if course_id:
            qs = qs.filter(course_id=course_id)
        return qs
    
    # filter_backends = [DjangoFilterBackend]
    # filterset_fields = ['course']


class ReportTemplateDetailView(generics.RetrieveUpdateDestroyAPIView):
    """
    GET    /api/templates/<id>/  → full detail
    PATCH  /api/templates/<id>/  → update (sections recreated)
    DELETE /api/templates/<id>/  → delete
    """

    def get_queryset(self):
        return ReportTemplate.objects.prefetch_related('sections__fields')

    def get_serializer_class(self):
        if self.request.method in ['PUT', 'PATCH']:
            return ReportTemplateWriteSerializer
        return ReportTemplateDetailSerializer

    http_method_names = ['get', 'patch', 'delete']




    # # Template

    # from rest_framework import generics, status
    # from rest_framework.response import Response
    # from rest_framework.exceptions import ValidationError
    # from ..constants import FIELD_CONFIG_DEFAULTS

    # from ..models import ReportTemplate, TemplateSection, TemplateField
    # from ..serializers.instructor import (
    #     ReportTemplateListSerializer,
    #     ReportTemplateDetailSerializer,
    #     TemplateSectionSerializer,
    #     TemplateFieldSerializer,
    # )


    # # ─────────────────────────────────────────
    # # ReportTemplate — List & Create
    # # ─────────────────────────────────────────
    # class ReportTemplateListCreateView(generics.ListCreateAPIView):
    #     """
    #     GET  /api/templates/?course=<id>   → list templates
    #     POST /api/templates/               → create template
    #     """

    #     def get_serializer_class(self):
    #         if self.request.method == 'POST':
    #             return ReportTemplateDetailSerializer
    #         return ReportTemplateListSerializer

    #     def get_queryset(self):
    #         qs = ReportTemplate.objects.all().order_by('-created_at')
    #         course_id = self.request.query_params.get('course')
    #         if course_id:
    #             qs = qs.filter(course_id=course_id)
    #         return qs


    # # ─────────────────────────────────────────
    # # ReportTemplate — Retrieve, Update, Delete
    # # ─────────────────────────────────────────
    # class ReportTemplateDetailView(generics.RetrieveUpdateDestroyAPIView):
    #     """
    #     GET    /api/templates/<id>/   → full detail with sections & fields
    #     PATCH  /api/templates/<id>/   → update name / description / is_active
    #     DELETE /api/templates/<id>/   → delete template
    #     """
    #     queryset = ReportTemplate.objects.prefetch_related(
    #         'sections__fields'          # single DB query for nested data
    #     )
    #     serializer_class = ReportTemplateDetailSerializer
    #     http_method_names = ['get', 'patch', 'delete']


    # # ─────────────────────────────────────────
    # # TemplateSection — Add to Template
    # # ─────────────────────────────────────────
    # class SectionCreateView(generics.CreateAPIView):
    #     """
    #     POST /api/templates/<template_id>/sections/
    #     body: { "title": "Code Quality Metrics" }
    #     """
    #     serializer_class = TemplateSectionSerializer

    #     def perform_create(self, serializer):
    #         template_id = self.kwargs['template_id']
    #         try:
    #             template = ReportTemplate.objects.get(id=template_id)
    #         except ReportTemplate.DoesNotExist:
    #             raise ValidationError("Template not found.")

    #         # Auto order — next number
    #         next_order = template.sections.count() + 1
    #         serializer.save(template=template, order=next_order)


    # # ─────────────────────────────────────────
    # # TemplateSection — Update & Delete
    # # ─────────────────────────────────────────
    # class SectionDetailView(generics.RetrieveUpdateDestroyAPIView):
    #     """
    #     PATCH  /api/sections/<id>/   → update title or order
    #     DELETE /api/sections/<id>/   → delete section (fields cascade)
    #     """
    #     queryset = TemplateSection.objects.all()
    #     serializer_class = TemplateSectionSerializer
    #     http_method_names = ['patch', 'delete']


    # # ─────────────────────────────────────────
    # # TemplateField — Add to Section
    # # ─────────────────────────────────────────
    # class FieldCreateView(generics.CreateAPIView):
    #     """
    #     POST /api/sections/<section_id>/fields/
    #     body: { "label": "", "field_type": "rating" }

    #     Shortcut buttons (+text, +rating...) hit this endpoint
    #     with field_type pre-filled.
    #     """
    #     serializer_class = TemplateFieldSerializer

    #     def perform_create(self, serializer):
    #         section_id = self.kwargs['section_id']
    #         try:
    #             section = TemplateSection.objects.get(id=section_id)
    #         except TemplateSection.DoesNotExist:
    #             raise ValidationError("Section not found.")

    #         field_type = self.request.data.get('field_type', 'text')

    #         # Auto order
    #         next_order = section.fields.count() + 1

    #         # Auto config default
    #         config = self.request.data.get('config') or FIELD_CONFIG_DEFAULTS.get(field_type, {})

    #         serializer.save(
    #             section=section,
    #             order=next_order,
    #             config=config,
    #         )


    # # ─────────────────────────────────────────
    # # TemplateField — Update & Delete
    # # ─────────────────────────────────────────
    # class FieldDetailView(generics.RetrieveUpdateDestroyAPIView):
    #     """
    #     PATCH  /api/fields/<id>/   → update label, config, is_required
    #     DELETE /api/fields/<id>/   → delete field
    #     """
    #     queryset = TemplateField.objects.all()
    #     serializer_class = TemplateFieldSerializer
    #     http_method_names = ['patch', 'delete']


class StudentReportListCreateAPIView(generics.ListCreateAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = StudentReportSerializer

    def get_queryset(self):
        faculty = (self.request.user.staff_profile.faculty_profile)
        qs = StudentReport.objects.select_related(
            'student',
            'batch',
            'template',
            'faculty'
        ).prefetch_related(
            'field_values__field'
        ).filter(
            faculty=faculty
        ).order_by('-submitted_at')

        student = self.request.query_params.get('student')
        batch = self.request.query_params.get('batch')

        if student:
            qs = qs.filter(student_id=student)

        if batch:
            qs = qs.filter(batch_id=batch)

        return qs

class StudentReportDetailAPIView(generics.RetrieveUpdateDestroyAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = StudentReportSerializer

    def get_queryset(self):
        faculty = self.request.user.staff_profile.faculty_profile
        return (
            StudentReport.objects
            .select_related(
                'student',
                'batch',
                'template',
                'faculty'
            )
            .prefetch_related(
                'field_values__field'
            )
            .filter(
                faculty=faculty
            )
        )

# faculty de under el ulla batch listing
class FacultyReportBatchListAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):

        faculty = request.user.staff_profile.faculty_profile
        batches = Batch.objects.filter(
            faculties=faculty
        ).select_related(
            "course"
        ).prefetch_related(
            "students"
        ).distinct()

        response_data = []
        for batch in batches:
            student_count = StudentCourseEnrollment.objects.filter(
                batch=batch
            ).count()
            report_count = StudentReport.objects.filter(
                batch=batch,
                faculty=faculty
            ).count()

            response_data.append({
                "id": batch.id,
                "batch_name": batch.batch_number,
                "course_name": batch.course.title,
                "student_count": student_count,
                "report_count": report_count
            })

        return Response(response_data)
        

# batch nte under el ulla students listing with report bool
class FacultyBatchStudentReportAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, batch_id):

        faculty = request.user.staff_profile.faculty_profile
        batch = get_object_or_404(
            Batch,
            id=batch_id,
            faculties=faculty
        )
        enrollments = StudentCourseEnrollment.objects.select_related(
            "student__profile__user"
        ).filter(
            batch=batch
        )

        response_data = []
        for enrollment in enrollments:
            student = enrollment.student
            report = StudentReport.objects.filter(
                student=student,
                batch=batch,
                faculty=faculty
            ).first()

            user = student.profile.user
            response_data.append({
                "student_id": student.id,
                "student_name": f"{user.first_name} {user.last_name}",
                "student_code": student.student_id,
                "has_report": bool(report),
                "report_id": report.id if report else None
            })

        return Response(response_data)