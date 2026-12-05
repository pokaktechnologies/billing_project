from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Sum
from django.utils.timezone import now
from rest_framework import serializers

from accounts.models import StaffProfile, SalesPerson
from internship.models.payments import StudentCourseEnrollment
from internship.models import Batch, Center, Course, Student, TaskSubmission, AssignedStaffCourse, CoursePayment, TaskAssignment, Faculty, InstallmentItem, StudentInstallmentItem, CounsellorHRSubmission, InternshipApplication
from internship.serializers.internship_admin import InstallmentPlanSerializer
from internship.utils import (
    get_installment_due_date_for_staff,
    get_next_unpaid_installment_item,
    get_filtered_students,
)


# report based on task
class TaskReportSerializer(serializers.ModelSerializer):
    student_id = serializers.IntegerField(source="student.id", read_only=True)
    task_id = serializers.IntegerField(source="task.id")
    task_title = serializers.CharField(source="task.title")
    description = serializers.CharField(source="task.description")
    assigned_to = serializers.SerializerMethodField()
    course = serializers.CharField(source="task.course.title")
    batch = serializers.SerializerMethodField()
    assigned_date = serializers.DateTimeField(source="assigned_at")
    due_date = serializers.DateField(source="task.due_date")
    status = serializers.CharField()

    class Meta:
        model = TaskAssignment

        fields = [
            "student_id",
            "task_id",
            "task_title",
            "description",
            "assigned_to",
            "course",
            "batch",
            "assigned_date",
            "due_date",
            "status",
        ]

    def get_assigned_to(self, obj):
        if not obj.student:
            return None
        
        return obj.student.get_full_name()
    
    def get_batch(self, obj):

        if not obj.student:
            return None

        enrollment = obj.student.enrollments.first()

        if enrollment and enrollment.batch:
            return enrollment.batch.batch_number

        return None


    def get_course(self, obj):

        if not obj.student:
            return None

        enrollment = obj.student.enrollments.first()

        if enrollment and enrollment.course:
            return enrollment.course.title

        return None



# report based on per intern task performance
class InternTaskPerformanceReportSerializer(serializers.ModelSerializer):
    intern_id = serializers.IntegerField(source="staff.id")
    intern_name = serializers.SerializerMethodField()
    course = serializers.CharField(source="course.title")
    total_tasks = serializers.SerializerMethodField()
    completed = serializers.SerializerMethodField()
    pending = serializers.SerializerMethodField()
    avg_score = serializers.SerializerMethodField()
    completion_rate = serializers.SerializerMethodField()
    feedback = serializers.SerializerMethodField()

    class Meta:
        model = AssignedStaffCourse

        fields = [
            "intern_id",
            "intern_name",
            "course",
            "total_tasks",
            "completed",
            "pending",
            "avg_score",
            "completion_rate",
            "feedback",
        ]

    def get_intern_name(self, obj):

        return f"{obj.staff.user.first_name} {obj.staff.user.last_name}"

    def get_assignments(self, obj):

        return TaskAssignment.objects.filter(
            staff=obj.staff,
            task__course=obj.course
        )

    def get_total_tasks(self, obj):

        return self.get_assignments(obj).count()

    def get_completed(self, obj):

        return self.get_assignments(obj).filter(status="completed").count()

    def get_pending(self, obj):
        return self.get_assignments(obj).filter(
            status__in=["pending", "submitted", "revision_required"]
        ).count()

    def get_completion_rate(self, obj):
        total = self.get_total_tasks(obj)
        completed = self.get_completed(obj)

        if total == 0:
            return 0
        return round((completed / total) * 100, 2)

    # Placeholder logic (until you implement scoring system)
    def get_avg_score(self, obj):
        return self.get_completion_rate(obj)

    def get_feedback(self, obj):
        rate = self.get_completion_rate(obj)

        if rate >= 90:
            return "Outstanding"
        elif rate >= 80:
            return "Excellent"
        elif rate >= 70:
            return "Very Good"
        elif rate >= 60:
            return "Good"
        else:
            return "Needs Improvement"


# reports based on task submission reports
class TaskSubmissionReportSerializer(serializers.ModelSerializer):

    student_id = serializers.IntegerField(
        source="assignment.student.id",
        read_only=True
    )

    task_title = serializers.CharField(
        source="assignment.task.title",
        read_only=True
    )

    student_name = serializers.SerializerMethodField()

    course = serializers.SerializerMethodField()

    batch = serializers.SerializerMethodField()

    submission_date = serializers.DateTimeField(
        source="submitted_at",
        read_only=True
    )

    due_date = serializers.DateField(
        source="assignment.task.due_date",
        read_only=True
    )

    status = serializers.CharField(
        source="assignment.status",
        read_only=True
    )

    feedback = serializers.CharField(
        source="instructor_feedback",
        read_only=True
    )

    review_date = serializers.DateTimeField(
        source="reviewed_at",
        read_only=True
    )

    class Meta:
        model = TaskSubmission

        fields = [
            "student_id",
            "student_name",
            "task_title",
            "course",
            "batch",
            "submission_date",
            "due_date",
            "status",
            "feedback",
            "review_date",
        ]

    def get_student_name(self, obj):

        if not obj.assignment.student:
            return None

        return obj.assignment.student.get_full_name()

    def get_course(self, obj):

        student = obj.assignment.student

        if not student:
            return None

        enrollment = student.enrollments.first()

        if enrollment and enrollment.course:
            return enrollment.course.title

        return None

    def get_batch(self, obj):

        student = obj.assignment.student

        if not student:
            return None

        enrollment = student.enrollments.first()

        if enrollment and enrollment.batch:
            return enrollment.batch.batch_number

        return None


