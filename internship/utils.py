from datetime import datetime, timedelta

from django.db.models import Count, OuterRef, Prefetch, Q, Subquery, Sum


from django.db.models import IntegerField
from django.db.models.functions import Cast, Right

from accounts.services.receipt_service import StudentReceiptService
from internship.models import TestQuestion

def generate_batch_number(model, field_name: str, prefix: str, length: int, use_lock=False):
    year_short = str(datetime.now().year)[-2:]
    start = 1

    queryset = model.objects.filter(
        **{f"{field_name}__startswith": prefix}
    )

    if use_lock:
        queryset = queryset.select_for_update()  # annotate-ന് മുമ്പ്

    latest = queryset.annotate(
        num_part=Cast(Right(field_name, length), output_field=IntegerField())
    ).order_by("-num_part").first()

    if latest:
        next_number = latest.num_part + 1
    else:
        next_number = start

    return f"{prefix}{year_short}{next_number:0{length}d}"

def generate_student_id(model, field_name: str, prefix: str, length: int):
    year = datetime.now().year

    latest = model.objects.select_for_update().filter(
        **{f"{field_name}__startswith": f"{prefix}{year}"}
    ).order_by(f"-{field_name}").first()

    if latest:
        latest_number_str = getattr(latest, field_name)[-length:]
        next_number = int(latest_number_str) + 1
    else:
        next_number = 1

    return f"{prefix}{year}{next_number:0{length}d}"

def get_clean_prefix(title):
    import re
    clean = re.sub(r'[^A-Za-z0-9 ]', '', title)
    words = clean.split()

    if len(words) > 1:
        return ''.join([w[0] for w in words]).upper()
    return clean[:3].upper()


def get_authenticated_student(user):
    if not user:
        return None

    staff_profile = getattr(user, "staff_profile", None)
    if not staff_profile:
        return None

    return getattr(staff_profile, "student_profile", None)


def get_payment_student(actor):
    from .models import Student

    if not actor:
        return None

    if isinstance(actor, Student):
        return actor

    student = get_authenticated_student(actor)
    if student:
        return student


    return getattr(actor, "student_profile", None)


def get_student_enrollments(student):
    from .models import StudentCourseEnrollment

    if not student:
        return StudentCourseEnrollment.objects.none()

    return (
        StudentCourseEnrollment.objects
        .filter(student=student)
        .select_related("course", "batch", "installment_plan")
    )


def get_student_course_ids(student):
    return get_student_enrollments(student).values_list("course_id", flat=True)


def get_student_courses_queryset(student):
    from .models import Course

    if not student:
        return Course.objects.none()

    return (
        Course.objects
        .filter(enrollments__student=student)
        .select_related("department", "tax_settings")
        .prefetch_related("installment_plans__items", "batches__faculties__user__user")
        .annotate(
            students_count=Count("enrollments__student", distinct=True),
            study_material_count=Count(
                "studymaterial",
                filter=Q(studymaterial__is_public=True),
                distinct=True,
            ),
        )
        .distinct()
        .order_by("-created_at")
    )


def get_student_task_assignments(student):
    from .models import TaskAssignment

    if not student:
        return TaskAssignment.objects.none()

    return (
        TaskAssignment.objects
        .filter(student=student)
        .order_by("-assigned_at")
        .select_related(
            "task",
            "task__course",
            "student",
            "student__profile__user",
            "staff",
            "staff__user",
        )
    )


def get_student_task_assignment(task, student):
    if not student or not task:
        return None

    prefetched_assignments = getattr(task, "student_assignments", None)
    if prefetched_assignments is not None:
        return prefetched_assignments[0] if prefetched_assignments else None

    return (
        get_student_task_assignments(student)
        .filter(task=task)
        .first()
    )


def get_student_tasks_queryset(student):
    from .models import Task, TaskAssignment

    if not student:
        return Task.objects.none()

    latest_assignment_subquery = (
        TaskAssignment.objects
        .filter(task=OuterRef("pk"), student=student)
        .order_by("-assigned_at")
    )

    return (
        Task.objects
        .filter(assignments__student=student)
        .select_related("course")
        .prefetch_related(
            "attachments",
            Prefetch(
                "assignments",
                queryset=get_student_task_assignments(student),
                to_attr="student_assignments",
            ),
        )
        .distinct()
        .annotate(
            latest_status=Subquery(
                latest_assignment_subquery.values("status")[:1]
            )
        )
    )


