from datetime import date, datetime, timedelta
from decimal import Decimal

from django.utils import timezone
from django.db import IntegrityError, transaction
from django.db.models import Sum,Q
from rest_framework import serializers
from twisted.test import obj

from accounts.models import CustomUser, Department, ModulePermission, ReceiptModel, StaffProfile
from ..models import (
    PAYMENT_METHODS,
    Batch,
    Center,
    Course,
    CoursePayment,
    Faculty,
    InstallmentItem,
    InstallmentPlan,
    Student,
    InternshipApplication,
    StudentCourseEnrollment,
    Class,
    Section,
    SectionDay,
)
from internship.utils import (
    get_installment_due_date_for_staff,
    get_next_unpaid_installment_item,
    get_payment_student,
    get_staff_course_enrollment,
    get_staff_installment_plan,
)
from ..utils import generate_batch_number, generate_student_id, get_clean_prefix

class InstallmentItemSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(required=False)

    class Meta:
        model = InstallmentItem
        fields = [
            "id",
            "plan",
            "installment_number",
            "amount",
            "due_days",
        ]
        read_only_fields = ["plan"]

class InstallmentPlanSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(required=False)
    items = InstallmentItemSerializer(many=True)
    course_total_fee = serializers.DecimalField(
        source="course.total_fee",
        max_digits=10,
        decimal_places=2,
        read_only=True
    )


    class Meta:
        model = InstallmentPlan
        fields = [
            "id",
            "course",
            "course_total_fee",
            "total_installments",
            "is_active",
            "items",
        ]
        read_only_fields = ["course", "course_total_fee"]

    def create(self, validated_data):
        items_data = validated_data.pop("items")
        plan = InstallmentPlan.objects.create(**validated_data)

        for item in items_data:
            InstallmentItem.objects.create(plan=plan, **item)

        return plan

class CourseSerializer(serializers.ModelSerializer):
    department_name = serializers.CharField(
        source="department.name",
        read_only=True
    )

    faculty_details = serializers.SerializerMethodField()

    students_count = serializers.SerializerMethodField()

    installment_plans = InstallmentPlanSerializer(
        many=True,
        required=False
    )

    sgst = serializers.SerializerMethodField()
    cgst = serializers.SerializerMethodField()
    total_tax_percentage = serializers.SerializerMethodField()

    class Meta:
        model = Course
        fields = [
            "id",
            "title",
            "description",
            "is_active",
            "department",
            "department_name",
            "faculty_details",
            'students_count',
            "total_fee",
            "installment_plans",
            "created_at",
            "tax_settings",
            "sgst",
            "cgst",
            "total_tax_percentage",
        ]
        read_only_fields = [
            "created_at",
            "faculty_details",
            "sgst",
            "cgst",
            "total_tax_percentage",
        ]


    def get_students_count(self, obj):
        annotated_count = getattr(obj, "students_count", None)
        if annotated_count is not None:
            return annotated_count
        return obj.enrollments.values("student_id").distinct().count()

    def get_faculty_details(self, obj):
        faculties = set()
        for batch in obj.batches.all():
            for f in batch.faculties.all():
                faculties.add(f)
        return [
            {
                "id": faculty.id,
                "name": faculty.get_full_name()
            }
            for faculty in faculties
        ]

    # ---------- TAX LOGIC ----------
    def get_sgst(self, obj):
        if not obj.tax_settings:
            return 0
        return obj.tax_settings.rate / 2

    def get_cgst(self, obj):
        if not obj.tax_settings:
            return 0
        return obj.tax_settings.rate / 2
    
    def get_total_tax_percentage(self, obj):
        if not obj.tax_settings:
            return 0
        return obj.tax_settings.rate

    def validate(self, data):
        plans = data.get("installment_plans", [])
        total_fee = data.get("total_fee", getattr(self.instance, "total_fee", None))

        # ── Duplicate total_installments across plans ──
        total_installments_list = [plan.get("total_installments") for plan in plans]
        if len(total_installments_list) != len(set(total_installments_list)):
            duplicates = list(set(n for n in total_installments_list if total_installments_list.count(n) > 1))
            raise serializers.ValidationError(
                f"Duplicate total_installments {duplicates} found. Each plan must have a unique installment count."
            )

        for plan in plans:
            items = plan.get("items", [])
            total_installments = plan.get("total_installments")

            # ── Duplicate installment_number within a plan ──
            installment_numbers = [item["installment_number"] for item in items]
            if len(installment_numbers) != len(set(installment_numbers)):
                duplicates = list(set(n for n in installment_numbers if installment_numbers.count(n) > 1))
                raise serializers.ValidationError(
                    f"Duplicate installment_number(s) {duplicates} found in plan '{total_installments} installments'."
                )

            # ── Installment numbers must be sequential (1, 2, 3...) ──
            expected = list(range(1, total_installments + 1))
            if sorted(installment_numbers) != expected:
                raise serializers.ValidationError(
                    f"Installment numbers must be sequential starting from 1. "
                    f"Expected {expected}, got {sorted(installment_numbers)}."
                )

            # ── Items count must match total_installments ──
            if len(items) != total_installments:
                raise serializers.ValidationError(
                    "Items count must match total_installments."
                )

            # ── Total amount must match course fee ──
            total = sum(i["amount"] for i in items)
            if total != total_fee:
                raise serializers.ValidationError(
                    f"Plan total ({total}) must equal course fee ({total_fee})."
                )

        return data

    # ---------- CREATE ----------
    def create(self, validated_data):
        plans_data = validated_data.pop("installment_plans", [])
        course = Course.objects.create(**validated_data)
        print("PLANS DATA =", plans_data)
        for plan_data in plans_data:
            items_data = plan_data.pop("items")

            plan = InstallmentPlan.objects.create(course=course, **plan_data)

            for item in items_data:
                InstallmentItem.objects.create(plan=plan, **item)

        return course

    # ---------- UPDATE ----------
    def update(self, instance, validated_data):
        plans_data = validated_data.pop("installment_plans", None)

        # Update course fields
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()

        # If plans not sent in request, skip sync (partial update)
        if plans_data is None:
            return instance

        with transaction.atomic():
            existing_plans = {p.id: p for p in instance.installment_plans.all()}
            request_plan_ids = set()

            for plan_data in plans_data:
                items_data = plan_data.pop("items")
                plan_id = plan_data.get("id")

                if plan_id and plan_id in existing_plans:
                    # ── CASE 1: Update existing plan (ID preserved) ──
                    plan = existing_plans[plan_id]


                    plan.total_installments = plan_data.get(
                        "total_installments", plan.total_installments
                    )
                    plan.is_active = plan_data.get("is_active", plan.is_active)
                    plan.save()

                    # Sync items within this plan
                    self._sync_items(plan, items_data)
                    request_plan_ids.add(plan.id)

                else:
                    # ── CASE 2: Create new plan ──
                    plan = InstallmentPlan.objects.create(
                        course=instance, **plan_data
                    )
                    for item in items_data:
                        InstallmentItem.objects.create(plan=plan, **item)
                    request_plan_ids.add(plan.id)

            # ── CASE 3: Delete plans not in request ──
            for plan_id, plan in existing_plans.items():
                if plan_id not in request_plan_ids:
                    plan.delete()

        return instance

    def _sync_items(self, plan, items_data):
        """Sync installment items within a plan (in-place update, preserving IDs)."""
        existing_items = {item.id: item for item in plan.items.all()}
        request_item_ids = set()

        for item_data in items_data:
            item_id = item_data.get("id")

            if item_id and item_id in existing_items:
                # Update existing item (same ID)
                item = existing_items[item_id]
                item.installment_number = item_data["installment_number"]
                item.amount = item_data["amount"]
                item.due_days = item_data["due_days"]
                item.save()
                request_item_ids.add(item.id)
            else:
                # Create new item
                item = InstallmentItem.objects.create(
                    plan=plan,
                    installment_number=item_data["installment_number"],
                    amount=item_data["amount"],
                    due_days=item_data["due_days"],
                )
                request_item_ids.add(item.id)

        # Delete items not in request
        for item_id, item in existing_items.items():
            if item_id not in request_item_ids:
                item.delete()

    
class InstallmentItemUpdateSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(required=False)

    class Meta:
        model = InstallmentItem
        fields = ["id", "installment_number", "amount", "due_days"]


class InstallmentPlanUpdateSerializer(serializers.ModelSerializer):
    items = InstallmentItemUpdateSerializer(many=True)

    class Meta:
        model = InstallmentPlan
        fields = ["id", "total_installments", "is_active", "items"]

    def update(self, instance, validated_data):
        items_data = validated_data.pop("items", [])

        total_installments = validated_data.get(
            "total_installments",
            instance.total_installments
        )

        #  1. Prevent duplicate plan (course + total_installments)
        if InstallmentPlan.objects.filter(
            course=instance.course,
            total_installments=total_installments
        ).exclude(id=instance.id).exists():
            raise serializers.ValidationError(
                "Plan with this installment count already exists for this course"
            )

        #  2. Validate items count
        if len(items_data) != total_installments:
            raise serializers.ValidationError(
                "Items count must match total_installments"
            )

        #  3. Validate duplicate installment_number in request
        numbers = [item["installment_number"] for item in items_data]
        if len(numbers) != len(set(numbers)):
            raise serializers.ValidationError(
                "Duplicate installment_number in request"
            )

        with transaction.atomic():

            #  Update plan fields
            instance.total_installments = total_installments
            instance.is_active = validated_data.get(
                "is_active", instance.is_active
            )
            instance.save()

            existing_items = {
                item.id: item for item in instance.items.all()
            }

            # map by installment_number (IMPORTANT FIX)
            existing_by_number = {
                item.installment_number: item for item in instance.items.all()
            }

            updated_ids = []

            for item_data in items_data:
                item_id = item_data.get("id")
                number = item_data["installment_number"]

                #  CASE 1: Update using ID
                if item_id and item_id in existing_items:
                    item = existing_items[item_id]

                #  CASE 2: Update using installment_number (AUTO MATCH)
                elif number in existing_by_number:
                    item = existing_by_number[number]

                #  CASE 3: Create new
                else:
                    item = InstallmentItem.objects.create(
                        plan=instance,
                        installment_number=number,
                        amount=item_data["amount"],
                        due_days=item_data["due_days"],
                    )
                    updated_ids.append(item.id)
                    continue

                #  UPDATE fields (including amount change )
                item.installment_number = number
                item.amount = item_data["amount"]
                item.due_days = item_data["due_days"]
                item.save()

                updated_ids.append(item.id)

            #  DELETE removed items
            for item in instance.items.all():
                if item.id not in updated_ids:
                    item.delete()

        return instance
    