# report based on intern payment details
class InternPaymentSummaryReportSerializer(serializers.ModelSerializer):
    intern_id = serializers.IntegerField(source="staff.id", read_only=True)
    intern_name = serializers.SerializerMethodField()
    course_id = serializers.IntegerField(source="course.id")
    course_title = serializers.CharField(source="course.title")
    total_fee = serializers.DecimalField(source="course.total_fee", max_digits=10, decimal_places=2)
    paid_amount = serializers.SerializerMethodField()
    pending_amount = serializers.SerializerMethodField()
    payment_status = serializers.SerializerMethodField()
    next_due_date = serializers.SerializerMethodField()
    overdue_days = serializers.SerializerMethodField()

    class Meta:
        model = AssignedStaffCourse
        fields = [
            "intern_id",
            "intern_name",
            "course_id",
            "course_title",
            "total_fee",
            "paid_amount",
            "pending_amount",
            "payment_status",
            "next_due_date",
            "overdue_days",
        ]
    def get_intern_name(self, obj):

        return f"{obj.staff.user.first_name} {obj.staff.user.last_name}"

    def get_paid_amount(self, obj):

        total = CoursePayment.objects.filter(
            student__profile=obj.staff,
            installments__enrollment__course=obj.course
        ).aggregate(
            total=Sum("amount_paid")
        )["total"]

        return total or 0

    def get_pending_amount(self, obj):

        paid = self.get_paid_amount(obj)

        return obj.course.total_fee - paid

    def get_payment_status(self, obj):

        pending = self.get_pending_amount(obj)

        if pending <= 0:
            return "Fully Paid"

        next_due = self.get_next_due_date(obj)

        if next_due and next_due < now().date():
            return "Overdue"

        return "Pending"

    def get_next_due_date(self, obj):
        unpaid_installment = get_next_unpaid_installment_item(
            obj.staff,
            obj.course,
        )
        return get_installment_due_date_for_staff(
            obj.staff,
            unpaid_installment,
        )

    def get_overdue_days(self, obj):

        next_due = self.get_next_due_date(obj)

        if not next_due:
            return 0
        today = now().date()
        if today <= next_due:
            return 0
        return (today - next_due).days


# reports based on intern full summary
class InternSummaryReportSerializer(serializers.ModelSerializer):
    intern_id = serializers.IntegerField(source="staff.id")
    intern_name = serializers.SerializerMethodField()
    course_id = serializers.IntegerField(source="course.id")
    course_title = serializers.CharField(source="course.title")
    total_tasks = serializers.SerializerMethodField()
    completed_tasks = serializers.SerializerMethodField()
    progress = serializers.SerializerMethodField()
    payment_status = serializers.SerializerMethodField()
    overall_grade = serializers.SerializerMethodField()

    class Meta:
        model = AssignedStaffCourse
        fields = [
            "intern_id",
            "intern_name",
            "course_id",
            "course_title",
            "total_tasks",
            "completed_tasks",
            "progress",
            "payment_status",
            "overall_grade",
        ]

    def get_intern_name(self, obj):

        return f"{obj.staff.user.first_name} {obj.staff.user.last_name}"

    def get_total_tasks(self, obj):

        return TaskAssignment.objects.filter(
            staff=obj.staff,
            task__course=obj.course
        ).count()

    def get_completed_tasks(self, obj):

        return TaskAssignment.objects.filter(
            staff=obj.staff,
            task__course=obj.course,
            status="completed"
        ).count()

    def get_progress(self, obj):

        total = self.get_total_tasks(obj)

        if total == 0:
            return 0

        completed = self.get_completed_tasks(obj)

        return round((completed / total) * 100, 2)

    def get_payment_status(self, obj):

        total_fee = obj.course.total_fee

        paid = CoursePayment.objects.filter(
            student__profile=obj.staff,
            installments__enrollment__course=obj.course
        ).aggregate(
            total=Sum("amount_paid")
        )["total"] or 0

        if paid >= total_fee:
            return "Fully Paid"

        return "Pending"

    def get_overall_grade(self, obj):

        progress = self.get_progress(obj)

        if progress >= 90:
            return "A+"

        elif progress >= 80:
            return "A"

        elif progress >= 70:
            return "B+"

        elif progress >= 60:
            return "B"

        elif progress >= 50:
            return "C"

        else:
            return "Fail"


# report based enrollment
class EnrollmentReportSerializer(serializers.ModelSerializer):

    student_id = serializers.IntegerField(source="staff.id", read_only=True)
    student_name = serializers.SerializerMethodField()
    email = serializers.CharField(source="staff.user.email", read_only=True)
    phone = serializers.CharField(source="staff.phone_number", read_only=True)
    status = serializers.SerializerMethodField()
    course = serializers.CharField(source="course.title", read_only=True)
    enrollment_date = serializers.DateField(source="assigned_date", read_only=True)

    class Meta:

        model = AssignedStaffCourse
        fields = [
            "student_id",
            "student_name",
            "email",
            "phone",
            "status",
            "course",
            "enrollment_date",
        ]

    def get_student_name(self, obj):

        user = obj.staff.user

        return f"{user.first_name} {user.last_name}"

    def get_status(self, obj):

        job_detail = getattr(obj.staff, "job_detail", None)

        if job_detail:
            return job_detail.status
        return "Unknown"