def get_student_submissions_queryset(student):
    from .models import TaskSubmission

    if not student:
        return TaskSubmission.objects.none()

    return (
        TaskSubmission.objects
        .filter(assignment__student=student)
        .select_related(
            "assignment",
            "assignment__task",
            "assignment__task__course",
            "assignment__student",
            "assignment__student__profile__user",
            "assignment__staff",
            "assignment__staff__user",
        )
        .prefetch_related("attachments", "assignment__task__attachments")
        .order_by("-submitted_at", "-id")
    )


def get_staff_course_enrollment(staff, course, installment_plan=None):
    student = get_payment_student(staff)
    if not student or not course:
        return None

    queryset = get_student_enrollments(student).filter(course=course)

    if installment_plan:
        matched = queryset.filter(installment_plan=installment_plan).first()
        if matched:
            return matched

    return queryset.first()


def get_staff_installment_plan(staff, course, preferred_plan=None):
    from .models import InstallmentPlan

    if preferred_plan and preferred_plan.course_id == getattr(course, "id", None):
        return preferred_plan

    enrollment = get_staff_course_enrollment(
        staff,
        course,
        installment_plan=preferred_plan,
    )
    if enrollment and enrollment.installment_plan_id:
        return enrollment.installment_plan

    student = get_payment_student(staff)
    if (
        student and
        student.course_id == getattr(course, "id", None) and
        student.payment_type_id
    ):
        return student.payment_type

    if preferred_plan and preferred_plan.course_id == getattr(course, "id", None):
        return preferred_plan

    active_plans = list(
        InstallmentPlan.objects.filter(
            course=course,
            is_active=True,
        ).order_by("total_installments", "id")[:2]
    )
    if len(active_plans) == 1:
        return active_plans[0]

    return None


def get_staff_course_start_date(staff, course, installment_plan=None):
    from .models import AssignedStaffCourse

    enrollment = get_staff_course_enrollment(
        staff,
        course,
        installment_plan=installment_plan,
    )
    if enrollment:
        return enrollment.enrollment_date

    student = get_payment_student(staff)
    profile = getattr(student, "profile", None) if student else None

    assignment = AssignedStaffCourse.objects.filter(
        staff=profile or staff,
        course=course,
    ).only("assigned_date").first()
    if assignment:
        return assignment.assigned_date

    if student and student.course_id == getattr(course, "id", None):
        return student.start_date

    return None


from decimal import Decimal
from django.db.models import Sum

def get_next_unpaid_installment_item(staff, course, preferred_plan=None):
    student = get_payment_student(staff)

    if not student or not course:
        return None

    from .models import StudentCourseEnrollment, StudentInstallmentItem

    enrollments = StudentCourseEnrollment.objects.filter(
        student=student,
        course=course,
    )

    # If using default installment, find that enrollment
    if preferred_plan:
        enrollments = enrollments.filter(
            installment_plan=preferred_plan
        )

    # Get the latest matching enrollment
    enrollment = enrollments.order_by("-id").first()

    if not enrollment:
        return None

    student_items = (
        StudentInstallmentItem.objects
        .filter(enrollment=enrollment)
        .order_by("installment_number")
    )

    for item in student_items:

        paid = (
            item.course_payments.aggregate(
                total=Sum("amount_paid")
            )["total"]
            or Decimal("0.00")
        )

        if paid < item.amount:
            return item

    return None

def get_installment_due_date_for_staff(staff, installment):
    if not installment:
        return None

    if hasattr(installment, 'enrollment'):
        course = installment.enrollment.course
        plan = installment.enrollment.installment_plan
    else:
        plan = getattr(installment, "plan", None)
        course = getattr(plan, "course", None) if plan else None

    if not course:
        return None

    start_date = get_staff_course_start_date(
        staff,
        course,
        installment_plan=plan,
    )
    if not start_date:
        return None

    return start_date + timedelta(days=installment.due_days)


# test part utils
# full mcq based aanel auto evaluation descriptive and mixed aaaneel manual setup
def is_attempt_fully_evaluated(attempt):

    manual_questions = TestQuestion.objects.filter(
        section__test=attempt.test,
        manual_evaluation=True
    )

    # no manual evaluation needed
    if not manual_questions.exists():
        return True

    for question in manual_questions:

        answer = attempt.answers.filter(
            question=question
        ).first()

        if not answer or answer.marks_awarded is None:
            return False

    return True


from django.db import transaction
from django.utils import timezone
from django.core.mail import EmailMultiAlternatives, send_mail
from django.conf import settings