#Faculty
class FacultySerializer(serializers.ModelSerializer):
    faculty = serializers.IntegerField(source="id", read_only=True)
    name = serializers.CharField(source="get_full_name", read_only=True)
    faculty_name = serializers.CharField(source="get_full_name", read_only=True)
    departments = serializers.PrimaryKeyRelatedField(
        many=True,
        queryset=Department.objects.all(),
        required=False
    )
    department_names = serializers.SerializerMethodField()
    department_details = serializers.SerializerMethodField()
    email = serializers.CharField(source="user.staff_email", read_only=True)
    phone_number = serializers.CharField(source="user.phone_number", read_only=True)
    course_count = serializers.SerializerMethodField()
    students_count = serializers.SerializerMethodField()
    role = serializers.CharField(
        source="user.job_detail.role",
        read_only=True,
        default=None
    )
    employee_id = serializers.CharField(
        source="user.job_detail.employee_id",
        read_only=True,
        default=None
    )

    class Meta:
        model = Faculty
        fields = [
            "id",
            "faculty",
            "user",
            "name",
            "faculty_name",
            "departments",
            "department_names",
            "department_details",
            "role",
            "employee_id",
            "email",
            "phone_number",
            "course_count",
            "students_count",
            "is_active",
        ]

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

    def get_course_count(self, obj):
        annotated_count = getattr(obj, "course_count", None)
        if annotated_count is not None:
            return annotated_count
        return Course.objects.filter(batches__faculties=obj).distinct().count()

    def get_students_count(self, obj):
        annotated_count = getattr(obj, "students_count", None)
        if annotated_count is not None:
            return annotated_count
        return Student.objects.filter(enrollments__batch__faculties=obj).distinct().count()

# for dropdown
class AvailableFacultySerializer(serializers.ModelSerializer):
    name = serializers.SerializerMethodField()

    class Meta:
        model = StaffProfile
        fields = [
            "id",
            "name",
            "staff_email",
            "phone_number",
        ]

    def get_name(self, obj):
        return f"{obj.user.first_name} {obj.user.last_name}"


#Batch
class BatchSerializer(serializers.ModelSerializer):
    faculties = serializers.PrimaryKeyRelatedField(
        many=True,
        queryset=Faculty.objects.all(),
        write_only=True,
        required=False
    )

    faculty_details = serializers.SerializerMethodField()
    course_title    = serializers.CharField(source="course.title", read_only=True)
    is_expired      = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = Batch
        fields = [
            "id",
            "batch_number",
            "description",
            "faculties",
            "faculty_details",
            "course",
            "course_title",
            "start_date",
            "end_date",
            "is_active",
            "is_expired",
            "created_at",
        ]
        read_only_fields = ["batch_number", "created_at"]

    def get_faculty_details(self, obj):
        return [
            {"id": f.id, "name": f.get_full_name()}
            for f in obj.faculties.all()
        ]

    def get_is_expired(self, obj):
        return timezone.now().date() > obj.end_date

    def validate(self, data):
        end_date   = data.get("end_date", getattr(self.instance, "end_date", None))
        start_date = data.get("start_date", getattr(self.instance, "start_date", None))
        if end_date and start_date and end_date <= start_date:
            raise serializers.ValidationError("end_date must be after start_date.")
        return data

    def create(self, validated_data):
        faculties = validated_data.pop("faculties", [])


        with transaction.atomic():
            validated_data["batch_number"] = generate_batch_number(
                model=Batch,
                field_name="batch_number",
                prefix="BAT",
                length=4,
                use_lock=True
            )
            batch = Batch.objects.create(**validated_data)
            batch.faculties.set(faculties)
            return batch

    def update(self, instance, validated_data):
        faculties    = validated_data.pop("faculties", None)
        new_end_date = validated_data.get("end_date", instance.end_date)

        #  Re-activate batch if end_date extended beyond today
        if new_end_date >= timezone.now().date():
            validated_data["is_active"] = True

        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()

        if faculties is not None:
            instance.faculties.set(faculties)

        return instance
        
class StaffUserSerializer(serializers.ModelSerializer):

    class Meta:
        model = CustomUser
        fields = ["id", "first_name", "last_name", "gender", "email", "password"]
        extra_kwargs = {
            "password": {"write_only": True},
            "email": {"validators": []}
        }

class StaffProfileSerializer(serializers.ModelSerializer):
    user = StaffUserSerializer()

    class Meta:
        model = StaffProfile
        fields = [
            "id",
            "user",
            "staff_email",
            "phone_number",
            "date_of_birth",
            "profile_image",
            "address"
        ]