class StudentInSerializer(serializers.ModelSerializer):
    name = serializers.SerializerMethodField()
    email = serializers.SerializerMethodField()
    course = serializers.SerializerMethodField()
    batch = serializers.SerializerMethodField()

    class Meta:
        model = Student
        fields = ["id", "student_id", "name", "email", "course", "batch", "status"]

    def get_name(self, obj):
        return obj.get_full_name()

    def get_email(self, obj):
        return obj.profile.user.email

    def _get_enrollment(self, obj):
        if not hasattr(obj, '_cached_enrollment'):
            obj._cached_enrollment = obj.enrollments.select_related(
                "course", "batch"
            ).first()
        return obj._cached_enrollment

    def get_course(self, obj):
        enrollment = self._get_enrollment(obj)
        return enrollment.course.title if enrollment and enrollment.course else None

    def get_batch(self, obj):
        enrollment = self._get_enrollment(obj)
        return enrollment.batch.batch_number if enrollment and enrollment.batch else None


class FacultyInSerializer(serializers.ModelSerializer):
    name = serializers.SerializerMethodField()
    departments = serializers.SerializerMethodField()
    department_names = serializers.SerializerMethodField()
    department_details = serializers.SerializerMethodField()

    class Meta:
        model = Faculty
        fields = [
            "id",
            "name",
            "departments",
            "department_names",
            "department_details",
            "is_active",
        ]

    def get_name(self, obj):
        return obj.get_full_name()

    def get_departments(self, obj):
        return [department.id for department in obj.departments.all()]

    def get_department_names(self, obj):
        return [department.name for department in obj.departments.all()]

    def get_department_details(self, obj):
        return [
            {
                "id": department.id,
                "name": department.name,
            }
            for department in obj.departments.all()
        ]


class CourseInSerializer(serializers.ModelSerializer):
    class Meta:
        model = Course
        fields = ["id", "title", "total_fee", "is_active"]


# ── Center Serializers ────────────────────────────────────────

class CenterReportsSerializer(serializers.ModelSerializer):
    total_students = serializers.IntegerField(read_only=True)
    active_students = serializers.IntegerField(read_only=True)
    completed_students = serializers.IntegerField(read_only=True)
    inactive_students = serializers.IntegerField(read_only=True)
    online_students = serializers.IntegerField(read_only=True)
    offline_students = serializers.IntegerField(read_only=True)
    recorded_students = serializers.IntegerField(read_only=True)
    learning_type_counts = serializers.SerializerMethodField()
    total_courses = serializers.IntegerField(read_only=True)
    faculties = serializers.IntegerField(read_only=True)

    class Meta:
        model = Center
        fields = [
            "id", "name", "country_name", "state_name", "address",
            "total_students", "active_students", "completed_students", "inactive_students",
            "online_students", "offline_students", "recorded_students", "learning_type_counts",
            "total_courses", "faculties",
        ]

    def get_learning_type_counts(self, obj):
        return {
            "online": getattr(obj, "online_students", 0) or 0,
            "offline": getattr(obj, "offline_students", 0) or 0,
            "recorded": getattr(obj, "recorded_students", 0) or 0,
        }


class CenterDetailReportSerializer(serializers.ModelSerializer):

    active_students = serializers.SerializerMethodField()
    inactive_students = serializers.SerializerMethodField()
    completed_students = serializers.SerializerMethodField()
    learning_type_counts = serializers.SerializerMethodField()
    courses = serializers.SerializerMethodField()
    faculties = serializers.SerializerMethodField()

    class Meta:
        model = Center
        fields = [
            "id",
            "name",
            "country_name",
            "state_name",
            "address",
            "learning_type_counts",
            "active_students",
            "inactive_students",
            "completed_students",
            "courses",
            "faculties",
        ]

    def get_learning_type_counts(self, obj):
        params = self.context.get("request").query_params if self.context.get("request") else {}
        students = get_filtered_students(params, center=obj)
        enrollments = StudentCourseEnrollment.objects.filter(student__in=students)
        lt = (params.get("learning_type") or "").strip().lower()
        if lt:
            if lt in ("unassigned", "null"):
                enrollments = enrollments.filter(learning_type__isnull=True)
            else:
                enrollments = enrollments.filter(learning_type=lt)
        return {
            "online": enrollments.filter(learning_type="online").values("student_id").distinct().count(),
            "offline": enrollments.filter(learning_type="offline").values("student_id").distinct().count(),
            "recorded": enrollments.filter(learning_type="recorded").values("student_id").distinct().count(),
        }

    def get_students(self, obj, student_status):

        params = self.context.get("request").query_params if self.context.get("request") else {}

        students = get_filtered_students(
            params,
            center=obj
        )

        if student_status:
            students = students.filter(status=student_status)

        return CenterReportStudentSerializer(
            students,
            many=True
        ).data

    def get_active_students(self, obj):
        return self.get_students(obj, "active")

    def get_inactive_students(self, obj):
        return self.get_students(obj, "inactive")

    def get_completed_students(self, obj):
        return self.get_students(obj, "completed")

    def get_courses(self, obj):

        students = get_filtered_students(
            self.context.get("request").query_params if self.context.get("request") else {},
            center=obj
        )

        course_ids = StudentCourseEnrollment.objects.filter(
            student__in=students
        ).values_list("course_id", flat=True).distinct()

        courses = Course.objects.filter(
            id__in=course_ids
        )

        return CourseInSerializer(
            courses,
            many=True
        ).data

    def get_faculties(self, obj):

        students = get_filtered_students(
            self.context.get("request").query_params if self.context.get("request") else {},
            center=obj
        )

        faculty_ids = StudentCourseEnrollment.objects.filter(
            student__in=students,
            batch__isnull=False
        ).values_list(
            "batch__faculties__id",
            flat=True
        ).distinct()

        faculties = Faculty.objects.filter(
            id__in=faculty_ids
        ).distinct().select_related(
            "user__user"
        ).prefetch_related(
            "departments"
        )

        return FacultyInSerializer(
            faculties,
            many=True
        ).data