from accounts.models import (
    CustomUser,
    StaffProfile,
)

from .models import InternshipApplication, Student, StudentCourseEnrollment
class StudentConversionService:

    @staticmethod
    @transaction.atomic
    def convert(
        *,
        application: InternshipApplication,
        email: str,
        password: str,
        center,
        start_date,
        councellor,
        status,
        # slot_amount=None,

        # ==========================================
        # Enrollment
        # ==========================================

        batch=None,
        payment_plan_type=None,
        installment_plan=None,
        custom_installments=None,
        advance_amount=0,
        payment_method=None,
        transaction_id=None,
        payment_date=None,
        discount_amount=0,
        discount_reason=None,
        receipt_data=None,
    ):
        

        # ---------------------------------------
        # Already converted
        # ---------------------------------------

        if application.is_converted:
            raise ValueError(
                "This application has already been converted."
            )

        # ---------------------------------------
        # Application must have a course
        # ---------------------------------------

        if not application.course:
            raise ValueError(
                "Cannot convert student because the application has no course."
            )

        course = application.course

        # ---------------------------------------
        # Email already exists
        # ---------------------------------------

        if CustomUser.objects.filter(email=email).exists():
            raise ValueError(
                "Email already exists."
            )

        # ---------------------------------------
        # Generate Student ID
        # ---------------------------------------

        student_id = generate_student_id(
            model=Student,
            field_name="student_id",
            prefix="ST",
            length=3,
        )

        # ---------------------------------------
        # Create User
        # ---------------------------------------

        user = CustomUser.objects.create_user(
            email=email,
            password=password,
            first_name=application.first_name,
            last_name=application.last_name,
            gender=application.gender,
        )

        # ---------------------------------------
        # Create Staff Profile
        # ---------------------------------------

        profile = StaffProfile.objects.create(
            user=user,
            phone_number=application.primary_phone,
            qualification=application.qualification,
            staff_email=email,
            profile_image=application.profile_image,
            date_of_birth=application.dob,
            address=application.address,
        )

        # ---------------------------------------
        # Create Student
        # ---------------------------------------

        student = Student.objects.create(
            profile=profile,
            student_id=student_id,
            center=center,
            start_date=start_date,
            status=status,
            councellor=application.councellor,
            slot_amount=application.slot_amount
        )

        # ==========================================
        # CREATE ENROLLMENT
        # ==========================================

        # enrollment_data = {
        #     "student": student,
        #     "course": course,
        #     "batch": batch if batch else None,

        #     "payment_plan_type": payment_plan_type,
        #     "installment_plan": (
        #         installment_plan
        #         if installment_plan
        #         else None
        #     ),

        #     "custom_installments": custom_installments,

        #     "advance_amount": advance_amount,
        #     "payment_method": payment_method,
        #     "transaction_id": transaction_id,
        #     "payment_date": payment_date,

        #     "discount_amount": discount_amount,
        #     "discount_reason": discount_reason,
        # }

        # ------------------------------------------
        # Validate batch belongs to application course
        # ------------------------------------------

        if batch and batch.course_id != course.id:
            raise ValueError(
                "Selected batch does not belong to the application course."
            )

        # ------------------------------------------
        # Validate installment plan belongs to course
        # ------------------------------------------

        if (
            payment_plan_type == "default_installment"
            and not installment_plan
        ):
            raise ValueError(
                "Installment plan is required."
            )

        if (
            installment_plan
            and installment_plan.course_id != course.id
        ):
            raise ValueError(
                "Selected installment plan does not belong to the application course."
            )

        # ------------------------------------------
        # Custom installment validation
        # ------------------------------------------

        if payment_plan_type == "custom_installment":

            if not custom_installments:
                raise ValueError(
                    "Number of installments is required."
                )

            if custom_installments > 24:
                raise ValueError(
                    "Maximum 24 installments are allowed."
                )

        # ------------------------------------------
        # Create Enrollment
        # ------------------------------------------

        # enrollment = StudentCourseEnrollment.objects.create(
        #     **enrollment_data,
        #     application=application,
        # )

        # ==========================================
        # RECEIPTS
        # ==========================================

        if receipt_data:

            StudentReceiptService.create_advance_receipt(
                enrollment=enrollment,
                receipt_data=receipt_data,
                user=user,
            )

            StudentReceiptService.create_slot_receipt(
                enrollment=enrollment,
                application=application,
                receipt_data=receipt_data,
                user=user,
            )

        # ==========================================
        # Update Application
        # ==========================================
        # application.slot_amount = slot_amount
        application.converted_students = student
        application.is_converted = True

        application.save(
            update_fields=[
                # "slot_amount",
                "converted_students",
                "is_converted",
            ]
        )

        # ==========================================
        # Send Mail
        # ==========================================