class StudentSerializer(serializers.ModelSerializer):
    profile = StaffProfileSerializer(required=False, allow_null=True)
    batch = serializers.SerializerMethodField()
    batch_number = serializers.SerializerMethodField()
    enrollment_id = serializers.SerializerMethodField()
    courses = serializers.SerializerMethodField()
    faculty = serializers.SerializerMethodField()
    center_name = serializers.CharField(source="center.name", read_only=True)
    councellor_name = serializers.CharField(source="councellor.get_full_name", read_only=True)
    payment_type = serializers.SerializerMethodField()
    payment_installment_count = serializers.SerializerMethodField()
    student_id = serializers.CharField(read_only=True)
    advance_created = serializers.SerializerMethodField()
    slot_created = serializers.SerializerMethodField()
    modules = serializers.ListField(
        child=serializers.ChoiceField(choices=ModulePermission.MODULE_CHOICES),
        write_only=True,
        required=False
    )
    full_name = serializers.SerializerMethodField()


    # enrollment related fields 
    enrollment_batch = serializers.PrimaryKeyRelatedField(
    queryset=Batch.objects.all(),
    write_only=True,
    required=False,
    allow_null=True,
    )

    enrollment_course = serializers.PrimaryKeyRelatedField(
        queryset=Course.objects.all(),
        write_only=True,
        required=False
    )

    enrollment_payment_plan_type = serializers.ChoiceField(
        choices=StudentCourseEnrollment.PAYMENT_PLAN_TYPES,
        write_only=True,
        required=False,
    )

    enrollment_installment_plan = serializers.PrimaryKeyRelatedField(
        queryset=InstallmentPlan.objects.all(),
        write_only=True,
        required=False,
        allow_null=True,
    )

    enrollment_custom_installments = serializers.IntegerField(
        write_only=True,
        required=False,
        allow_null=True,
    )

    enrollment_advance_amount = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        write_only=True,
        required=False,
        default=0,
    )

    enrollment_payment_method = serializers.ChoiceField(
        choices=PAYMENT_METHODS,
        write_only=True,
        required=False,
        allow_null=True,
    )

    enrollment_transaction_id = serializers.CharField(
        write_only=True,
        required=False,
        allow_blank=True,
    )

    enrollment_payment_date = serializers.DateField(
        write_only=True,
        required=False,
        allow_null=True,
    )

    enrollment_discount_amount = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        write_only=True,
        required=False,
        default=0,
    )

    enrollment_discount_reason = serializers.CharField(
        write_only=True,
        required=False,
        allow_blank=True,
    )
    enrollment_learning_type = serializers.ChoiceField(
        choices=StudentCourseEnrollment.LEARNING_TYPE_CHOICES,
        write_only=True,
        required=False,
        allow_null=True,
    )

    enrollment_receipt = serializers.JSONField(
        write_only=True,
        required=False,
    )
    slot_amount = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        required=False,
        allow_null=True,
    )

    class Meta:
        model = Student
        fields = [
            "id",
            "student_id",
            "profile",
            "full_name",
            "enrollment_id",
            "center",
            "center_name",
            "courses",
            "faculty",
            "batch",
            "batch_number",
            "payment_type",
            "payment_installment_count",
            "start_date",
            "councellor",
            "councellor_name",
            "modules",
            "slot_amount",
            "status",
            "created_at",

            # enrollment fileds
            "enrollment_batch",
            "enrollment_course",
            "enrollment_payment_plan_type",
            "enrollment_installment_plan",
            "enrollment_custom_installments",
            "enrollment_advance_amount",
            "enrollment_payment_method",
            "enrollment_transaction_id",
            "enrollment_payment_date",
            "enrollment_discount_amount",
            "enrollment_discount_reason",
            "enrollment_receipt",
            "slot_created",
            "advance_created",
            "enrollment_learning_type",
        ]
        extra_kwargs = {
            "profile": {"required": False}
        }

    def to_representation(self, instance):
        data = super().to_representation(instance)

        # If Student has slot amount, use it
        if instance.slot_amount is not None:
            data["slot_amount"] = instance.slot_amount
            return data

        # For old converted students, get slot amount from application
        application = (
            InternshipApplication.objects
            .filter(converted_students=instance)
            .order_by("-created_at")
            .first()
        )

        if application and application.slot_amount is not None:
            data["slot_amount"] = application.slot_amount
        else:
            data["slot_amount"] = None

        return data
    def get_slot_amount(self, obj):
        # First use the Student's own slot amount
        if obj.slot_amount is not None:
            return obj.slot_amount

        # For old converted students, get slot amount from application
        application = (
            InternshipApplication.objects
            .filter(converted_students=obj)
            .order_by("-created_at")
            .first()
        )

        if application:
            return application.slot_amount

        return None
    
    def get_slot_created(self, obj):
        return ReceiptModel.objects.filter(
            receipt_type="intern",
            receipt_for="slot",
            intern=obj.profile,
        ).exists()


    def get_advance_created(self, obj):
        return ReceiptModel.objects.filter(
            receipt_type="intern",
            receipt_for="advance",
            intern=obj.profile,
        ).exists()
    
    def get_full_name(self, obj):
        return obj.get_full_name()

    def get_batch(self, obj):
        enrollment = obj.enrollments.first()
        return enrollment.batch.id if enrollment and enrollment.batch else None

    def get_batch_number(self, obj):
        enrollment = obj.enrollments.first()
        return enrollment.batch.batch_number if enrollment and enrollment.batch else None

    def get_courses(self, obj):

        enrollments = obj.enrollments.select_related("course")

        return [
            {
                "id": enrollment.course.id,
                "title": enrollment.course.title,
                "learning_type": enrollment.learning_type,
            }
            for enrollment in enrollments
            if enrollment.course
        ]
    
    def get_faculty(self, obj):
        faculties = {}

        for enrollment in obj.enrollments.all():
            if not enrollment.batch:
                continue

            for faculty in enrollment.batch.faculties.all():
                faculties[faculty.id] = {
                    "id": faculty.id,
                    "name": faculty.get_full_name(),
                }

        return list(faculties.values())
    
    def get_enrollment_id(self, obj):
        enrollment = (
            StudentCourseEnrollment.objects
            .filter(student=obj)
            .order_by("-id")
            .first()
        )

        return enrollment.id if enrollment else None
    def get_payment_type(self, obj):
        enrollment = obj.enrollments.first()
        return enrollment.installment_plan.id if enrollment and enrollment.installment_plan else None

    def get_payment_installment_count(self, obj):
        enrollment = obj.enrollments.first()
        if enrollment and enrollment.installment_plan:
            return enrollment.installment_plan.total_installments
        return None

    def validate(self, attrs):

        enrollment_course = attrs.get("enrollment_course")
        enrollment_batch = attrs.get("enrollment_batch")
        enrollment_installment_plan = attrs.get("enrollment_installment_plan")
        payment_plan_type = attrs.get("enrollment_payment_plan_type")

        # -------------------------------------------------
        # GET EXISTING ENROLLMENT DURING UPDATE
        # -------------------------------------------------

        existing_enrollment = None

        if self.instance:
            existing_enrollment = (
                self.instance.enrollments
                .select_related("course", "batch", "installment_plan")
                .first()
            )
            
        if self.instance and existing_enrollment:

            has_installment_payment = CoursePayment.objects.filter(
                enrollment=existing_enrollment,
                installments__isnull=False
            ).exists()

            if has_installment_payment:

                existing_advance = Decimal(str(existing_enrollment.advance_amount or 0))
                new_advance = Decimal(
                    str(attrs.get("enrollment_advance_amount", existing_advance) or 0)
                )
                no_advance_payment = existing_advance == 0 and new_advance == 0

                enrollment_changes = {
                    "enrollment_course": existing_enrollment.course_id,
                    "enrollment_batch": (
                        existing_enrollment.batch_id
                        if existing_enrollment.batch_id
                        else None
                    ),
                    "enrollment_payment_plan_type": (
                        existing_enrollment.payment_plan_type
                    ),
                    "enrollment_installment_plan": (
                        existing_enrollment.installment_plan_id
                        if existing_enrollment.installment_plan_id
                        else None
                    ),
                    "enrollment_custom_installments": (
                        existing_enrollment.custom_installments
                    ),
                    "enrollment_advance_amount": (
                        existing_enrollment.advance_amount
                    ),
                    "enrollment_payment_method": (
                        existing_enrollment.payment_method
                    ),
                    "enrollment_transaction_id": (
                        existing_enrollment.transaction_id
                    ),
                    "enrollment_payment_date": (
                        existing_enrollment.payment_date
                    ),
                    "enrollment_discount_amount": (
                        existing_enrollment.discount_amount
                    ),
                    "enrollment_discount_reason": (
                        existing_enrollment.discount_reason
                    ),
                }

                for field_name, old_value in enrollment_changes.items():

                    if field_name not in attrs:
                        continue

                    new_value = attrs[field_name]

                    # Ignore advance-payment metadata when no advance payment exists
                    # (e.g., frontend sending today's default date for enrollment_payment_date)
                    if no_advance_payment and field_name in [
                        "enrollment_payment_date",
                        "enrollment_payment_method",
                        "enrollment_transaction_id",
                    ]:
                        attrs.pop(field_name, None)
                        continue

                    # Ignore frontend default payment date if existing record has no payment_date
                    if field_name == "enrollment_payment_date" and old_value is None:
                        attrs.pop(field_name, None)
                        continue

                    # Normalize Decimal values
                    if isinstance(old_value, Decimal):
                        old_value = Decimal(str(old_value or 0))
                        new_value = Decimal(str(new_value or 0))

                    # Normalize nullable string fields (None vs "")
                    elif field_name in [
                        "enrollment_transaction_id",
                        "enrollment_discount_reason",
                    ]:
                        old_value = old_value or ""
                        new_value = new_value or ""

                    # Foreign keys are returned as model objects
                    elif field_name in [
                        "enrollment_course",
                        "enrollment_batch",
                        "enrollment_installment_plan",
                    ]:
                        old_id = old_value
                        new_id = new_value.id if new_value else None

                        if old_id != new_id:
                            raise serializers.ValidationError({
                                field_name:
                                    "Cannot edit enrollment details because "
                                    "an installment payment has already been made."
                            })

                        continue

                    if old_value != new_value:
                        raise serializers.ValidationError({
                            field_name:
                                "Cannot edit enrollment details because "
                                "an installment payment has already been made."
                        })

            else:
                has_advance_receipt = ReceiptModel.objects.filter(
                    receipt_type="intern",
                    receipt_for="advance",
                    intern=self.instance.profile,
                ).exists()

                if has_advance_receipt:
                    advance_changes = {
                        "enrollment_advance_amount": existing_enrollment.advance_amount,
                        "enrollment_payment_method": existing_enrollment.payment_method,
                        "enrollment_transaction_id": existing_enrollment.transaction_id,
                        "enrollment_payment_date": existing_enrollment.payment_date,
                    }

                    for field_name, old_value in advance_changes.items():
                        if field_name not in attrs:
                            continue

                        new_value = attrs[field_name]

                        if field_name == "enrollment_payment_date" and old_value is None:
                            attrs.pop(field_name, None)
                            continue

                        if isinstance(old_value, Decimal):
                            old_value = Decimal(str(old_value or 0))
                            new_value = Decimal(str(new_value or 0))
                        elif field_name == "enrollment_transaction_id":
                            old_value = old_value or ""
                            new_value = new_value or ""

                        if old_value != new_value:
                            raise serializers.ValidationError({
                                field_name:
                                    "Cannot edit advance payment details because "
                                    "an advance receipt has already been created."
                            })

        # -------------------------------------------------
        # COURSE
        # -------------------------------------------------

        if not enrollment_course:

            # During UPDATE, course can be omitted.
            # Use the student's existing enrollment course.
            if self.instance and existing_enrollment:
                enrollment_course = existing_enrollment.course

            else:
                # During CREATE, course is required.
                raise serializers.ValidationError({
                    "enrollment_course": "Course is required."
                })

        # -------------------------------------------------
        # BATCH MUST BELONG TO COURSE
        # -------------------------------------------------

        if enrollment_batch:

            if enrollment_batch.course_id != enrollment_course.id:
                raise serializers.ValidationError({
                    "enrollment_batch":
                        "Selected batch does not belong to the selected course."
                })

        # -------------------------------------------------
        # INSTALLMENT PLAN
        # -------------------------------------------------

        if payment_plan_type == "default_installment":

            if not enrollment_installment_plan:

                if self.instance and existing_enrollment:
                    enrollment_installment_plan = (
                        existing_enrollment.installment_plan
                    )

                else:
                    raise serializers.ValidationError({
                        "enrollment_installment_plan":
                            "Installment plan is required."
                    })

            if enrollment_installment_plan:

                if enrollment_installment_plan.course_id != enrollment_course.id:
                    raise serializers.ValidationError({
                        "enrollment_installment_plan":
                            "Selected installment plan does not belong "
                            "to the selected course."
                    })

        # -------------------------------------------------
        # CUSTOM INSTALLMENT
        # -------------------------------------------------

        elif payment_plan_type == "custom_installment":

            custom_installments = attrs.get(
                "enrollment_custom_installments"
            )

            if custom_installments is None:

                if self.instance and existing_enrollment:
                    custom_installments = (
                        existing_enrollment.custom_installments
                    )

                else:
                    raise serializers.ValidationError({
                        "enrollment_custom_installments":
                            "Number of installments is required."
                    })

            if custom_installments > 24:
                raise serializers.ValidationError({
                    "enrollment_custom_installments":
                        "Maximum 24 installments are allowed."
                })

        elif payment_plan_type is not None:

            raise serializers.ValidationError({
                "enrollment_payment_plan_type":
                    "Invalid payment plan type."
            })

        # -------------------------------------------------
        # RECEIPT CANNOT BE EDITED
        # -------------------------------------------------

        if self.instance and "enrollment_receipt" in attrs:
            raise serializers.ValidationError({
                "enrollment_receipt":
                    "Receipt cannot be edited."
            })

        return attrs
    def to_representation(self, instance):

        data = super().to_representation(instance)

        enrollment = (
            instance.enrollments
            .select_related(
                "course",
                "batch",
                "installment_plan"
            )
            .first()
        )

        if enrollment:

            data["enrollment_course"] = (
                enrollment.course.id
                if enrollment.course
                else None
            )

            data["enrollment_batch"] = (
                enrollment.batch.id
                if enrollment.batch
                else None
            )

            data["enrollment_payment_plan_type"] = (
                enrollment.payment_plan_type
            )

            data["enrollment_installment_plan"] = (
                enrollment.installment_plan.id
                if enrollment.installment_plan
                else None
            )

            data["enrollment_custom_installments"] = (
                enrollment.custom_installments
            )

            data["enrollment_advance_amount"] = (
                enrollment.advance_amount
            )

            data["enrollment_payment_method"] = (
                enrollment.payment_method
            )

            data["enrollment_transaction_id"] = (
                enrollment.transaction_id
            )

            data["enrollment_payment_date"] = (
                enrollment.payment_date
            )

            data["enrollment_discount_amount"] = (
                enrollment.discount_amount
            )

            data["enrollment_discount_reason"] = (
                enrollment.discount_reason
            )
            data["enrollment_learning_type"] = (
                enrollment.learning_type
                if enrollment
                else None
            )

        else:

            data["enrollment_course"] = None
            data["enrollment_batch"] = None
            data["enrollment_payment_plan_type"] = None
            data["enrollment_installment_plan"] = None
            data["enrollment_learning_type"] = None
            data["enrollment_custom_installments"] = None
            data["enrollment_advance_amount"] = None
            data["enrollment_payment_method"] = None
            data["enrollment_transaction_id"] = None
            data["enrollment_payment_date"] = None
            data["enrollment_discount_amount"] = None
            data["enrollment_discount_reason"] = None

        return data
    def create(self, validated_data):
        with transaction.atomic():
            modules = validated_data.pop("modules", [])
            validated_data.pop("enrollment_batch", None)
            validated_data.pop("enrollment_course", None)
            validated_data.pop("enrollment_payment_plan_type", None)
            validated_data.pop("enrollment_installment_plan", None)
            validated_data.pop("enrollment_custom_installments", None)
            validated_data.pop("enrollment_advance_amount", None)
            validated_data.pop("enrollment_payment_method", None)
            validated_data.pop("enrollment_transaction_id", None)
            validated_data.pop("enrollment_payment_date", None)
            validated_data.pop("enrollment_discount_amount", None)
            validated_data.pop("enrollment_discount_reason", None)
            validated_data.pop("enrollment_receipt", None)
            validated_data.pop("enrollment_learning_type", None)
            # Extract nested data
            profile_data = validated_data.pop("profile", None)

            if not profile_data:
                raise serializers.ValidationError({
                    "profile": "This field is required"
                })

            user_data = profile_data.pop("user", None)

            if not user_data:
                raise serializers.ValidationError({
                    "user": "User data is required"
                })

            password = user_data.pop("password", None)

            if not password:
                raise serializers.ValidationError({
                    "password": "Password is required"
                })

            if CustomUser.objects.filter(email=user_data.get("email")).exists():
                raise serializers.ValidationError({
                    "email": "Email already exists"
                })

            # Generate Student ID
            student_id = generate_student_id(
                model=Student,
                field_name="student_id",
                prefix="ST",
                length=3
            )

            # Create CustomUser
            custom_user = CustomUser.objects.create_user(
                **user_data,
                password=password
            )

            # Create StaffProfile
            staff_profile = StaffProfile.objects.create(
                user=custom_user,
                **profile_data
            )

            #  Assign module permissions
            if modules:
                ModulePermission.objects.bulk_create([
                    ModulePermission(user=custom_user, module_name=module)
                    for module in modules
                ])

            # Create Student
            return Student.objects.create(
                student_id=student_id,
                profile=staff_profile,
                **validated_data
            )

    def update(self, instance, validated_data):

        with transaction.atomic():

            # =================================================
            # 1. REMOVE ENROLLMENT FIELDS FROM STUDENT DATA
            # =================================================

            enrollment_batch = validated_data.pop(
                "enrollment_batch",
                None
            )

            enrollment_course = validated_data.pop(
                "enrollment_course",
                None
            )

            enrollment_payment_plan_type = validated_data.pop(
                "enrollment_payment_plan_type",
                None
            )

            enrollment_installment_plan = validated_data.pop(
                "enrollment_installment_plan",
                None
            )

            enrollment_custom_installments = validated_data.pop(
                "enrollment_custom_installments",
                None
            )

            enrollment_advance_amount = validated_data.pop(
                "enrollment_advance_amount",
                None
            )

            enrollment_payment_method = validated_data.pop(
                "enrollment_payment_method",
                None
            )

            enrollment_transaction_id = validated_data.pop(
                "enrollment_transaction_id",
                None
            )

            enrollment_payment_date = validated_data.pop(
                "enrollment_payment_date",
                None
            )

            enrollment_discount_amount = validated_data.pop(
                "enrollment_discount_amount",
                None
            )

            enrollment_discount_reason = validated_data.pop(
                "enrollment_discount_reason",
                None
            )
            enrollment_learning_type = validated_data.pop(
                "enrollment_learning_type",
                serializers.empty
            )

            # Receipt is NEVER editable
            validated_data.pop(
                "enrollment_receipt",
                None
            )

            # =================================================
            # 2. MODULES
            # =================================================

            modules = validated_data.pop(
                "modules",
                None
            )

            # =================================================
            # 3. PROFILE DATA
            # =================================================

            profile_data = validated_data.pop(
                "profile",
                None
            )

            # =================================================
            # 4. UPDATE STUDENT FIELDS
            # =================================================

            for attr, value in validated_data.items():
                setattr(instance, attr, value)

            instance.save()

            # =================================================
            # 5. UPDATE PROFILE + USER
            # =================================================

            profile = instance.profile
            user = profile.user

            if profile_data:

                user_data = profile_data.pop(
                    "user",
                    None
                )

                # -----------------------------
                # Staff Profile
                # -----------------------------

                for attr, value in profile_data.items():
                    setattr(profile, attr, value)

                profile.save()

                # -----------------------------
                # Custom User
                # -----------------------------

                if user_data:

                    email = user_data.get("email")

                    password = user_data.pop(
                        "password",
                        None
                    )

                    if (
                        email
                        and CustomUser.objects.filter(
                            email=email
                        ).exclude(
                            id=user.id
                        ).exists()
                    ):
                        raise serializers.ValidationError({
                            "email":
                                "Email already exists."
                        })

                    for attr, value in user_data.items():
                        setattr(user, attr, value)

                    if password:
                        user.set_password(password)

                    user.save()

            # =================================================
            # 6. UPDATE MODULE PERMISSIONS
            # =================================================

            if modules is not None:

                ModulePermission.objects.filter(
                    user=user
                ).delete()

                ModulePermission.objects.bulk_create([
                    ModulePermission(
                        user=user,
                        module_name=module
                    )
                    for module in modules
                ])

            # =================================================
            # 7. UPDATE / CREATE ENROLLMENT
            # =================================================

            enrollment_fields_sent = any([
                enrollment_batch is not None,
                enrollment_course is not None,
                enrollment_payment_plan_type is not None,
                enrollment_installment_plan is not None,
                enrollment_custom_installments is not None,
                enrollment_advance_amount is not None,
                enrollment_payment_method is not None,
                enrollment_transaction_id is not None,
                enrollment_payment_date is not None,
                enrollment_discount_amount is not None,
                enrollment_discount_reason is not None,
                enrollment_learning_type is not serializers.empty,
            ])

            if enrollment_fields_sent:

                enrollment = (
                    instance.enrollments
                    .select_related(
                        "course",
                        "batch",
                        "installment_plan"
                    )
                    .first()
                )

                # =================================================
                # OLD STUDENT WITHOUT ENROLLMENT
                # =================================================

                if not enrollment:

                    # Course is mandatory when creating
                    # the first enrollment.
                    if enrollment_course is None:
                        raise serializers.ValidationError({
                            "enrollment_course":
                                "Course is required to create an enrollment."
                        })

                    # Payment plan is mandatory
                    if enrollment_payment_plan_type is None:
                        raise serializers.ValidationError({
                            "enrollment_payment_plan_type":
                                "Payment plan type is required."
                        })

                    # ---------------------------------------------
                    # Create Enrollment
                    # ---------------------------------------------

                    enrollment = StudentCourseEnrollment(
                        student=instance,
                        course=enrollment_course,
                        batch=enrollment_batch,
                        payment_plan_type=enrollment_payment_plan_type,
                        installment_plan=enrollment_installment_plan,
                        custom_installments=enrollment_custom_installments,
                        advance_amount=(
                            enrollment_advance_amount
                            if enrollment_advance_amount is not None
                            else 0
                        ),
                        payment_method=enrollment_payment_method,
                        transaction_id=enrollment_transaction_id,
                        payment_date=enrollment_payment_date,
                        discount_amount=(
                            enrollment_discount_amount
                            if enrollment_discount_amount is not None
                            else 0
                        ),
                        discount_reason=enrollment_discount_reason,
                        learning_type=(
                            None
                            if enrollment_learning_type is serializers.empty
                            else enrollment_learning_type
                        ),
                    )

                    # ---------------------------------------------
                    # Batch must belong to course
                    # ---------------------------------------------

                    if (
                        enrollment_batch
                        and enrollment_batch.course_id
                        != enrollment_course.id
                    ):
                        raise serializers.ValidationError({
                            "enrollment_batch":
                                "Selected batch does not belong "
                                "to the selected course."
                        })

                    # ---------------------------------------------
                    # Installment Plan Validation
                    # ---------------------------------------------

                    if enrollment_payment_plan_type == "default_installment":

                        if not enrollment_installment_plan:
                            raise serializers.ValidationError({
                                "enrollment_installment_plan":
                                    "Installment plan is required."
                            })

                        if (
                            enrollment_installment_plan.course_id
                            != enrollment_course.id
                        ):
                            raise serializers.ValidationError({
                                "enrollment_installment_plan":
                                    "Selected installment plan does not "
                                    "belong to the selected course."
                            })

                    elif enrollment_payment_plan_type == "custom_installment":

                        if not enrollment_custom_installments:
                            raise serializers.ValidationError({
                                "enrollment_custom_installments":
                                    "Number of installments is required."
                            })

                        if enrollment_custom_installments > 24:
                            raise serializers.ValidationError({
                                "enrollment_custom_installments":
                                    "Maximum 24 installments are allowed."
                            })

                    else:
                        raise serializers.ValidationError({
                            "enrollment_payment_plan_type":
                                "Invalid payment plan type."
                        })

                    # ---------------------------------------------
                    # Find Application
                    # ---------------------------------------------

                    application = (
                        InternshipApplication.objects
                        .filter(
                            converted_students=instance
                        )
                        .order_by("-created_at")
                        .first()
                    )

                    enrollment.application = application

                    # ---------------------------------------------
                    # SAVE NEW ENROLLMENT
                    # ---------------------------------------------

                    if enrollment_learning_type is not serializers.empty:
                        enrollment.learning_type = enrollment_learning_type
                    enrollment.save()

                # =================================================
                # EXISTING ENROLLMENT
                # =================================================

                else:

                    # ---------------------------------------------
                    # Course
                    # ---------------------------------------------

                    if enrollment_course is not None:

                        # If course changes, old batch may no
                        # longer belong to the new course.
                        if (
                            enrollment.batch
                            and enrollment.batch.course_id
                            != enrollment_course.id
                        ):
                            enrollment.batch = None

                        enrollment.course = enrollment_course

                    # ---------------------------------------------
                    # Batch
                    # ---------------------------------------------

                    if enrollment_batch is not None:

                        if (
                            enrollment_batch.course_id
                            != enrollment.course_id
                        ):
                            raise serializers.ValidationError({
                                "enrollment_batch":
                                    "Selected batch does not belong "
                                    "to the selected course."
                            })

                        enrollment.batch = enrollment_batch

                    # ---------------------------------------------
                    # Payment Plan Type
                    # ---------------------------------------------

                    if enrollment_payment_plan_type is not None:

                        enrollment.payment_plan_type = (
                            enrollment_payment_plan_type
                        )

                    # ---------------------------------------------
                    # Installment Plan
                    # ---------------------------------------------

                    if enrollment_installment_plan is not None:

                        if (
                            enrollment_installment_plan.course_id
                            != enrollment.course_id
                        ):
                            raise serializers.ValidationError({
                                "enrollment_installment_plan":
                                    "Selected installment plan does not "
                                    "belong to the selected course."
                            })

                        enrollment.installment_plan = (
                            enrollment_installment_plan
                        )

                    # ---------------------------------------------
                    # Custom Installments
                    # ---------------------------------------------

                    if enrollment_custom_installments is not None:

                        if enrollment_custom_installments > 24:
                            raise serializers.ValidationError({
                                "enrollment_custom_installments":
                                    "Maximum 24 installments are allowed."
                            })

                        enrollment.custom_installments = (
                            enrollment_custom_installments
                        )

                    # ---------------------------------------------
                    # Advance Amount
                    # ---------------------------------------------

                    if enrollment_advance_amount is not None:

                        enrollment.advance_amount = (
                            enrollment_advance_amount
                        )

                    # ---------------------------------------------
                    # Payment Method
                    # ---------------------------------------------

                    if enrollment_payment_method is not None:

                        enrollment.payment_method = (
                            enrollment_payment_method
                        )

                    # ---------------------------------------------
                    # Transaction ID
                    # ---------------------------------------------

                    if enrollment_transaction_id is not None:

                        enrollment.transaction_id = (
                            enrollment_transaction_id
                        )

                    # ---------------------------------------------
                    # Payment Date
                    # ---------------------------------------------

                    if enrollment_payment_date is not None:

                        enrollment.payment_date = (
                            enrollment_payment_date
                        )

                    # ---------------------------------------------
                    # Discount Amount
                    # ---------------------------------------------

                    if enrollment_discount_amount is not None:

                        enrollment.discount_amount = (
                            enrollment_discount_amount
                        )

                    # ---------------------------------------------
                    # Discount Reason
                    # ---------------------------------------------

                    if enrollment_discount_reason is not None:

                        enrollment.discount_reason = (
                            enrollment_discount_reason
                        )

                    # ---------------------------------------------
                    # Clear advance payment metadata if no advance
                    # ---------------------------------------------

                    if Decimal(str(enrollment.advance_amount or 0)) <= 0:
                        enrollment.payment_date = None
                        enrollment.payment_method = None
                        enrollment.transaction_id = None

                    # ---------------------------------------------
                    # SAVE EXISTING ENROLLMENT
                    # ---------------------------------------------

                    enrollment.save()

            # =================================================
            # 8. RETURN UPDATED STUDENT
            # =================================================

            return instance