# ── Batch Serializers ─────────────────────────────────────────

class BatchReportSerializer(serializers.ModelSerializer):
    course_name = serializers.CharField(source="course.title", read_only=True)
    student_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = Batch
        fields = [
            "id", "batch_number", "description", "course", "course_name",
            "start_date", "end_date", "is_active", "created_at", "student_count",
        ]


class BatchDetailReportSerializer(serializers.ModelSerializer):
    course_name = serializers.CharField(source="course.title", read_only=True)
    students = serializers.SerializerMethodField()

    class Meta:
        model = Batch
        fields = [
            "id", "batch_number", "description", "course", "course_name",
            "start_date", "end_date", "is_active", "created_at", "students",
        ]

    def get_students(self, obj):
        students = Student.objects.filter(
            enrollments__batch=obj
        ).select_related("profile__user").prefetch_related(
            "enrollments__course"
        ).distinct()
        return StudentInSerializer(students, many=True).data  


# ── Course Serializers ────────────────────────────────────────

class CourseReportSerializer(serializers.ModelSerializer):
    department = serializers.CharField(source="department.name", default=None)
    total_students = serializers.IntegerField(read_only=True)
    active_students = serializers.IntegerField(read_only=True)
    inactive_students = serializers.IntegerField(read_only=True)
    completed_students = serializers.IntegerField(read_only=True)
    total_batches = serializers.IntegerField(read_only=True)
    active_batches = serializers.IntegerField(read_only=True)
    total_faculties = serializers.IntegerField(read_only=True)

    class Meta:
        model = Course
        fields = [
            "id", "title", "description", "department", "total_fee",
            "is_active", "created_at", "total_students", "active_students",
            "inactive_students", "completed_students", "total_batches", "active_batches", "total_faculties",
        ]


class CourseDetailReportSerializer(serializers.ModelSerializer):
    department = serializers.CharField(source="department.name", default=None)
    batches = serializers.SerializerMethodField()
    students = serializers.SerializerMethodField()
    faculties = serializers.SerializerMethodField()

    class Meta:
        model = Course
        fields = [
            "id", "title", "description", "department", "total_fee",
            "is_active", "created_at", "batches", "students", "faculties",
        ]

    def get_batches(self, obj):
        return obj.batches.values(
            "id", "batch_number", "start_date", "end_date", "is_active"
        )

    def get_students(self, obj):
        students = Student.objects.filter(
            enrollments__course=obj
        ).select_related("profile__user").distinct()
        return StudentInSerializer(students, many=True).data

    def get_faculties(self, obj):
        faculties = obj.faculties.select_related("user__user").prefetch_related("departments").all()
        return FacultyInSerializer(faculties, many=True).data


# salesperson serilizer
class SalesPersonSerializer(serializers.ModelSerializer):
    full_name = serializers.SerializerMethodField()
    total_students = serializers.IntegerField(read_only=True)

    class Meta:
        model = SalesPerson
        fields = [
            "id",
            "full_name",
            "email",
            "phone",
            "designation",
            "total_students"
        ]

    def get_full_name(self, obj):
        return obj.get_full_name()

    

from django.utils.timezone import now

class FacultyReportSerializer(serializers.ModelSerializer):
    name = serializers.SerializerMethodField()
    departments = serializers.SerializerMethodField()
    department_names = serializers.SerializerMethodField()
    department_details = serializers.SerializerMethodField()
    total_students = serializers.IntegerField(read_only=True)
    active_students = serializers.IntegerField(read_only=True)
    completed_students = serializers.IntegerField(read_only=True)
    total_batches = serializers.IntegerField(read_only=True)
    total_courses = serializers.IntegerField(read_only=True)

    class Meta:
        model = Faculty
        fields = [
            "id", "name", "departments", "department_names", "department_details", "is_active",
            "total_courses", "total_batches",
            "total_students", "active_students", "completed_students",
        ]

    def get_name(self, obj):
        return obj.get_full_name()

    def get_departments(self, obj):
        return [department.id for department in obj.departments.all()]

    def get_department_names(self, obj):
        return [department.name for department in obj.departments.all()]

    def get_department_details(self, obj):
        return [
            {
                "id": department.id,
                "name": department.name,
            }
            for department in obj.departments.all()
        ]


class FacultyDetailReportSerializer(serializers.ModelSerializer):
    name = serializers.SerializerMethodField()
    departments = serializers.SerializerMethodField()
    department_names = serializers.SerializerMethodField()
    department_details = serializers.SerializerMethodField()
    courses = serializers.SerializerMethodField()
    batches = serializers.SerializerMethodField()
    active_students = serializers.SerializerMethodField()
    completed_students = serializers.SerializerMethodField()

    class Meta:
        model = Faculty
        fields = [
            "id", "name", "departments", "department_names", "department_details", "is_active",
            "courses", "batches",
            "active_students", "completed_students",
        ]

    def get_name(self, obj):
        return obj.get_full_name()

    def get_departments(self, obj):
        return [department.id for department in obj.departments.all()]

    def get_department_names(self, obj):
        return [department.name for department in obj.departments.all()]

    def get_department_details(self, obj):
        return [
            {
                "id": department.id,
                "name": department.name,
            }
            for department in obj.departments.all()
        ]

    def get_courses(self, obj):
        return obj.courses.values("id", "title", "total_fee", "is_active")

    def get_batches(self, obj):
        return obj.batches.select_related("course").values(
            "id", "batch_number", "course__title", "start_date", "end_date", "is_active"
        )

    def get_active_students(self, obj):
        students = Student.objects.filter(
            enrollments__batch__faculties=obj,
            enrollments__batch__end_date__gte=now().date(),
            status='active'
        ).select_related("profile__user").prefetch_related(
            "enrollments__course", "enrollments__batch"
        ).distinct()
        return StudentInSerializer(students, many=True).data

    def get_completed_students(self, obj):
        students = Student.objects.filter(
            enrollments__batch__faculties=obj,
            enrollments__batch__end_date__lt=now().date(),
            status='completed'
        ).select_related("profile__user").prefetch_related(
            "enrollments__course", "enrollments__batch"
        ).distinct()
        return StudentInSerializer(students, many=True).data




