from decimal import Decimal

from rest_framework import serializers

from internship.models import Student, StudentCourseEnrollment
from certificates.models import CertificateRecord
from internship.serializers.report_serializers import InstallmentItemReportSerializer


class StudentRegistrationReportSerializer(serializers.ModelSerializer):
    registration_date = serializers.DateField(source="enrollment_date", format="%Y-%m-%d", read_only=True)
    enrollment_id = serializers.SerializerMethodField()
    student_id = serializers.SerializerMethodField()
    course_id = serializers.SerializerMethodField()
    student_code = serializers.SerializerMethodField()
    user_id = serializers.IntegerField(source="student.profile.user.id",read_only=True)
    student_name = serializers.SerializerMethodField()
    place = serializers.SerializerMethodField()
    counsellor = serializers.SerializerMethodField()
    course = serializers.SerializerMethodField()
    center = serializers.CharField(source="student.center.name", read_only=True)
    duration = serializers.SerializerMethodField()
    course_fee = serializers.SerializerMethodField()
    paid_amount = serializers.SerializerMethodField()
    balance = serializers.SerializerMethodField()
    second_payment = serializers.SerializerMethodField()
    third_payment = serializers.SerializerMethodField()
    payment_status = serializers.SerializerMethodField()
    student_status = serializers.CharField(source="student.status", read_only=True)
    batch_end_date = serializers.SerializerMethodField()
    phone_number = serializers.CharField(source="student.profile.phone_number", read_only=True)
    start_date = serializers.DateField(source="batch.start_date", format="%Y-%m-%d", read_only=True)
    enrollment_learning_type = serializers.CharField(source="learning_type", read_only=True)

    is_converted = serializers.SerializerMethodField()


    class Meta:
        model = StudentCourseEnrollment
        fields = [
            "id",
            "enrollment_id",
            "student_id",
            "course_id",
            "user_id",
            "student_code",
            "student_name",
            "registration_date",
            "phone_number",
            "place",
            "counsellor",
            "course",
            "enrollment_learning_type",
            "start_date",
            "center",
            "duration",
            "course_fee",
            "paid_amount",
            "balance",
            "second_payment",
            "third_payment",
            "batch_end_date",
            "payment_status",
            "student_status",
            "is_converted",
        ]

    def get_enrollment_id(self, obj):
        return obj.id

    def get_student_id(self, obj):
        return obj.student.id

    def get_student_code(self, obj):
        return obj.student.student_id

    def get_course_id(self, obj):
        return obj.course.id if obj.course else None

    def get_student_name(self, obj):
        return obj.student.get_full_name()

    def get_place(self, obj):
        return (
            obj.student.center.address
            if obj.student.center
            else None
        )

    def get_counsellor(self, obj):
        counsellor = obj.student.councellor

        if counsellor:
            return {
                "id": counsellor.id,
                "name": counsellor.get_full_name(),
            }

        return None

    def get_course(self, obj):
        return obj.course.title if obj.course else None

    def get_duration(self, obj):
        if obj.batch:
            return (obj.batch.end_date - obj.batch.start_date).days
        return None

    def _course_fee_decimal(self, obj):
        if obj.course_fee is not None:
            return Decimal(str(obj.course_fee))
        if obj.course and getattr(obj.course, "total_fee", None) is not None:
            return Decimal(str(obj.course.total_fee))
        return Decimal("0.00")

    def _slot_amount_decimal(self, obj):
        if obj.student and obj.student.slot_amount is not None:
            return Decimal(str(obj.student.slot_amount))
        if obj.application and obj.application.slot_amount is not None:
            return Decimal(str(obj.application.slot_amount))
        return Decimal("0.00")

    def _discounted_fee_decimal(self, obj):
        course_fee = self._course_fee_decimal(obj)
        slot_amount = self._slot_amount_decimal(obj)
        discount_amount = Decimal(str(obj.discount_amount or 0))
        return max(Decimal("0.00"), course_fee - slot_amount - discount_amount)

    def get_course_fee(self, obj):
        return float(self._course_fee_decimal(obj))

    def get_batch_end_date(self, obj):
        return obj.batch.end_date if obj.batch else None

    def get_paid_amount(self, obj):
        payments = [
            p for p in obj.student.course_payments.all()
            if p.enrollment_id == obj.id
        ]
        total = sum((p.amount_paid for p in payments), Decimal("0.00"))
        return f"{total:.2f}"

    def get_balance(self, obj):
        discounted_fee = self._discounted_fee_decimal(obj)
        paid = Decimal(self.get_paid_amount(obj))
        balance = max(Decimal("0.00"), discounted_fee - paid)
        return f"{balance:.2f}"

    def _payment(self, obj, number):
        item = obj.student_installment_items.filter(
            installment_number=number
        ).first()

        if not item:
            return None

        paid = sum(
            payment.amount_paid
            for payment in item.course_payments.filter(
                student=obj.student,
                enrollment=obj
            )
        )

        return {
            "amount": f"{item.amount:.2f}",
            "paid": f"{paid:.2f}",
            "status": "Paid" if paid >= item.amount else "Pending",
        }

    def get_second_payment(self, obj):
        return self._payment(obj, 2)

    def get_third_payment(self, obj):
        return self._payment(obj, 3)

    def get_payment_status(self, obj):
        discounted_fee = self._discounted_fee_decimal(obj)
        paid = Decimal(self.get_paid_amount(obj))

        if paid == 0:
            return "Unpaid"

        if paid >= discounted_fee:
            return "Paid"

        return "Partial"



    def get_is_converted(self, obj):
        return any(
            application.is_converted
            for application in obj.student.converted_applications.all()
        )




class ConvertedStudentRegistrationSerializer(serializers.Serializer):
    """Serializes a converted application using the registration response shape."""

    def to_representation(self, application):
        student = application.converted_students
        center = student.center
        counsellor = student.councellor
        course = application.course

        return {
            "id": None,
            "enrollment_id": None,
            "student_id": student.id,
            "course_id": course.id if course else None,
            "user_id": student.profile.user_id,
            "student_code": student.student_id,
            "student_name": student.get_full_name(),
            "registration_date": application.created_at.date().isoformat(),
            "phone_number": student.profile.phone_number,
            "place": center.address if center else None,
            "counsellor": (
                {
                    "id": counsellor.id,
                    "name": counsellor.get_full_name(),
                }
                if counsellor else None
            ),
            "course": course.title if course else None,
            "enrollment_learning_type": None,
            "start_date": (
                student.start_date.isoformat()
                if student.start_date else None
            ),
            "center": center.name if center else None,
            "duration": None,
            "course_fee": (
                float(course.total_fee)
                if course and course.total_fee is not None
                else None
            ),
            "paid_amount": None,
            "balance": None,
            "second_payment": None,
            "third_payment": None,
            "batch_end_date": None,
            "payment_status": None,
            "student_status": student.status,
            "is_converted": True,
        }