class StudentCourseEnrollmentSerializer(serializers.ModelSerializer):
    student_name = serializers.CharField(source="student.get_full_name", read_only=True)
    course_title = serializers.CharField(source="course.title", read_only=True)
    batch_number = serializers.CharField(source="batch.batch_number", read_only=True)
    total_installments = serializers.CharField(source="installment_plan.total_installments", read_only=True)
    receipt = serializers.JSONField(write_only=True, required=False)
    application = serializers.PrimaryKeyRelatedField(read_only=True)
    course = serializers.PrimaryKeyRelatedField(queryset=Course.objects.all(), required=True)
    student = serializers.PrimaryKeyRelatedField(
    queryset=Student.objects.all(),
    required=False,
    allow_null=True,
    )

    class Meta:
        model = StudentCourseEnrollment
        fields = [
            "id",
            "student",
            "student_name",
            "course",
            "course_title",
            "course_fee",
            "batch",
            "batch_number",
            "installment_plan",
            "total_installments",
            "enrollment_date",

            "learning_type",

            "advance_amount",
            "payment_method",
            "transaction_id",
            "payment_date",

            "payment_plan_type",
            "custom_installments",

            "discount_amount",
            "discount_reason",
            "application",
            "receipt"
        ]
        # extra_kwargs = {"student":{"required": False}}
        # read_only_fields = ["course"]

    def create(self, validated_data):
        # Remove receipt because it is not a model field
        validated_data.pop("receipt", None)
        return super().create(validated_data)

    def validate(self, attrs):
        # Course is required
        course = attrs.get(
            "course",
            getattr(self.instance, "course", None)
        )

        batch = attrs.get(
            "batch",
            getattr(self.instance, "batch", None)
        )
        installment_plan = attrs.get(
            "installment_plan",
            getattr(self.instance, "installment_plan", None)
        )
        payment_plan_type = attrs.get(
            "payment_plan_type",
            getattr(self.instance, "payment_plan_type", "default_installment")
        )
        custom_installments = attrs.get(
            "custom_installments",
            getattr(self.instance, "custom_installments", None)
        )
        student = attrs.get("student")
        advance_amount = attrs.get("advance_amount", getattr(self.instance, "advance_amount", 0))
        payment_method = attrs.get("payment_method", getattr(self.instance, "payment_method", None))
        transaction_id = attrs.get("transaction_id", getattr(self.instance, "transaction_id", None))
        payment_date = attrs.get("payment_date", getattr(self.instance, "payment_date", None))
        discount_amount = attrs.get("discount_amount", getattr(self.instance, "discount_amount", 0))

        if not course:
            raise serializers.ValidationError({
                "course": "Course is required."
            })

        # Batch is optional.
        # If provided, it must belong to the selected course.
        if batch and batch.course_id != course.id:
            raise serializers.ValidationError({
                "batch": "Selected batch does not belong to the selected course."
            })

        # # ── Installment plan must match course ──
        # if installment_plan and installment_plan.course_id != batch.course_id:
        #     raise serializers.ValidationError(
        #         f"Installment plan '{installment_plan}' does not belong "
        #         f"to course '{batch.course.title}'."
        #     )

        if payment_plan_type == "default_installment":

            if not installment_plan:
                raise serializers.ValidationError({
                    "installment_plan":
                        "Installment plan is required."
                })

            if installment_plan.course_id != course.id:
                raise serializers.ValidationError({
                    "installment_plan":
                        "Selected installment plan does not belong to the selected course."
                })

        elif payment_plan_type == "custom_installment":

            if not custom_installments:
                raise serializers.ValidationError({
                    "custom_installments":
                        "Number of installments is required."
                })

            # if custom_installments < 2:
            #     raise serializers.ValidationError({
            #         "custom_installments":
            #             "Minimum 2 installments are required."
            #     })

            if custom_installments > 24:
                raise serializers.ValidationError({
                    "custom_installments":
                        "Maximum 24 installments are allowed."
                })

        else:
            raise serializers.ValidationError({
                "payment_plan_type":
                    "Invalid payment plan type."
            })

        # # ── ❗ MAIN VALIDATION: One student → only one course ──
        # existing_qs = StudentCourseEnrollment.objects.filter(student=student)

        # if self.instance:
        #     existing_qs = existing_qs.exclude(pk=self.instance.pk)

        # if existing_qs.exists():
        #     raise serializers.ValidationError(
        #         "This student is already enrolled in a course."
        #     )


        if student:

            existing_qs = StudentCourseEnrollment.objects.filter(
                student=student,
                course=course,
            )

            if self.instance:
                existing_qs = existing_qs.exclude(
                    pk=self.instance.pk
                )

            if existing_qs.exists():
                raise serializers.ValidationError({
                    "student": "Student is already enrolled in this course."
                })
        # vaaalidation of advance pyment 
        course_fee = attrs.get(
            "course_fee",
            getattr(self.instance, "course_fee", None)
        ) or (course.total_fee if course else Decimal("0.00"))

        if discount_amount < 0:
            raise serializers.ValidationError({
                "discount_amount":
                    "Discount cannot be negative."
            })

        if discount_amount >= course_fee:
            raise serializers.ValidationError({
                "discount_amount":
                    "Discount must be less than the course fee."
            })

        discounted_fee = course_fee - discount_amount

        if advance_amount < 0:
            raise serializers.ValidationError({
                "advance_amount":
                    "Advance amount cannot be negative."
            })

        if advance_amount >= discounted_fee:
            raise serializers.ValidationError({
                "advance_amount":
                    "Advance amount must be less than the discounted course fee."
            })
        
        if advance_amount == course_fee:
            raise serializers.ValidationError({
                "advance_amount":
                "Advance amount cannot be equal to course fee."
            })

        if advance_amount > 0:

            if not payment_method:
                raise serializers.ValidationError({
                    "payment_method":
                        "Payment method is required."
                })

            if (
                payment_method != "cash"
                and not transaction_id
            ):
                raise serializers.ValidationError({
                    "transaction_id":
                        "Transaction ID required."
                })


        return attrs
    