class InstallmentItemReportSerializer(serializers.ModelSerializer):
    paid_amount = serializers.SerializerMethodField()
    balance = serializers.SerializerMethodField()
    is_paid = serializers.SerializerMethodField()

    class Meta:
        model = StudentInstallmentItem
        fields = [
            "id",
            "installment_number",
            "amount",
            "due_days",
            "paid_amount",
            "balance",
            "is_paid",
        ]

    def get_paid_amount(self, obj):
        student = self.context.get("student")
        if not student:
            return "0.00"

        payments = [p for p in obj.course_payments.all() if p.student_id == student.id]
        total = sum(p.amount_paid for p in payments)
        return f"{total:.2f}"

    def get_balance(self, obj):
        balance = obj.amount - Decimal(self.get_paid_amount(obj))
        return f"{balance:.2f}"

    def get_is_paid(self, obj):
        return Decimal(self.get_paid_amount(obj)) >= obj.amount


from ..utils import (
    get_student_enrollments,
    get_next_unpaid_installment_item,
    get_filtered_students,
    get_installment_due_date_for_staff,
)

class RegistrationReportSerializer(serializers.ModelSerializer):
    student_name = serializers.SerializerMethodField()
    place = serializers.SerializerMethodField()
    counsellor = serializers.SerializerMethodField()
    course = serializers.SerializerMethodField()
    center = serializers.CharField(source="center.name", default=None)
    duration = serializers.SerializerMethodField()
    course_fee = serializers.SerializerMethodField()
    paid_amount = serializers.SerializerMethodField()
    balance = serializers.SerializerMethodField()
    installments = serializers.SerializerMethodField()
    batch_end_date = serializers.SerializerMethodField()
    next_due_installment = serializers.SerializerMethodField()
    faculties = serializers.SerializerMethodField()
    certificate_received = serializers.SerializerMethodField()
    phone_number = serializers.CharField(source="profile.phone_number", default=None)
    discount_amount = serializers.SerializerMethodField()
    discounted_fee = serializers.SerializerMethodField()
    registration_date = serializers.SerializerMethodField()

    class Meta:
        model = Student
        fields = [
            "id",
            "student_id",
            "student_name",
            "place",
            "counsellor",
            "course",
            "start_date",
            "center",
            "duration",
            "course_fee",
            "paid_amount",
            "balance",
            "batch_end_date",
            "next_due_installment",
            "installments",
            "faculties",
            "certificate_received",
            "phone_number",
            "discount_amount",
            "discounted_fee",
            "registration_date",
        ]

    def _get_enrollment(self, obj):
        if not hasattr(obj, '_cached_enrollment'):
            enrollments = list(obj.enrollments.all())
            obj._cached_enrollment = enrollments[0] if enrollments else None
        return obj._cached_enrollment
    
    def get_registration_date(self, obj):
        enrollment = self._get_enrollment(obj)

        if not enrollment or not enrollment.enrollment_date:
            return None

        return enrollment.enrollment_date.strftime("%Y-%m-%d")

    def get_student_name(self, obj):
        return obj.get_full_name()
    def get_discount_amount(self, obj):
        enrollment = self._get_enrollment(obj)

        if not enrollment:
            return "0.00"

        return f"{Decimal(str(enrollment.discount_amount or 0)):.2f}"


    def _course_fee_decimal(self, enrollment):
        if not enrollment:
            return Decimal("0.00")
        if enrollment.course_fee is not None:
            return Decimal(str(enrollment.course_fee))
        if enrollment.course and getattr(enrollment.course, "total_fee", None) is not None:
            return Decimal(str(enrollment.course.total_fee))
        return Decimal("0.00")

    def _slot_amount_decimal(self, obj, enrollment):
        if obj.slot_amount is not None:
            return Decimal(str(obj.slot_amount))
        if enrollment and enrollment.application and enrollment.application.slot_amount is not None:
            return Decimal(str(enrollment.application.slot_amount))
        return Decimal("0.00")

    def get_discounted_fee(self, obj):
        enrollment = self._get_enrollment(obj)
        if not enrollment:
            return None

        course_fee = self._course_fee_decimal(enrollment)
        slot_amount = self._slot_amount_decimal(obj, enrollment)
        discount_amount = Decimal(str(enrollment.discount_amount or 0))

        discounted_fee = max(Decimal("0.00"), course_fee - slot_amount - discount_amount)
        return f"{discounted_fee:.2f}"
    
    def get_place(self, obj):
        return obj.center.address if obj.center else None

    def get_counsellor(self, obj):
        if obj.councellor:
            return {
                "id": obj.councellor.id,
                "name": obj.councellor.get_full_name()
            }
        return None

    def get_course(self, obj):
        enrollment = self._get_enrollment(obj)
        return enrollment.course.title if enrollment and enrollment.course else None

    def get_duration(self, obj):
        enrollment = self._get_enrollment(obj)
        if enrollment and enrollment.batch:
            delta = enrollment.batch.end_date - enrollment.batch.start_date
            return delta.days
        return None

    def get_course_fee(self, obj):
        enrollment = self._get_enrollment(obj)
        if not enrollment:
            return None
        return float(self._course_fee_decimal(enrollment))

    def get_paid_amount(self, obj):
        enrollment = self._get_enrollment(obj)
        if not enrollment:
            return "0.00"
        payments = [p for p in obj.course_payments.all() if p.enrollment_id == enrollment.id]
        total = sum((p.amount_paid for p in payments), Decimal("0.00"))
        return f"{total:.2f}"

    def get_balance(self, obj):
        enrollment = self._get_enrollment(obj)
        if not enrollment:
            return None

        discounted_fee = Decimal(self.get_discounted_fee(obj))
        paid = Decimal(self.get_paid_amount(obj))
        balance = max(Decimal("0.00"), discounted_fee - paid)
        return f"{balance:.2f}"

    def get_batch_end_date(self, obj):
        enrollment = self._get_enrollment(obj)
        return enrollment.batch.end_date if enrollment and enrollment.batch else None

    def get_next_due_installment(self, obj):
        enrollment = self._get_enrollment(obj)
        if not enrollment:
            return None
        
        items = list(enrollment.student_installment_items.all())
        next_item = None
        for item in items:
            payments = [p for p in item.course_payments.all() if p.student_id == obj.id]
            paid = sum(p.amount_paid for p in payments)
            if paid < item.amount:
                next_item = item
                break
        
        if not next_item:
            return None
            
        due_date = None
        if enrollment.enrollment_date:
            due_date = enrollment.enrollment_date + timedelta(days=next_item.due_days)
            
        return {
            "installment_number": next_item.installment_number,
            "amount": f"{next_item.amount:.2f}",
            "due_date": due_date,
        }

    def get_installments(self, obj):
        enrollment = self._get_enrollment(obj)
        if not enrollment:
            return []
        items = enrollment.student_installment_items.all()
        return InstallmentItemReportSerializer(
            items,
            many=True,
            context={"student": obj},
        ).data

    def get_faculties(self, obj):
        enrollment = self._get_enrollment(obj)
        if not enrollment or not enrollment.batch:
            return []
        faculties = enrollment.batch.faculties.all()
        return [
            {
                "id": faculty.id,
                "name": faculty.get_full_name()
            }
            for faculty in faculties
        ]

    def get_certificate_received(self, obj):
        certified_ids = self.context.get("certified_profile_ids")
        if certified_ids is not None:
            return obj.profile_id in certified_ids
        from certificates.models import CertificateRecord
        return CertificateRecord.objects.filter(user_id=obj.profile_id).exists()