#         try:
#             subject = "Welcome to Pokak Technologies – Student Account & Slot Confirmation"

#             student_name = (
#                 f"{application.first_name} {application.last_name or ''}"
#             ).strip()

#             # Format slot amount
#             amount = student.slot_amount

#             if amount is not None and amount > 0:
#                 slot_amount_text = f"₹{amount:,.2f}"
#                 slot_confirmation_text = (
#                     f"Your slot booking payment of "
#                     f"{slot_amount_text} has been successfully recorded."
#                 )

#                 slot_html = f"""
#                     <tr>
#                         <td style="padding: 12px; color: #555;">
#                             Slot Booking Amount
#                         </td>
#                         <td style="padding: 12px; font-weight: bold; color: #198754;">
#                             {slot_amount_text}
#                         </td>
#                     </tr>
#                 """
#             else:
#                 slot_confirmation_text = (
#                     "Your student account has been created successfully."
#                 )
#                 slot_html = ""

#             # --------------------------------------
#             # Plain Text Email
#             # --------------------------------------

#             message = f"""
# Dear {student_name},

# Welcome to Pokak Technologies!

# We are pleased to inform you that your student account has been
# created successfully.

# Student Details:
# Name: {student_name}
# Student ID: {student.student_id}
# Login Email: {email}

# {slot_confirmation_text}

# Your login credentials are provided below:

# Email: {email}
# Password: {password}

# Please keep your login credentials secure.

# We look forward to supporting your learning journey.

# Best regards,
# Admissions Team
# Pokak Technologies
# """

#             # --------------------------------------
#             # HTML Email
#             # --------------------------------------

#             html_message = f"""
#             <!DOCTYPE html>
#             <html>
#             <body style="margin:0; padding:0; background:#f4f6f9;
#                          font-family:Arial, sans-serif;">

#                 <div style="max-width:650px; margin:30px auto;
#                             background:#ffffff; border-radius:10px;
#                             overflow:hidden;">

#                     <div style="background:#17365d; color:#ffffff;
#                                 padding:25px; text-align:center;">
#                         <h1 style="margin:0; font-size:24px;">
#                             Pokak Technologies
#                         </h1>
#                         <p style="margin:8px 0 0;">
#                             Student Account Confirmation
#                         </p>
#                     </div>

#                     <div style="padding:30px; color:#333333;
#                                 line-height:1.6;">

#                         <h2 style="color:#17365d;">
#                             Welcome, {student_name}!
#                         </h2>

#                         <p>
#                             We are pleased to confirm that your student
#                             account has been created successfully.
#                         </p>

#                         <p>
#                             {slot_confirmation_text}
#                         </p>

#                         <h3 style="color:#17365d;">
#                             Student Details
#                         </h3>

#                         <table style="width:100%; border-collapse:collapse;
#                                       background:#f8f9fa;">
#                             <tr>
#                                 <td style="padding:12px; color:#555;">
#                                     Student Name
#                                 </td>
#                                 <td style="padding:12px; font-weight:bold;">
#                                     {student_name}
#                                 </td>
#                             </tr>

#                             <tr>
#                                 <td style="padding:12px; color:#555;">
#                                     Student ID
#                                 </td>
#                                 <td style="padding:12px; font-weight:bold;">
#                                     {student.student_id}
#                                 </td>
#                             </tr>

#                             <tr>
#                                 <td style="padding:12px; color:#555;">
#                                     Login Email
#                                 </td>
#                                 <td style="padding:12px; font-weight:bold;">
#                                     {email}
#                                 </td>
#                             </tr>

#                             {slot_html}
#                         </table>

#                         <h3 style="color:#17365d; margin-top:25px;">
#                             Your Login Credentials
#                         </h3>

#                         <p>
#                             <strong>Email:</strong> {email}<br>
#                             <strong>Password:</strong> {password}
#                         </p>

#                         <p>
#                             Please keep your login credentials secure.
#                         </p>

#                         <p style="margin-top:25px;">
#                             We look forward to supporting your learning
#                             journey.
#                         </p>

#                         <p>
#                             Best regards,<br>
#                             <strong>Admissions Team</strong><br>
#                             Pokak Technologies
#                         </p>
#                     </div>