class CenterSerializer(serializers.ModelSerializer):
    # country_name = serializers.CharField(source="country.name", read_only=True)
    # state_name = serializers.CharField(source="state.name", read_only=True)

    class Meta:
        model = Center
        fields = [
            "id",
            "name",
            "country_name",
            "state_name",
            "address"
        ]


class CoursePaymentSerializer(serializers.ModelSerializer):
    course_title = serializers.CharField(
        source="installments.enrollment.course.title",
        read_only=True
    )
    installment_amount = serializers.DecimalField(
        source="installments.amount",
        max_digits=10,
        decimal_places=2,
        read_only=True
    )
    already_paid = serializers.SerializerMethodField()
    balance = serializers.SerializerMethodField()
    payment_type = serializers.CharField(read_only=True)
    receipt = serializers.JSONField(write_only=True, required=False)

    class Meta:
        model = CoursePayment
        fields = [
            "id",
            "student",
            "installments",
            "course_title",
            "installment_amount",
            "already_paid",
            "balance",
            "amount_paid",
            "payment_method",
            "transaction_id",
            "payment_date",
            "payment_type",
            "enrollment",
            "receipt"
        ]
        # read_only_fields = ["payment_date"]

    def get_already_paid(self, obj):
        if not obj.installments:  
            return 0
        return CoursePayment.objects.filter(
            student=obj.student,
            installments=obj.installments,
        ).aggregate(t=Sum("amount_paid"))["t"] or 0

    def get_balance(self, obj):
        if not obj.installments: 
            return 0
        already = self.get_already_paid(obj)
        return obj.installments.amount - already

    def validate(self, data):

        student = data["student"]
        payment_type = data.get("payment_type", "installment")
        amount_paid = data["amount_paid"]
        payment_method = data["payment_method"]
        transaction_id = data.get("transaction_id")

        # Common validations
        if amount_paid <= 0:
            raise serializers.ValidationError(
                "Amount must be greater than zero."
            )

        # if payment_method != "cash" and not transaction_id:
        #     raise serializers.ValidationError(
        #         "Transaction ID required for non-cash payments."
        #     )

        # ADVANCE PAYMENT
        if payment_type == "advance":
            return data

        # INSTALLMENT PAYMENT
        installments = data.get("installments")

        if not installments:
            raise serializers.ValidationError({
                "installments": "Installment item is required."
            })

        course = installments.enrollment.course
        enrollment = installments.enrollment
        # enrollment = StudentCourseEnrollment.objects.filter(
        #     student=student,
        #     course=course,
        # ).first()

        if not enrollment:
            raise serializers.ValidationError(
                "Student not enrolled in this course."
            )

        if installments.enrollment_id != enrollment.id:
            raise serializers.ValidationError(
                "This installment item does not belong to this student's enrollment."
            )

        already_paid = CoursePayment.objects.filter(
            student=student,
            installments=installments,
        ).aggregate(
            t=Sum("amount_paid")
        )["t"] or 0

        remaining = installments.amount - already_paid

        if amount_paid > remaining:
            raise serializers.ValidationError(
                f"Overpayment! Item due: ₹{installments.amount}, "
                f"Already paid: ₹{already_paid}, "
                f"Max you can pay: ₹{remaining}."
            )

        return data

    def create(self, validated_data):
        validated_data.pop("receipt", None)
        installments = validated_data.get("installments")

        # Automatically set enrollment for installment payments
        if installments:
            validated_data["enrollment"] = installments.enrollment

        with transaction.atomic():
            return super().create(validated_data)

    def update(self, instance, validated_data):
        raise serializers.ValidationError(
            "Payments cannot be updated once created."
        )

class CourceInstallmentListSerializer(serializers.ModelSerializer):
    status         = serializers.SerializerMethodField()
    due_date       = serializers.SerializerMethodField()
    paid_date      = serializers.SerializerMethodField()
    payment_method = serializers.SerializerMethodField()
    total_paid     = serializers.SerializerMethodField()  
    balance        = serializers.SerializerMethodField()  

    class Meta:
        model  = InstallmentItem
        fields = [
            "id",
            "amount",
            "status",
            "due_date",
            "paid_date",
            "payment_method",
            "total_paid",   # new
            "balance",      # new
        ]

    def _get_payments(self, obj):
        """ഈ student-ന്റെ ഈ item-ലേക്കുള്ള എല്ലാ payments"""
        student = get_payment_student(self.context.get("student"))
        if not student:
            return CoursePayment.objects.none()
        return obj.course_payments.filter(student=student).order_by("payment_date")

    def get_total_paid(self, obj):
        return self._get_payments(obj).aggregate(
            t=Sum("amount_paid")
        )["t"] or 0

    def get_balance(self, obj):
        return obj.amount - self.get_total_paid(obj)

    def get_status(self, obj):
        total_paid = self.get_total_paid(obj)
        if total_paid <= 0:
            return "Pending"
        elif total_paid < obj.amount:
            return "Partial"
        return "Paid"

    def get_paid_date(self, obj):
        # Last payment date
        last = self._get_payments(obj).last()
        return last.payment_date if last else None

    def get_payment_method(self, obj):
        last = self._get_payments(obj).last()
        return last.payment_method if last else "-"

    def get_due_date(self, obj):
        student = self.context.get("student")
        if not student:
            return None
        return get_installment_due_date_for_staff(student, obj)