# ── Counsellor Conversion Report ─────────────────────────────

class CounsellorConversionStudentSerializer(serializers.ModelSerializer):
    record_type = serializers.CharField(default="admission", read_only=True)
    name = serializers.SerializerMethodField()
    email = serializers.SerializerMethodField()
    phone = serializers.SerializerMethodField()
    course = serializers.SerializerMethodField()
    payment = serializers.SerializerMethodField()
    first_payment = serializers.SerializerMethodField()  # Kept for backward compatibility

    class Meta:
        model = Student
        fields = [
            "id",
            "record_type",
            "student_id",
            "name",
            "email",
            "phone",
            "course",
            "created_at",
            "payment",
            "first_payment",
        ]

    def get_name(self, obj):
        return obj.get_full_name()

    def get_email(self, obj):
        if obj.profile and obj.profile.user:
            return obj.profile.user.email
        return None

    def get_phone(self, obj):
        if obj.profile:
            return obj.profile.phone_number
        return None

    def _get_enrollment(self, obj):
        if not hasattr(obj, "_cached_enrollment"):
            enrollments = list(obj.enrollments.all())
            obj._cached_enrollment = enrollments[0] if enrollments else None
        return obj._cached_enrollment

    def get_course(self, obj):
        enrollment = self._get_enrollment(obj)
        return enrollment.course.title if enrollment and enrollment.course else None

    def _get_first_payment_obj(self, obj):
        payments = list(obj.course_payments.all())
        if not payments:
            return None
        return min(payments, key=lambda p: p.payment_date)

    def get_first_payment(self, obj):
        first = self._get_first_payment_obj(obj)
        if not first:
            return None
        return {
            "amount": f"{first.amount_paid:.2f}",
            "payment_method": first.payment_method,
            "payment_date": str(first.payment_date),
            "payment_type": first.payment_type,
        }

    def get_payment(self, obj):
        first = self._get_first_payment_obj(obj)
        if not first:
            return None
        return {
            "payment_label": "First Payment",
            "amount": f"{first.amount_paid:.2f}",
            "payment_method": first.payment_method,
            "payment_date": str(first.payment_date),
            "payment_type": first.payment_type,
        }


class CounsellorRegistrationApplicationSerializer(serializers.ModelSerializer):
    record_type = serializers.CharField(default="registration", read_only=True)
    student_id = serializers.SerializerMethodField()
    name = serializers.SerializerMethodField()
    phone = serializers.CharField(source="primary_phone", read_only=True)
    course = serializers.SerializerMethodField()
    payment = serializers.SerializerMethodField()
    first_payment = serializers.SerializerMethodField()  # Kept for compatibility

    class Meta:
        model = InternshipApplication
        fields = [
            "id",
            "record_type",
            "student_id",
            "name",
            "email",
            "phone",
            "course",
            "created_at",
            "payment",
            "first_payment",
        ]

    def get_student_id(self, obj):
        return None

    def get_name(self, obj):
        return f"{obj.first_name} {obj.last_name}".strip()

    def get_course(self, obj):
        return obj.course.title if obj.course else (obj.course_name or None)

    def get_payment(self, obj):
        if obj.slot_amount is None:
            return None
        return {
            "payment_label": "Slot Booking Amount",
            "amount": f"{obj.slot_amount:.2f}",
            "payment_method": obj.slot_payment_method,
            "payment_date": str(obj.slot_payment_date) if obj.slot_payment_date else None,
            "payment_type": "slot_amount",
            "transaction_id": obj.slot_transaction_id,
        }

    def get_first_payment(self, obj):
        return self.get_payment(obj)