#                     <div style="background:#f1f3f5; padding:15px;
#                                 text-align:center; color:#777;
#                                 font-size:12px;">
#                         This is an automated email from Pokak Technologies.
#                         Please do not reply directly to this message.
#                     </div>

#                 </div>
#             </body>
#             </html>
#             """

#             email_message = EmailMultiAlternatives(
#                 subject=subject,
#                 body=message,
#                 from_email=settings.DEFAULT_FROM_EMAIL,
#                 to=[email],
#             )

#             email_message.attach_alternative(
#                 html_message,
#                 "text/html",
#             )

#             email_message.send(fail_silently=False)

#         except Exception as exc:
#             print("Email sending failed:", exc)

        return student


def parse_flexible_date(date_str):
    """
    Parses date strings supporting multiple formats:
    - DD-MM-YYYY (e.g. 20-07-2026)
    - DD/MM/YYYY (e.g. 20/07/2026)
    - YYYY-MM-DD (e.g. 2026-07-20)
    Returns datetime.date or None if date_str is empty/None.
    Raises ValueError if format is invalid.
    """
    if not date_str:
        return None
    s = str(date_str).strip()
    if not s:
        return None
    for fmt in ("%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Invalid date format '{date_str}'. Expected DD-MM-YYYY or YYYY-MM-DD.")


def get_filtered_students(params, center=None):
    from internship.models import Student, StudentCourseEnrollment

    queryset = Student.objects.select_related(
        "profile__user",
        "center",
    )

    center_val = center if center is not None else params.get("center")
    if center_val:
        if isinstance(center_val, (int, str)):
            queryset = queryset.filter(center_id=center_val)
        else:
            queryset = queryset.filter(center=center_val)

    student_status = params.get("status")
    if student_status:
        queryset = queryset.filter(status=student_status)

    course_id = params.get("course")
    if course_id:
        queryset = queryset.filter(
            enrollments__course_id=course_id
        )

    faculty_id = params.get("faculty")
    if faculty_id:
        queryset = queryset.filter(
            enrollments__batch__faculties__id=faculty_id
        )

    learning_type = (params.get("learning_type") or "").strip().lower()
    if learning_type:
        if learning_type in ("unassigned", "null"):
            queryset = queryset.filter(enrollments__learning_type__isnull=True)
        else:
            queryset = queryset.filter(enrollments__learning_type=learning_type)

    date_from = params.get("date_from")
    date_to = params.get("date_to")

    d_from = None
    if date_from:
        try:
            d_from = parse_flexible_date(date_from)
        except ValueError:
            pass

    d_to = None
    if date_to:
        try:
            d_to = parse_flexible_date(date_to)
        except ValueError:
            pass

    if d_from and d_to:
        queryset = queryset.filter(
            enrollments__enrollment_date__gte=d_from,
            enrollments__enrollment_date__lte=d_to,
        )
    elif d_from:
        queryset = queryset.filter(
            enrollments__enrollment_date__gte=d_from
        )
    elif d_to:
        queryset = queryset.filter(
            enrollments__enrollment_date__lte=d_to
        )

    # Avoid duplicate students when multiple enrollments match.
    queryset = queryset.distinct()

    # Prefetch only enrollments matching the selected filters.
    enrollment_queryset = StudentCourseEnrollment.objects.select_related(
        "course",
        "batch",
    )

    if course_id:
        enrollment_queryset = enrollment_queryset.filter(
            course_id=course_id
        )

    if faculty_id:
        enrollment_queryset = enrollment_queryset.filter(
            batch__faculties__id=faculty_id
        )

    if learning_type:
        if learning_type in ("unassigned", "null"):
            enrollment_queryset = enrollment_queryset.filter(learning_type__isnull=True)
        else:
            enrollment_queryset = enrollment_queryset.filter(learning_type=learning_type)

    if d_from and d_to:
        enrollment_queryset = enrollment_queryset.filter(
            enrollment_date__gte=d_from,
            enrollment_date__lte=d_to,
        )
    elif d_from:
        enrollment_queryset = enrollment_queryset.filter(
            enrollment_date__gte=d_from
        )
    elif d_to:
        enrollment_queryset = enrollment_queryset.filter(
            enrollment_date__lte=d_to
        )

    enrollment_queryset = enrollment_queryset.distinct()

    queryset = queryset.prefetch_related(
        Prefetch(
            "enrollments",
            queryset=enrollment_queryset,
            to_attr="report_enrollments",
        )
    )

    return queryset.order_by("-created_at")