class StudentPaymentDetailSerializer(serializers.ModelSerializer):
    student_full_name = serializers.SerializerMethodField()
    student_code = serializers.CharField(source="student.student_id")
    student_id = serializers.CharField(source="student.id")
    phone_number = serializers.CharField(source="student.profile.phone_number")
    email = serializers.CharField(source="student.profile.user.email")

    course_title = serializers.CharField(source="course.title")
    course_id = serializers.CharField(source="course.id")
    course_total_fee = serializers.SerializerMethodField()

    total_paid = serializers.SerializerMethodField()
    pending_fee = serializers.SerializerMethodField()
    next_due_date = serializers.SerializerMethodField()
    installment_list = serializers.SerializerMethodField()
    advance_amount = serializers.SerializerMethodField()
    balance_fee = serializers.SerializerMethodField()
    discount_amount = serializers.SerializerMethodField()
    discounted_fee = serializers.SerializerMethodField()
    slot_amount = serializers.SerializerMethodField()
    class Meta:
        model = StudentCourseEnrollment
        fields = [
            "id",
            "student_full_name",
            "student_code",
            "student_id",
            "phone_number",
            "email",
            "course_title",
            "course_id",
            "course_total_fee",
            "total_paid",
            "pending_fee",
            "next_due_date",
            "installment_list",
            "advance_amount",
            "discount_amount",
            "discounted_fee",
            "balance_fee",
            "slot_amount",

        ]

    # Decimal formatter — always returns string like "15000.00"
    def format_decimal(self, value):
        return str(Decimal(str(value)).quantize(Decimal("0.00")))

    def _course_fee_decimal(self, obj):
        if obj.course_fee is not None:
            return Decimal(str(obj.course_fee))
        if obj.course and getattr(obj.course, "total_fee", None) is not None:
            return Decimal(str(obj.course.total_fee))
        return Decimal("0.00")

    def get_course_total_fee(self, obj):
        return self.format_decimal(self._course_fee_decimal(obj))

    def _slot_amount_decimal(self, obj):
        # New students: use Student.slot_amount
        if obj.student.slot_amount is not None:
            return Decimal(str(obj.student.slot_amount))

        # Old converted students: fallback to Application.slot_amount
        if obj.application and obj.application.slot_amount is not None:
            return Decimal(str(obj.application.slot_amount))

        return Decimal("0.00")

    def get_slot_amount(self, obj):
        return self.format_decimal(
            self._slot_amount_decimal(obj)
        )
    
    def get_discount_amount(self, obj):
        return self.format_decimal(
            obj.discount_amount
    )

    def get_discounted_fee(self, obj):

        slot_amount = self._slot_amount_decimal(obj)

        discounted_fee = (
            self._course_fee_decimal(obj)
            - slot_amount
            - Decimal(str(obj.discount_amount or 0))
        )

        return self.format_decimal(discounted_fee)

    def get_advance_amount(self, obj):
        return self.format_decimal(
            obj.advance_amount
        )


    def get_balance_fee(self, obj):

        slot_amount = self._slot_amount_decimal(obj)

        balance = (
            self._course_fee_decimal(obj)
            - slot_amount
            - Decimal(str(obj.discount_amount or 0))
            - Decimal(str(obj.advance_amount or 0))
        )

        return self.format_decimal(balance)
   

    # Student full name
    def get_student_full_name(self, obj):
        user = obj.student.profile.user
        return f"{user.first_name} {user.last_name}"

    # Total paid
    def get_total_paid(self, obj):

        payments = [
            p for p in obj.student.course_payments.all()
            if p.enrollment_id == obj.id
        ]

        total = sum(
            (p.amount_paid for p in payments),
            Decimal("0.00")
        )

        return self.format_decimal(total)
    
    # Pending fee
    def get_pending_fee(self, obj):

        slot_amount = self._slot_amount_decimal(obj)

        total_fee = (
            self._course_fee_decimal(obj)
            - slot_amount
            - Decimal(str(obj.discount_amount or 0))
        )

        paid = Decimal(self.get_total_paid(obj))

        return self.format_decimal(total_fee - paid)

    # Next due date
    def get_next_due_date(self, obj):
        # if not obj.installment_plan:
        #     return None

        next_installment = get_next_unpaid_installment_item(
            obj.student,
            obj.course,
            preferred_plan=obj.installment_plan,
        )

        if not next_installment:
            return None

        return get_installment_due_date_for_staff(
            obj.student,
            next_installment,
        )

    # Installment list
    def get_installment_list(self, obj):
        student = obj.student
        all_payments = list(student.course_payments.all())

        result = []

        for item in obj.student_installment_items.all():
            payments = [
                p for p in all_payments
                if p.installments_id == item.id
            ]

            total_paid = sum((p.amount_paid for p in payments), Decimal("0.00"))
            item_amount = Decimal(str(item.amount))

            if total_paid == 0:
                status = "Pending"
            elif total_paid < item_amount:
                status = "Partial"
            else:
                status = "Paid"

            first_payment = payments[0] if payments else None

            result.append({
                "id": item.id,
                "amount": self.format_decimal(item_amount),
                "status": status,
                "due_date": get_installment_due_date_for_staff(student, item),
                "paid_date": first_payment.payment_date if first_payment else None,
                "payment_method": first_payment.payment_method if first_payment else None,
                "total_paid": self.format_decimal(total_paid),
                "balance": self.format_decimal(item_amount - total_paid),
            })

        return result

class ClassListCreateSerializer(serializers.ModelSerializer):
    center_name    = serializers.CharField(source="center.name", read_only=True)
    sections_count = serializers.SerializerMethodField()

    class Meta:
        model  = Class
        fields = ["id", "name", "center", "center_name", "sections_count", "is_active", "created_at"]
        read_only_fields = ["id", "created_at"]

    def get_sections_count(self, obj):
        #  Only count sections with active batches
        return obj.sections.filter(
            batch__is_active=True,
            batch__end_date__gte=timezone.now().date()
        ).count()


class SectionSerializer(serializers.ModelSerializer):
    days = serializers.ListField(
        child=serializers.ChoiceField(choices=SectionDay.DAYS),
        write_only=True
    )
    days_display     = serializers.SerializerMethodField(read_only=True)
    course_title     = serializers.CharField(source="batch.course.title", read_only=True)
    batch_number     = serializers.CharField(source="batch.batch_number", read_only=True)
    duration_minutes = serializers.SerializerMethodField(read_only=True)
    students_count   = serializers.SerializerMethodField(read_only=True)
    is_active        = serializers.BooleanField(source="batch.is_active", read_only=True)

    class Meta:
        model  = Section
        fields = [
            "id",
            "class_obj",
            "batch",
            "start_time",
            "end_time",
            "students_count",
            "days",
            "days_display",
            "course_title",
            "batch_number",
            "duration_minutes",
            "is_active",
        ]

    def get_students_count(self, obj):
        return obj.batch.enrollments.count()
        

    def get_days_display(self, obj):
        day_order = {
            "mon": 1,
            "tue": 2,
            "wed": 3,
            "thu": 4,
            "fri": 5,
            "sat": 6,
            "sun": 7,
        }

        days = list(obj.days.values_list("day", flat=True))
        days.sort(key=lambda d: day_order[d])

        return days

    def get_duration_minutes(self, obj):
        from datetime import datetime, date
        start = datetime.combine(date.today(), obj.start_time)
        end   = datetime.combine(date.today(), obj.end_time)
        diff  = int((end - start).total_seconds() / 60)
        hours, mins = divmod(diff, 60)
        return f"{hours} hr {mins} min" if mins else f"{hours} hr"

    def validate_days(self, value):
        if not value:
            raise serializers.ValidationError("At least one day is required.")
        if len(value) != len(set(value)):
            raise serializers.ValidationError("Duplicate days are not allowed.")
        return value

    def validate(self, data):
        # 1. Time sanity check
        if data["start_time"] >= data["end_time"]:
            raise serializers.ValidationError("End time must be greater than start time.")

        class_obj  = data.get("class_obj")
        start_time = data.get("start_time")
        end_time   = data.get("end_time")
        days       = data.get("days", [])
        today      = timezone.now().date()

        #  Overlap check — only against ACTIVE, NON-EXPIRED batch sections
        qs = Section.objects.filter(
            class_obj=class_obj,
            start_time__lt=end_time,
            end_time__gt=start_time,
            batch__is_active=True,
            batch__end_date__gte=today,       # expired batch = free slot
        ).prefetch_related("days")

        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)

        for section in qs:
            existing_days = set(section.days.values_list("day", flat=True))
            conflict_days = set(days) & existing_days
            if conflict_days:
                raise serializers.ValidationError(
                    f"Time conflict on {', '.join(sorted(conflict_days))} — "
                    f"'{section.batch}' already runs {section.start_time:%H:%M} "
                    f"to {section.end_time:%H:%M} in this class."
                )

        return data

    @transaction.atomic
    def create(self, validated_data):
        days    = validated_data.pop("days")
        section = Section.objects.create(**validated_data)
        SectionDay.objects.bulk_create([
            SectionDay(section=section, day=day) for day in days
        ])
        return section

    @transaction.atomic
    def update(self, instance, validated_data):
        days = validated_data.pop("days", None)
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()
        if days is not None:
            instance.days.all().delete()
            SectionDay.objects.bulk_create([
                SectionDay(section=instance, day=day) for day in days
            ])
        return instance


class ClassDetailSerializer(serializers.ModelSerializer):
    center_name    = serializers.CharField(source="center.name", read_only=True)
    sections_count = serializers.SerializerMethodField()
    sections       = serializers.SerializerMethodField()

    class Meta:
        model  = Class
        fields = ["id", "name", "center", "center_name", "sections_count", "sections", "is_active", "created_at"]
        read_only_fields = ["id", "created_at"]

    def _get_filtered_sections_qs(self, obj):
        today   = timezone.now().date()
        request = self.context.get("request")

        qs = obj.sections.filter(
            batch__is_active=True,
            batch__end_date__gte=today
        ).select_related("batch__course").prefetch_related("days")

        if request:
            # 1. Course filter
            course_id = request.query_params.get("course")
            if course_id:
                qs = qs.filter(batch__course__id=course_id)

            # 2. Batch filter
            batch_id = request.query_params.get("batch")
            if batch_id:
                qs = qs.filter(batch__id=batch_id)

            # 3. Day filter  (mon, tue, wed...)
            day = request.query_params.get("day")
            if day:
                qs = qs.filter(days__day=day)

            # 4. Search (course title or batch number)
            search = request.query_params.get("search")
            if search:
                qs = qs.filter(
                    Q(batch__course__title__icontains=search) |
                    Q(batch__batch_number__icontains=search)
                )

        return qs

    def get_sections_count(self, obj):
        # filtered count ആണ് return ചെയ്യുന്നത്
        return self._get_filtered_sections_qs(obj).count()

    def get_sections(self, obj):
        qs = self._get_filtered_sections_qs(obj)
        return SectionSerializer(qs, many=True, context=self.context).data