class CounsellorHRSubmissionSerializer(serializers.ModelSerializer):
    counsellor_name = serializers.CharField(source="counsellor.get_full_name", read_only=True)
    designation = serializers.CharField(source="counsellor.designation", read_only=True, allow_null=True)
    submitted_by_name = serializers.SerializerMethodField()
    reviewed_by_name = serializers.SerializerMethodField()
    summary = serializers.SerializerMethodField()

    class Meta:
        model = CounsellorHRSubmission
        fields = [
            "id",
            "counsellor",
            "counsellor_name",
            "designation",
            "start_date",
            "end_date",
            "period_label",
            "status",
            "submitted_by",
            "submitted_by_name",
            "submitted_at",
            "reviewed_by",
            "reviewed_by_name",
            "reviewed_at",
            "remarks",
            "summary",
        ]
        read_only_fields = [
            "id",
            "status",
            "submitted_by",
            "submitted_at",
            "reviewed_by",
            "reviewed_at",
        ]

    def get_submitted_by_name(self, obj):
        if obj.submitted_by:
            return f"{obj.submitted_by.first_name} {obj.submitted_by.last_name}".strip() or obj.submitted_by.username
        return None

    def get_reviewed_by_name(self, obj):
        if obj.reviewed_by:
            return f"{obj.reviewed_by.first_name} {obj.reviewed_by.last_name}".strip() or obj.reviewed_by.username
        return None

    def get_summary(self, obj):
        from datetime import datetime, time
        from django.utils.timezone import make_aware

        dt_start = make_aware(datetime.combine(obj.start_date, time.min))
        dt_end = make_aware(datetime.combine(obj.end_date, time.max))

        admissions_qs = Student.objects.filter(
            councellor=obj.counsellor,
            created_at__gte=dt_start,
            created_at__lte=dt_end,
        ).prefetch_related("course_payments")
        admissions_count = admissions_qs.count()

        registrations_qs = InternshipApplication.objects.filter(
            councellor=obj.counsellor,
            is_converted=False,
            created_at__gte=dt_start,
            created_at__lte=dt_end,
        )
        registrations_count = registrations_qs.count()

        total_payment = Decimal("0.00")
        for st in admissions_qs:
            payments = list(st.course_payments.all())
            if payments:
                sorted_payments = sorted(
                    payments,
                    key=lambda p: (p.payment_date or (p.created_at.date() if p.created_at else date.min))
                )
                first_pay = sorted_payments[0]
                pay_amt = getattr(first_pay, "amount_paid", None) or getattr(first_pay, "amount", None)
                if pay_amt:
                    total_payment += Decimal(str(pay_amt))

        for app in registrations_qs:
            if app.slot_amount:
                total_payment += Decimal(str(app.slot_amount))

        return {
            "total_records": admissions_count + registrations_count,
            "new_admissions_count": admissions_count,
            "new_registrations_count": registrations_count,
            "total_students": admissions_count,
            "total_payment_collected": f"{total_payment:.2f}",
        }


class CounsellorProceedToHRSerializer(serializers.Serializer):
    start_date = serializers.DateField(required=True)
    end_date = serializers.DateField(required=True)
    period_label = serializers.CharField(required=False, allow_blank=True, max_length=100)
    remarks = serializers.CharField(required=False, allow_blank=True)

    def validate(self, attrs):
        start_date = attrs.get("start_date")
        end_date = attrs.get("end_date")
        if start_date and end_date and start_date > end_date:
            raise serializers.ValidationError({"end_date": "end_date must be greater than or equal to start_date."})
        return attrs


# ── Breakdown Standalone Report Serializers (Pure Lists) ────────

class AdmissionsBreakdownSerializer(serializers.ModelSerializer):
    name = serializers.SerializerMethodField()
    email = serializers.SerializerMethodField()
    phone = serializers.SerializerMethodField()
    course = serializers.SerializerMethodField()
    counsellor = serializers.SerializerMethodField()
    admission_date = serializers.DateTimeField(source="created_at", read_only=True)
    payment = serializers.SerializerMethodField()

    class Meta:
        model = Student
        fields = [
            "id",
            "student_id",
            "name",
            "email",
            "phone",
            "course",
            "counsellor",
            "admission_date",
            "payment",
        ]

    def get_name(self, obj):
        return obj.get_full_name()

    def get_email(self, obj):
        if obj.profile and obj.profile.user:
            return obj.profile.user.email
        return None

    def get_phone(self, obj):
        if obj.profile:
            return obj.profile.phone_number
        return None

    def _get_enrollment(self, obj):
        if not hasattr(obj, "_cached_enrollment"):
            enrollments = list(obj.enrollments.all())
            obj._cached_enrollment = enrollments[0] if enrollments else None
        return obj._cached_enrollment

    def get_course(self, obj):
        enrollment = self._get_enrollment(obj)
        if enrollment and enrollment.course:
            return {
                "id": enrollment.course.id,
                "title": enrollment.course.title,
            }
        return None

    def get_counsellor(self, obj):
        if obj.councellor:
            return {
                "id": obj.councellor.id,
                "name": obj.councellor.get_full_name(),
            }
        return None

    def _get_first_payment(self, obj):
        payments = list(obj.course_payments.all())
        if not payments:
            return None
        return min(
            payments,
            key=lambda p: (p.payment_date or (p.created_at.date() if hasattr(p, "created_at") and p.created_at else date.min))
        )

    def get_payment(self, obj):
        first = self._get_first_payment(obj)
        if not first:
            return None
        amt = getattr(first, "amount_paid", None)
        if amt is None:
            amt = getattr(first, "amount", None)
        return {
            "amount": f"{amt:.2f}" if amt is not None else None,
            "payment_method": first.payment_method,
            "transaction_id": getattr(first, "transaction_id", None),
            "payment_date": str(first.payment_date) if first.payment_date else None,
            "payment_type": getattr(first, "payment_type", "installment"),
        }


class RegistrationsBreakdownSerializer(serializers.ModelSerializer):
    name = serializers.SerializerMethodField()
    phone = serializers.CharField(source="primary_phone", read_only=True)
    course = serializers.SerializerMethodField()
    counsellor = serializers.SerializerMethodField()
    registration_date = serializers.DateTimeField(source="created_at", read_only=True)
    slot_payment = serializers.SerializerMethodField()

    class Meta:
        model = InternshipApplication
        fields = [
            "id",
            "name",
            "email",
            "phone",
            "course",
            "counsellor",
            "registration_date",
            "slot_payment",
        ]

    def get_name(self, obj):
        return f"{obj.first_name} {obj.last_name}".strip()

    def get_course(self, obj):
        if obj.course:
            return {
                "id": obj.course.id,
                "title": obj.course.title,
            }
        elif obj.course_name:
            return {
                "id": None,
                "title": obj.course_name,
            }
        return None

    def get_counsellor(self, obj):
        if obj.councellor:
            return {
                "id": obj.councellor.id,
                "name": obj.councellor.get_full_name(),
            }
        return None

    def get_slot_payment(self, obj):
        if obj.slot_amount is None:
            return None
        return {
            "amount": f"{obj.slot_amount:.2f}",
            "payment_method": obj.slot_payment_method,
            "transaction_id": obj.slot_transaction_id,
            "payment_date": str(obj.slot_payment_date) if obj.slot_payment_date else None,
            "payment_type": "slot_amount",
        }


class PaymentsBreakdownSerializer(serializers.Serializer):
    id = serializers.CharField()
    payment_category = serializers.CharField()
    student_id = serializers.CharField(allow_null=True)
    payer_name = serializers.CharField()
    email = serializers.CharField(allow_null=True)
    phone = serializers.CharField(allow_null=True)
    course = serializers.SerializerMethodField()
    counsellor = serializers.SerializerMethodField()
    amount = serializers.CharField()
    payment_method = serializers.CharField(allow_null=True)
    transaction_id = serializers.CharField(allow_null=True)
    payment_date = serializers.CharField(allow_null=True)
    payment_type = serializers.CharField(allow_null=True)

    def get_course(self, obj):
        return obj.get("course")

    def get_counsellor(self, obj):
        return obj.get("counsellor")


class CenterReportStudentSerializer(serializers.ModelSerializer):
    name = serializers.SerializerMethodField()
    email = serializers.SerializerMethodField()
    center = serializers.CharField(source="center.name", read_only=True)
    course = serializers.SerializerMethodField()
    batch = serializers.SerializerMethodField()
    learning_type = serializers.SerializerMethodField()
    learning_type_display = serializers.SerializerMethodField()
    learning_mode = serializers.SerializerMethodField()
    registration_date = serializers.SerializerMethodField()
    course_start_date = serializers.SerializerMethodField()
    course_end_date = serializers.SerializerMethodField()

    class Meta:
        model = Student
        fields = [
            "id",
            "student_id",
            "name",
            "email",
            "center",
            "course",
            "batch",
            "learning_type",
            "learning_type_display",
            "learning_mode",
            "registration_date",
            "course_start_date",
            "course_end_date",
            "status",
        ]

    def get_name(self, obj):
        return obj.get_full_name()

    def get_email(self, obj):
        return obj.profile.user.email

    def get_enrollment(self, obj):
        enrollments = getattr(obj, "report_enrollments", [])
        return enrollments[0] if enrollments else None

    def get_course(self, obj):
        enrollment = self.get_enrollment(obj)
        return enrollment.course.title if enrollment else None

    def get_batch(self, obj):
        enrollment = self.get_enrollment(obj)
        return enrollment.batch.batch_number if enrollment and enrollment.batch else None

    def get_learning_type(self, obj):
        enrollment = self.get_enrollment(obj)
        return enrollment.learning_type if enrollment else None

    def get_learning_type_display(self, obj):
        enrollment = self.get_enrollment(obj)
        if enrollment and enrollment.learning_type:
            return enrollment.get_learning_type_display()
        return None

    def get_learning_mode(self, obj):
        enrollment = self.get_enrollment(obj)
        if enrollment and enrollment.learning_type:
            return enrollment.learning_type
        if enrollment and enrollment.application:
            return enrollment.application.course_type
        return None

    def get_registration_date(self, obj):
        if obj.created_at:
            return obj.created_at.date()
        enrollment = self.get_enrollment(obj)
        return enrollment.enrollment_date if enrollment else None

    def get_course_start_date(self, obj):
        enrollment = self.get_enrollment(obj)
        if enrollment and enrollment.batch:
            return enrollment.batch.start_date
        return obj.start_date

    def get_course_end_date(self, obj):
        enrollment = self.get_enrollment(obj)
        return enrollment.batch.end_date if enrollment and enrollment.batch else None