from rest_framework import serializers
from decimal import Decimal


class StudentPaymentSerializer(serializers.ModelSerializer):
    student_id = serializers.IntegerField(source="student.id", read_only=True)
    student_code = serializers.CharField(source="student.student_id", read_only=True)
    student_name = serializers.SerializerMethodField()
    course_title = serializers.CharField(source="course.title", read_only=True)
    installment_plan = serializers.SerializerMethodField()
    total_fee = serializers.SerializerMethodField()
    paid_amount = serializers.SerializerMethodField()
    pending_amount = serializers.SerializerMethodField()
    next_due_date = serializers.SerializerMethodField()
    advance_amount = serializers.SerializerMethodField()
    balance_fee = serializers.SerializerMethodField()
    discount_amount = serializers.SerializerMethodField()
    discounted_fee = serializers.SerializerMethodField()
    slot_amount = serializers.SerializerMethodField()

    class Meta:
        model = StudentCourseEnrollment # aadyam student aayirunnu pinne validation error vannappo enrollment id yilekk maattana vendi ee model nn edukkunnatha
        fields = [
            "id",
            "student_code",
            "student_name",
            "student_id",
            "course_title",
            "installment_plan",
            "total_fee",
            "paid_amount",
            "pending_amount",
            "next_due_date",
            "advance_amount",
            "balance_fee",
            "discount_amount",
            "discounted_fee",
            "slot_amount"
        ]

    def format_decimal(self, value):
        return str(
            Decimal(str(value)).quantize(
                Decimal("0.00")
            )
        )

    def _course_fee_decimal(self, obj):
        if obj.course_fee is not None:
            return Decimal(str(obj.course_fee))
        if obj.course and getattr(obj.course, "total_fee", None) is not None:
            return Decimal(str(obj.course.total_fee))
        return Decimal("0.00")

    def _slot_amount_decimal(self, obj):
        if obj.student.slot_amount is not None:
            return Decimal(str(obj.student.slot_amount))

        # Fallback for old converted students
        if obj.application and obj.application.slot_amount is not None:
            return Decimal(str(obj.application.slot_amount))

        return Decimal("0.00")


    def get_slot_amount(self, obj):
        return self.format_decimal(
            self._slot_amount_decimal(obj)
        )
    def get_discount_amount(self, obj):
        return self.format_decimal(
            obj.discount_amount
        )


    def get_discounted_fee(self, obj):

        discounted_fee = (
            self._course_fee_decimal(obj)
            - self._slot_amount_decimal(obj)
            - Decimal(str(obj.discount_amount or 0))
        )

        return self.format_decimal(discounted_fee)
    
    # get student name
    def get_student_name(self, obj):
        user = obj.student.profile.user
        return f"{user.first_name} {user.last_name}"
    

    # def get_advance_amount(self, obj):
    #     enrollment = self.get_enrollment(obj)

    #     if not enrollment:
    #         return self.format_decimal(0)

    #     return self.format_decimal(
    #         enrollment.advance_amount
    #     )
    def get_advance_amount(self, obj):
        return self.format_decimal(
            obj.advance_amount
        )


    # def get_balance_fee(self, obj):
    #     enrollment = self.get_enrollment(obj)

    #     if not enrollment:
    #         return self.format_decimal(0)

    #     return self.format_decimal(
    #         enrollment.course.total_fee -
    #         enrollment.advance_amount
    #     )
    def get_balance_fee(self, obj):

        balance_fee = (
            self._course_fee_decimal(obj)
            - self._slot_amount_decimal(obj)
            - Decimal(str(obj.discount_amount or 0))
            - Decimal(str(obj.advance_amount or 0))
        )

        return self.format_decimal(balance_fee)
    
    # # Decimal formatter
    # def format_decimal(self, value):
    #     return str(Decimal(str(value)).quantize(Decimal("0.00")))

    # Cache enrollment
    # def get_enrollment(self, obj):
    #     if not hasattr(obj, "_cached_enrollment"):
    #         obj._cached_enrollment = obj.enrollments.first()
    #     return obj._cached_enrollment

    # Course title
    # def get_course_title(self, obj):
    #     enrollment = self.get_enrollment(obj)
    #     return getattr(enrollment.course, "title", None) if enrollment else None

    # Total fee
    # def get_total_fee(self, obj):
    #     enrollment = self.get_enrollment(obj)
    #     if enrollment:
    #         return self.format_decimal(
    #             getattr(enrollment.course, "total_fee", Decimal("0.00"))
    #         )
    #     return self.format_decimal(Decimal("0.00"))
    def get_total_fee(self, obj):
        return self.format_decimal(
            self._course_fee_decimal(obj)
        )

    # Paid amount
    # def get_paid_amount(self, obj):
    #     enrollment = self.get_enrollment(obj)

    #     if not enrollment:
    #         return self.format_decimal(Decimal("0.00"))

    #     payments = [
    #         p for p in obj.course_payments.all()
    #         if p.enrollment_id == enrollment.id
    #     ]

    #     total = sum((p.amount_paid for p in payments), Decimal("0.00"))

    #     return self.format_decimal(total)

    def get_paid_amount(self, obj):

        total = obj.payments.aggregate(
            total=Sum("amount_paid")
        )["total"] or Decimal("0.00")

        return self.format_decimal(total)
    def get_pending_amount(self, obj):

        total_fee = (
            self._course_fee_decimal(obj)
            - self._slot_amount_decimal(obj)
            - Decimal(str(obj.discount_amount or 0))
        )

        paid = Decimal(self.get_paid_amount(obj))

        return self.format_decimal(
            total_fee - paid
        )

    # Pending amount
    # def get_pending_amount(self, obj):
    #     total = Decimal(self.get_total_fee(obj))
    #     paid = Decimal(self.get_paid_amount(obj))
    #     return self.format_decimal(total - paid)

    # def get_pending_amount(self, obj):

    #     discounted_fee = (
    #         Decimal(str(obj.course.total_fee))
    #         - Decimal(str(obj.discount_amount or 0))
    #     )

    #     paid = Decimal(
    #         self.get_paid_amount(obj)
    #     )

    #     return self.format_decimal(
    #         discounted_fee - paid
    #     )
    # Installment plan
    # def get_installment_plan(self, obj):
    #     enrollment = self.get_enrollment(obj)
    #     if enrollment and enrollment.installment_plan:
    #         plan = enrollment.installment_plan
    #         return {
    #             "id": plan.id,
    #             "total_installments": plan.total_installments,
    #         }

    def get_installment_plan(self, obj):

        if not obj.installment_plan:
            return None

        return {
            "id": obj.installment_plan.id,
            "total_installments": obj.installment_plan.total_installments,
        }
        return None

    # Next due date
    # def get_next_due_date(self, obj):
    #     enrollment = self.get_enrollment(obj)
    #     if not enrollment or not enrollment.installment_plan:
    #         return None

    #     next_installment = get_next_unpaid_installment_item(
    #         obj,
    #         enrollment.course,
    #         preferred_plan=enrollment.installment_plan,
    #     )

    #     if not next_installment:
    #         return None

    #     return get_installment_due_date_for_staff(
    #         obj,
    #         next_installment,
    #     )

    def get_next_due_date(self, obj):

        next_installment = get_next_unpaid_installment_item(
            obj.student,
            obj.course,
            preferred_plan=obj.installment_plan,
        )

        if not next_installment:
            return None

        return get_installment_due_date_for_staff(
            obj.student,
            next_installment,
        )

class AcademicDashboardSerializer(serializers.Serializer):
    stats = serializers.DictField()
    charts = serializers.DictField()
    recent_interns = serializers.ListField()
    top_faculty = serializers.ListField()



class AvailableStudentSerializer(serializers.ModelSerializer):
    full_name = serializers.SerializerMethodField()
    email     = serializers.SerializerMethodField()
    center_name = serializers.SerializerMethodField()

    class Meta:
        model  = Student
        fields = ['id', 'student_id', 'full_name', 'email', 'center_name']

    def get_full_name(self, obj):
        return obj.get_full_name()

    def get_email(self, obj):
        return obj.profile.user.email

    def get_center_name(self, obj):
        return obj.center.name if obj.center else None


from decimal import Decimal
from django.db.models import Sum
from rest_framework import serializers

class StudentCourseSummarySerializer(serializers.ModelSerializer):
    course_name = serializers.CharField(source="course.title")
    enrollment_id = serializers.IntegerField(source="id")

    course_duration = serializers.SerializerMethodField()
    batch = serializers.SerializerMethodField()
    instructors = serializers.SerializerMethodField()
    course_status = serializers.SerializerMethodField()

    total_fee = serializers.SerializerMethodField()
    paid_amount = serializers.SerializerMethodField()
    pending_amount = serializers.SerializerMethodField()

    discount_amount = serializers.SerializerMethodField()
    discounted_fee = serializers.SerializerMethodField()

    registration_date = serializers.DateTimeField(
        source="student.created_at",
        format="%Y-%m-%d",
        read_only=True,
    )

    student_full_name = serializers.SerializerMethodField()
    phone_number = serializers.CharField(
        source="student.profile.phone_number",
        read_only=True,
    )

    place = serializers.SerializerMethodField()
    counsellor_name = serializers.SerializerMethodField()

    center = serializers.CharField(
        source="student.center.name",
        read_only=True,
    )

    course_starting_date = serializers.DateField(
        source="batch.start_date",
        read_only=True,
    )

    second_payment = serializers.SerializerMethodField()
    third_payment = serializers.SerializerMethodField()

    class_end_date = serializers.DateField(
        source="batch.end_date",
        read_only=True,
    )

    payment_status = serializers.SerializerMethodField()

    student_status = serializers.CharField(
        source="student.status",
        read_only=True,
    )




    class Meta:
        model = StudentCourseEnrollment
        fields = [
            "enrollment_id",

            "registration_date",
            "student_full_name",
            "phone_number",
            "place",
            "counsellor_name",

            "course_name",
            "center",

            "course_starting_date",
            "course_duration",

            "enrollment_date",

            "batch",
            "instructors",
            "course_status",

            "payment_plan_type",
            "custom_installments",

            "advance_amount",

            "total_fee",
            "discount_amount",
            "discounted_fee",
            "paid_amount",
            "pending_amount",

            "second_payment",
            "third_payment",

            "class_end_date",

            "payment_status",
            "student_status",
        ]

    def format_decimal(self, value):
        return str(Decimal(str(value)).quantize(Decimal("0.00")))

    def get_course_duration(self, obj):
        if not obj.batch:
            return None

        days = (obj.batch.end_date - obj.batch.start_date).days

        months = round(days / 30)

        return f"{months} Months"

    def get_batch(self, obj):
        if not obj.batch:
            return None

        return {
            "id": obj.batch.id,
            "batch_number": obj.batch.batch_number,
        }

    def get_instructors(self, obj):

        if not obj.batch:
            return []

        return [
            {
                "id": faculty.id,
                "name": faculty.get_full_name(),
            }
            for faculty in obj.batch.faculties.all()
        ]

    def get_course_status(self, obj):

        if not obj.batch:
            return "Unknown"

        if obj.batch.end_date < timezone.now().date():
            return "Completed"

        if obj.batch.start_date > timezone.now().date():
            return "Upcoming"

        return "Active"

    def get_total_fee(self, obj):
        return self.format_decimal(obj.effective_course_fee)
    
    def get_discount_amount(self, obj):
        return self.format_decimal(
            obj.discount_amount
        )


    def get_discounted_fee(self, obj):
        return self.format_decimal(obj.effective_discounted_fee)

    def get_paid_amount(self, obj):
        return self.format_decimal(obj.total_paid_amount)

    def get_pending_amount(self, obj):
        return self.format_decimal(obj.pending_balance)

    def get_student_full_name(self, obj):
        return obj.student.get_full_name()

    def get_place(self, obj):
        profile = obj.student.profile

        return getattr(profile, "place", None)

    def get_counsellor_name(self, obj):
        if obj.student.councellor:
            return obj.student.councellor.get_full_name()

        return None

    def _payment(self, obj, installment_number):
        installment = obj.student_installment_items.filter(
            installment_number=installment_number
        ).first()

        if not installment:
            return None

        paid = (
                installment.course_payments.aggregate(
                    total=Sum("amount_paid")
                )["total"]
                or Decimal("0.00")
        )

        return {
            "installment": installment_number,
            "amount": self.format_decimal(installment.amount),
            "paid": self.format_decimal(paid),
            "status": "Paid" if paid >= installment.amount else "Pending",
        }

    def get_second_payment(self, obj):
        return self._payment(obj, 2)

    def get_third_payment(self, obj):
        return self._payment(obj, 3)

    def get_payment_status(self, obj):
        discounted_fee = (
                Decimal(str(obj.course.total_fee))
                - Decimal(str(obj.discount_amount or 0))
        )

        paid = (
                obj.payments.aggregate(
                    total=Sum("amount_paid")
                )["total"]
                or Decimal("0.00")
        )

        if paid == 0:
            return "Unpaid"

        if paid >= discounted_fee:
            return "Paid"

        return "Partially Paid"




    

class StudentProfileDetailSerializer(serializers.ModelSerializer):

    student_name = serializers.SerializerMethodField()

    phone_number = serializers.CharField(
        source="profile.phone_number"
    )

    email = serializers.CharField(
        source="profile.user.email"
    )

    center = serializers.CharField(
        source="center.name",
        default=None
    )

    counsellor = serializers.SerializerMethodField()

    courses = StudentCourseSummarySerializer(
        source="enrollments",
        many=True,
        read_only=True,
    )

    class Meta:
        model = Student
        fields = [
            "id",
            "student_id",
            "student_name",
            "phone_number",
            "email",
            "center",
            "status",
            "counsellor",
            "courses",
        ]

    def get_student_name(self, obj):
        return obj.get_full_name()

    def get_counsellor(self, obj):

        counsellor = obj.councellor

        if not counsellor:
            return None

        return str(counsellor)


class BatchInformationSerializer(serializers.ModelSerializer):
    batch_status = serializers.SerializerMethodField()
    course_title = serializers.CharField(source="course.title")
    course_duration = serializers.SerializerMethodField()
    class_schedule = serializers.SerializerMethodField()
    next_class = serializers.SerializerMethodField()

    class Meta:
        model = Batch
        fields = [
            "id",
            "batch_number",
            "course_title",
            "course_duration",
            "start_date",
            "end_date",
            "batch_status",
            "class_schedule",
            "next_class",
        ]

    def get_batch_status(self, obj):
        today = date.today()

        if not obj.is_active:
            return "Inactive"

        if obj.end_date < today:
            return "Completed"

        return "Active"

    def get_course_duration(self, obj):
        days = (obj.end_date - obj.start_date).days

        months = days // 30

        if months <= 0:
            return f"{days} Days"

        return f"{months} Months"

    def get_class_schedule(self, obj):

        sections = (
            Section.objects.filter(batch=obj)
            .prefetch_related("days", "class_obj")
            .order_by("start_time")
        )

        data = []

        for section in sections:

            data.append({
                "section_id": section.id,
                "class_name": section.class_obj.name,
                "days": [d.get_day_display() for d in section.days.all()],
                "start_time": section.start_time.strftime("%I:%M %p"),
                "end_time": section.end_time.strftime("%I:%M %p"),
                "duration": SectionSerializer.get_duration_minutes(self, section),
            })

        return data

    def get_next_class(self, obj):

        day_map = {
            "mon": 0,
            "tue": 1,
            "wed": 2,
            "thu": 3,
            "fri": 4,
            "sat": 5,
            "sun": 6,
        }

        today = date.today()
        now = datetime.now().time()

        sections = Section.objects.filter(batch=obj).prefetch_related("days")

        nearest = None

        for section in sections:

            for day in section.days.all():

                target = day_map[day.day]
            
                diff = target - today.weekday()

                if diff < 0:
                    diff += 7

                next_date = today + timedelta(days=diff)

                if diff == 0 and section.start_time <= now:
                    next_date += timedelta(days=7)

                if nearest is None or next_date < nearest["date"]:

                    nearest = {
                        "date": next_date,
                        "day": day.get_day_display(),
                        "class_name": section.class_obj.name,
                        "start_time": section.start_time.strftime("%I:%M %p"),
                        "end_time": section.end_time.strftime("%I:%M %p"),
                    }

        return nearest


# complete payment report 
class PaymentReportSerializer(serializers.ModelSerializer):
    enrollment_id = serializers.IntegerField(source="id")
    student_id = serializers.CharField(source="student.id")
    student_code = serializers.CharField(source="student.student_id")
    student_name = serializers.CharField(source="student.get_full_name")

    phone_number = serializers.CharField(source="student.profile.phone_number")
    email = serializers.CharField(source="student.profile.user.email")

    course_id = serializers.IntegerField(source="course.id")
    course_title = serializers.CharField(source="course.title")

    batch_id = serializers.SerializerMethodField()
    batch_number = serializers.SerializerMethodField()

    payment_plan_type = serializers.SerializerMethodField()
    total_installments = serializers.SerializerMethodField()

    course_fee = serializers.SerializerMethodField()
    advance_amount = serializers.SerializerMethodField()
    balance_fee = serializers.SerializerMethodField()

    paid_amount = serializers.SerializerMethodField()
    pending_fee = serializers.SerializerMethodField()

    payment_status = serializers.SerializerMethodField()

    next_due_date = serializers.SerializerMethodField()

    last_payment_date = serializers.SerializerMethodField()
    last_payment_method = serializers.SerializerMethodField()

    discount_amount = serializers.SerializerMethodField()
    discounted_fee = serializers.SerializerMethodField()

    class Meta:
        model = StudentCourseEnrollment
        fields = [
            "enrollment_id",
            "student_id",
            "student_code",
            "student_name",
            "phone_number",
            "email",
            "course_id",
            "course_title",
            "batch_id",
            "batch_number",
            "payment_plan_type",
            "total_installments",
            "course_fee",
            "advance_amount",
            "balance_fee",
            "paid_amount",
            "pending_fee",
            "payment_status",
            "next_due_date",
            "last_payment_date",
            "last_payment_method",
            "enrollment_date",
            "discount_amount",
            "discounted_fee",
        ]
    def format_decimal(self, value):
        return str(Decimal(str(value)).quantize(Decimal("0.00")))

    def get_batch_id(self, obj):
        return obj.batch.id if obj.batch else None


    def get_batch_number(self, obj):
        return obj.batch.batch_number if obj.batch else None

    def get_discount_amount(self, obj):
        return self.format_decimal(
            obj.discount_amount
        )


    def get_discounted_fee(self, obj):
        return self.format_decimal(
            Decimal(str(obj.course.total_fee))
            - Decimal(str(obj.discount_amount or 0))
    )
    def get_payment_plan_type(self, obj):
        return obj.get_payment_plan_type_display()

    def get_total_installments(self, obj):

        if obj.payment_plan_type == "default_installment":
            if obj.installment_plan:
                return obj.installment_plan.total_installments
            return 0

        return obj.custom_installments

    # ---------------------------------------------------------
    # Amounts
    # ---------------------------------------------------------

    def get_course_fee(self, obj):
        return self.format_decimal(obj.effective_course_fee)

    def get_advance_amount(self, obj):
        return self.format_decimal(
            obj.advance_amount
        )

    def get_balance_fee(self, obj):
        return self.format_decimal(obj.effective_balance_fee)

    def get_paid_amount(self, obj):
        return self.format_decimal(obj.total_paid_amount)

    def get_pending_fee(self, obj):
        return self.format_decimal(obj.pending_balance)

    # ---------------------------------------------------------
    # Status
    # ---------------------------------------------------------

    def get_payment_status(self, obj):
        paid = obj.total_paid_amount
        discounted_fee = obj.effective_discounted_fee

        if paid <= Decimal("0.00"):
            return "Pending"

        if paid < discounted_fee:
            return "Partial"

        return "Paid"

    # ---------------------------------------------------------
    # Due Date
    # ---------------------------------------------------------

    def get_next_due_date(self, obj):
        # if not obj.installment_plan:
        #     return None

        next_installment = get_next_unpaid_installment_item(
            obj.student,
            obj.course,
            preferred_plan=obj.installment_plan,
        )

        if not next_installment:
            return None

        return get_installment_due_date_for_staff(
            obj.student,
            next_installment,
        )

    # ---------------------------------------------------------
    # Last Payment
    # ---------------------------------------------------------

    def get_last_payment_date(self, obj):

        payment = obj.payments.first()

        if payment:
            return payment.payment_date

        return None

    def get_last_payment_method(self, obj):

        payment = obj.payments.first()

        if payment:
            return payment.payment_method

        return None


class StudentAdmissionReceiptSerializer(serializers.Serializer):

    debit_id = serializers.IntegerField()
    credit_id = serializers.IntegerField()

    prepared_by = serializers.CharField(
        required=False,
        allow_blank=True,
    )

    recived_by = serializers.CharField(
        required=False,
        allow_blank=True,
    )

    bank_name = serializers.CharField(
        required=False,
        allow_blank=True,
        allow_null=True,
    )

    cheque_number = serializers.CharField(
        required=False,
        allow_blank=True,
        allow_null=True,
    )

    tax_rate = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        required=False,
        default=0,
    )

    remark = serializers.CharField(
        required=False,
        allow_blank=True,
    )

    description = serializers.CharField(
        required=False,
        allow_blank=True,
        allow_null=True,
    )