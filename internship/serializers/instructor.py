from rest_framework import serializers
from internship.models import *
from accounts.models import StaffProfile
from accounts.serializers.user import *
from internship.serializers.intern import TaskSubmissionAttachmentSerializer
from .internship_admin import StudentSerializer


class SimpleStaffProfileSerializer(serializers.ModelSerializer):
    user_email = serializers.CharField(source="user.email", read_only=True)
    full_name = serializers.SerializerMethodField()

    class Meta:
        model = StaffProfile
        fields = ["id", "user_email", "full_name"]

    def get_full_name(self, obj):
        return f"{obj.user.first_name} {obj.user.last_name}"


class CourseInstallmentSerializer(serializers.ModelSerializer):
    class Meta:
        model = CourseInstallment
        fields = [
            "id",
            "amount",
            "due_days_after_enrollment",
        ]


class CourseSerializer(serializers.ModelSerializer):
    department_name = serializers.CharField(
        source="department.name",
        read_only=True
    )
    installments = CourseInstallmentSerializer(
        many=True,
        required=False
    )

    sgst = serializers.SerializerMethodField()
    cgst = serializers.SerializerMethodField()
    total_tax_percentage = serializers.SerializerMethodField()
    enrolled_student_count = serializers.SerializerMethodField()
    class Meta:
        model = Course
        fields = [
            "id",
            "title",
            "description",
            "department",
            "department_name",
            "total_fee",
            # "number_of_installments",
            "installments",
            "created_at",
            "tax_settings",
            "sgst",
            "cgst",
            "total_tax_percentage",
            "enrolled_student_count",
        ]
        read_only_fields = ["created_at", "sgst", "cgst", "total_tax_percentage"]

    def get_enrolled_student_count(self, obj):
        return obj.enrollments.values("student").distinct().count()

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
        installments = data.get("installments", [])
        total_fee = data.get("total_fee", getattr(self.instance, "total_fee", None))

        if installments:
            total = sum(i["amount"] for i in installments)

            if total != total_fee:
                raise serializers.ValidationError(
                    "Sum of installment amounts must equal total_fee."
                )

            if self.instance is None:
                expected_count = data.get("number_of_installments")
            else:
                expected_count = data.get(
                    "number_of_installments",
                    self.instance.number_of_installments
                )

            if len(installments) != expected_count:
                raise serializers.ValidationError(
                    "Installment count must match number_of_installments."
                )

        return data

    def create(self, validated_data):
        installments_data = validated_data.pop("installments", [])
        course = Course.objects.create(**validated_data)

        for inst in installments_data:
            CourseInstallment.objects.create(
                course=course,
                **inst
            )

        return course

    def update(self, instance, validated_data):
        installments_data = validated_data.pop("installments", None)

        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()

        if installments_data is not None:
            # Hard reset installments (simple & predictable)
            instance.installments.all().delete()

            for inst in installments_data:
                CourseInstallment.objects.create(
                    course=instance,
                    **inst
                )

        return instance


class AssignedStaffCourseSerializer(serializers.ModelSerializer):
    staff = serializers.IntegerField(source="staff.id", read_only=True)
    staff_email = serializers.CharField(source="staff.user.email", read_only=True)
    staff_full_name = serializers.SerializerMethodField()
    course = serializers.IntegerField(source="course.id", read_only=True)
    course_title = serializers.CharField(source="course.title", read_only=True)

    class Meta:
        model = AssignedStaffCourse
        fields = [
            "id",
            "staff",
            "staff_email",
            "staff_full_name",
            "course",
            "course_title",
            "assigned_date",
        ]

    def get_staff_full_name(self, obj):
        return f"{obj.staff.user.first_name} {obj.staff.user.last_name}"




# ====== BULK CREATE SERIALIZER ======
class AssignedStaffCourseCreateSerializer(serializers.Serializer):
    course = serializers.PrimaryKeyRelatedField(queryset=Course.objects.all())
    staff_ids = serializers.ListField(
        child=serializers.IntegerField(),
        allow_empty=False
    )

    def validate(self, attrs):
        course = attrs["course"]
        staff_ids = attrs["staff_ids"]

        staff_qs = StaffProfile.objects.filter(id__in=staff_ids)
        found_ids = set(staff_qs.values_list("id", flat=True))

        #  Missing staff
        missing = [sid for sid in staff_ids if sid not in found_ids]
        if missing:
            raise serializers.ValidationError({
                "staff_ids": f"Staff ids not found: {missing}"
            })

        #  Staff already assigned to ANY course
        already_assigned = AssignedStaffCourse.objects.filter(
            staff__in=staff_qs
        ).values_list("staff_id", flat=True)

        already_assigned = list(set(already_assigned))
        if already_assigned:
            raise serializers.ValidationError({
                "staff_ids": f"These staff are already assigned to another course: {already_assigned}"
            })

        #  Validate internship job_type
        invalid = []
        for s in staff_qs:
            jd = getattr(s, "job_detail", None)
            if not jd or (jd.job_type or "").lower() != "internship":
                invalid.append(s.id)

        if invalid:
            raise serializers.ValidationError({
                "staff_ids": f"These staff are not internship staff: {invalid}"
            })

        attrs["staff_qs"] = staff_qs
        return attrs


    def create(self, validated_data):
        course = validated_data["course"]
        staff_qs = validated_data["staff_qs"]

        existing = AssignedStaffCourse.objects.filter(
            course=course, staff__in=staff_qs
        ).values_list("staff_id", flat=True)

        to_create = [
            AssignedStaffCourse(course=course, staff=sp)
            for sp in staff_qs if sp.id not in existing
        ]



        return AssignedStaffCourse.objects.bulk_create(to_create)


# ====== DETAIL SERIALIZER (GET/PUT/PATCH/DELETE) ======
class AssignedStaffCourseDetailSerializer(serializers.ModelSerializer):
    Staff_email = serializers.CharField(source="staff.user.email", read_only=True)
    course_details = CourseSerializer(source="course", read_only=True)
    
    class Meta:
        model = AssignedStaffCourse
        fields = ["id", "staff", "course", "assigned_date", "Staff_email", "course_details"]

    def validate(self, attrs):
        staff = attrs.get("staff", getattr(self.instance, "staff", None))
        course = attrs.get("course", getattr(self.instance, "course", None))

        jd = getattr(staff, "job_detail", None)
        if not jd or (jd.job_type or "").lower() != "internship":
            raise serializers.ValidationError({
                "staff": "Staff must have job_type 'internship'."
            })

        qs = AssignedStaffCourse.objects.filter(staff=staff, course=course)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)

        if qs.exists():
            raise serializers.ValidationError(
                "This staff is already assigned."
            )
        return attrs

# ====== Study Material Serializer ======
    
class StudyMaterialSerializer(serializers.ModelSerializer):

    class Meta:
        model = StudyMaterial
        fields = "__all__"

    def validate(self, attrs):
        # On partial updates, file and url are often omitted intentionally.
        # Preserve the existing source unless the caller explicitly replaces it.
        file = attrs.get("file", getattr(self.instance, "file", None))
        url = attrs.get("url", getattr(self.instance, "url", None))
        batches = attrs.get("batches")
        if batches is None and self.instance is not None:
            batches = list(self.instance.batches.all())

        if not file and not url:
            raise serializers.ValidationError(
                "Either file or url is required."
            )

        if not batches:
            raise serializers.ValidationError({
                "batches": "At least one batch is required."
            })

        # validate all batches belong same course
        courses = set(batch.course_id for batch in batches)

        if len(courses) > 1:
            raise serializers.ValidationError({
                "batches": "All batches must belong to same course."
            })

        return attrs

    def create(self, validated_data):

        batches = validated_data.pop("batches", [])

        # derive course from first batch
        first_batch = batches[0]
        validated_data["course"] = first_batch.course

        study_material = StudyMaterial.objects.create(
            **validated_data
        )

        study_material.batches.set(batches)

        return study_material

    def update(self, instance, validated_data):

        batches = validated_data.pop("batches", None)

        for attr, value in validated_data.items():
            setattr(instance, attr, value)

        # update course from batches
        if batches:
            instance.course = batches[0].course

        instance.save()

        if batches is not None:
            instance.batches.set(batches)

        return instance


class TaskAttachmentSerializer(serializers.ModelSerializer):
    class Meta:
        model = TaskAttachment
        fields = ['id', 'file']


class TaskAssignmentSerializer(serializers.ModelSerializer):
    staff = SimpleStaffProfileSerializer(read_only=True)
    student = StudentSerializer(read_only=True)

    class Meta:
        model = TaskAssignment
        fields = "__all__"
from internship.models import Task

class TaskSerializer(serializers.ModelSerializer):
    assigned_to = serializers.ListField(
        child=serializers.IntegerField(),
        write_only=True
    )

    assigned_to_ids = serializers.SerializerMethodField()
    total_student_count = serializers.SerializerMethodField()

    attachments = TaskAttachmentSerializer(many=True, read_only=True)
    status = serializers.SerializerMethodField()

    class Meta:
        model = Task
        fields = [
            'id', 'title', 'description',
            'start_date', 'due_date', 'status',
            'course', 'batch',
            'assigned_to', 'attachments',
            'total_student_count', 'assigned_to_ids'
        ]

    # ===== STATUS =====
    def get_status(self, obj):
        request = self.context.get("request")
        if not request:
            return None

        student_id = request.query_params.get("student")
        if not student_id:
            return None

        assignment = obj.assignments.filter(student_id=student_id).first()
        return assignment.status if assignment else None

    # ===== COUNT =====
    def get_total_student_count(self, obj):
        return obj.assigned_to.count()

    # ===== IDS =====
    def get_assigned_to_ids(self, obj):
        return list(obj.assigned_to.values_list('id', flat=True))

    # ===== CREATE =====
    def create(self, validated_data):
        student_ids = validated_data.pop('assigned_to', [])
        request = self.context['request']
        files = request.FILES.getlist('files')

        course = validated_data.get("course")
        batch = validated_data.get("batch")

        if not course:
            raise serializers.ValidationError({"course": "Course is required."})

        if not batch:
            raise serializers.ValidationError({"batch": "Batch is required."})

        # ✅ VALIDATE USING ENROLLMENT
        valid_enrollments = StudentCourseEnrollment.objects.filter(
            student_id__in=student_ids,
            course=course,
            batch=batch
        )

        valid_student_ids = valid_enrollments.values_list("student_id", flat=True)
        invalid_students = set(student_ids) - set(valid_student_ids)

        if invalid_students:
            raise serializers.ValidationError({
                "assigned_to": f"These students are not enrolled in this course/batch: {list(invalid_students)}"
            })

        with transaction.atomic():
            # create task
            task = Task.objects.create(**validated_data)

            # create assignments
            TaskAssignment.objects.bulk_create([
                TaskAssignment(task=task, student_id=sid)
                for sid in valid_student_ids
            ])

            # attachments
            for file in files:
                TaskAttachment.objects.create(task=task, file=file)

        return task

    # ===== UPDATE =====
    def update(self, instance, validated_data):
        student_ids = validated_data.pop('assigned_to', None)
        request = self.context['request']
        files = request.FILES.getlist('files')

        # update fields
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()

        if student_ids is not None:
            course = instance.course
            batch = instance.batch

            # ✅ VALIDATE USING ENROLLMENT
            valid_enrollments = StudentCourseEnrollment.objects.filter(
                student_id__in=student_ids,
                course=course,
                batch=batch
            )

            valid_student_ids = valid_enrollments.values_list("student_id", flat=True)
            invalid_students = set(student_ids) - set(valid_student_ids)

            if invalid_students:
                raise serializers.ValidationError({
                    "assigned_to": f"Invalid students for this batch/course: {list(invalid_students)}"
                })

            # replace assignments
            TaskAssignment.objects.filter(task=instance).delete()

            TaskAssignment.objects.bulk_create([
                TaskAssignment(task=instance, student_id=sid)
                for sid in valid_student_ids
            ])

        # attachments
        for file in files:
            TaskAttachment.objects.create(task=instance, file=file)

        return instance
class InstructorTaskDetailSerializer(serializers.ModelSerializer):
    staff_assignments = TaskAssignmentSerializer(
        many=True,
        read_only=True,
        source='assignments'   # <-- this is the fix
    )
    attachments = TaskAttachmentSerializer(many=True, read_only=True)

    class Meta:
        model = Task
        fields = [
            'id', 'title', 'description', 'start_date', 'due_date',
            'course', 'batch', 'attachments', 'staff_assignments'
        ]



from rest_framework import serializers
from django.utils import timezone

class InstructorSubmissionSerializer(serializers.ModelSerializer):
    title = serializers.CharField(source='assignment.task.title', read_only=True)
    status = serializers.CharField(source='assignment.status', read_only=True)
    student = serializers.SerializerMethodField()
    due_date = serializers.DateField(source='assignment.task.due_date', read_only=True)

    class Meta:
        model = TaskSubmission
        fields = [
            "id",
            "title",
            "student",
            "assignment",
            "submitted_at",
            "link",
            "response",
            "instructor_feedback",
            "reviewed_at",
            "due_date",
            "status",
        ]

    def get_student(self, obj):
        student = obj.assignment.student
        if student and student.profile and student.profile.user:
            user = student.profile.user
            return f"{user.first_name} {user.last_name}"
        return None
class InstructorSubmissionDetailSerializer(serializers.ModelSerializer):
    title = serializers.CharField(source='assignment.task.title', read_only=True)
    description = serializers.CharField(source='assignment.task.description', read_only=True)
    status = serializers.CharField(source='assignment.status', read_only=True)
    student = serializers.SerializerMethodField()
    due_date = serializers.DateField(source='assignment.task.due_date', read_only=True)

    attachments = TaskSubmissionAttachmentSerializer(many=True, read_only=True)

    class Meta:
        model = TaskSubmission
        fields = [
            "id",
            "title",
            "description",
            "student",
            "status",
            "assignment",
            "link",
            "response",
            "instructor_feedback",
            "attachments",
            "submitted_at",
            "reviewed_at",
            "due_date",
        ]

    def get_student(self, obj):
        student = obj.assignment.student
        if student and student.profile and student.profile.user:
            user = student.profile.user
            return f"{user.first_name} {user.last_name}"
        return None
class InstructorSubmissionReviewSerializer(serializers.ModelSerializer):
    # Map status and revision_due_date to the related assignment fields
    status = serializers.ChoiceField(
        choices=[("revision_required", "revision_required"), ("completed", "completed")],
        required=True,
        source="assignment.status",
    )
    revision_due_date = serializers.DateField(required=False, allow_null=True, source="assignment.revision_due_date")

    class Meta:
        model = TaskSubmission
        fields = [
            "id",
            "instructor_feedback",
            "reviewed_at",
            "status",
            "revision_due_date",
        ]

    def update(self, instance, validated_data):
        # Pop nested assignment data (if present)
        assignment_data = validated_data.pop("assignment", {})

        # update task submission fields
        instance.instructor_feedback = validated_data.get("instructor_feedback", instance.instructor_feedback)
        # ensure reviewed_at is a timezone-aware datetime (DateTimeField expects datetime)
        instance.reviewed_at = validated_data.get("reviewed_at", timezone.now())
        instance.save()

        # now update assignment if assignment data provided
        assignment = instance.assignment
        if assignment_data:
            new_status = assignment_data.get("status")
            if new_status is not None:
                assignment.status = new_status
                if new_status == "revision_required":
                    assignment.revision_due_date = assignment_data.get("revision_due_date", None)
                else:
                    assignment.revision_due_date = None
                assignment.save()

        return instance



class InternListSerializer(serializers.ModelSerializer):
    job_detail = JobDetailSerializer(read_only=True)
    tasks = serializers.SerializerMethodField()
    intern_name = serializers.SerializerMethodField()
    email = serializers.CharField(source="user.email", read_only=True)

    class Meta:
        model = StaffProfile
        fields = [
            'id',
            'intern_name',
            'email',
            'staff_email',
            'job_detail',
            'tasks',
        ]

    def get_intern_name(self, obj):
        return f"{obj.user.first_name} {obj.user.last_name}"
    def get_tasks(self, obj):
        total = obj.taskassignment_set.count()
        completed = obj.taskassignment_set.filter(status='completed').count()
        return {
            "completed": completed,
            "total": total
        }


class InternProfileSerializer(serializers.ModelSerializer):
    job_detail = JobDetailSerializer(read_only=True)
    documents = StaffDocumentSerializer(many=True, read_only=True)
    intern_name = serializers.SerializerMethodField()
    email = serializers.CharField(source="user.email", read_only=True)

    class Meta:
        model = StaffProfile
        fields = ['id','intern_name', 'email', 'phone_number', 'qulification', 'staff_email', 'profile_image', 'date_of_birth', 'address', 'job_detail', 'documents']

    def get_intern_name(self, obj):
        return f"{obj.user.first_name} {obj.user.last_name}"


from internship.serializers.intern import InternSectionSerializer

class FacultyClassSectionSerializer(serializers.ModelSerializer):
    center_name = serializers.CharField(source="center.name", read_only=True)
    sections = serializers.SerializerMethodField()

    class Meta:
        model = Class
        fields = ["id", "name", "center", "center_name", "sections"]

    def get_sections(self, obj):
        sections = getattr(obj, "faculty_sections", obj.sections.all())
        return InternSectionSerializer(
            sections, many=True, context=self.context
        ).data
    

# serializers.py

from rest_framework import serializers
from ..models import Test, TestSection, TestQuestion, QuestionOption


class QuestionOptionSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(required=False)

    class Meta:
        model = QuestionOption
        fields = ['id', 'label', 'option_text', 'is_correct']


class TestQuestionSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(required=False)
    options = QuestionOptionSerializer(many=True, required=False)

    class Meta:
        model = TestQuestion
        fields = [
            'id', 'question_text', 'marks', 'file',
            'order', 'word_limit', 'manual_evaluation', 'options'
        ]
        read_only_fields = ['file']


class TestSectionSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(required=False)
    questions = TestQuestionSerializer(many=True, required=False)

    class Meta:
        model = TestSection
        fields = [
            'id', 'name', 'section_type',
            'marks', 'duration_minutes', 'order', 'questions'
        ]


class TestSerializer(serializers.ModelSerializer):
    sections = TestSectionSerializer(many=True, required=False)

    class Meta:
        model = Test
        fields = [
            'id', 'name', 'test_type', 'course', 'batch',
            'duration_minutes', 'total_marks', 'instructions',
            'status', 'sections', 'created_at'
        ]
        read_only_fields = ['created_at', 'course']

    def validate_batch(self, batch):
        if not batch:
            raise serializers.ValidationError("Batch is required.")
        return batch

    # ─── CREATE ───────────────────────────────────────────
    def create(self, validated_data):
        sections_data = validated_data.pop('sections', [])
        test = Test.objects.create(**validated_data)
        self._create_sections(test, sections_data)
        return test

    # ─── UPDATE (Upsert) ──────────────────────────────────
    def update(self, instance, validated_data):
        sections_data = validated_data.pop('sections', None)

        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()

        if sections_data is not None:
            self._upsert_sections(instance, sections_data)

        return instance

    # ─── Helpers ──────────────────────────────────────────
    def _create_sections(self, test, sections_data):
        for section_data in sections_data:
            questions_data = section_data.pop('questions', [])
            section = TestSection.objects.create(test=test, **section_data)
            self._create_questions(section, questions_data)

    def _create_questions(self, section, questions_data):
        for question_data in questions_data:
            options_data = question_data.pop('options', [])
            question = TestQuestion.objects.create(section=section, **question_data)
            for option_data in options_data:
                QuestionOption.objects.create(question=question, **option_data)

    def _upsert_sections(self, test, sections_data):
        existing_ids = set(test.sections.values_list('id', flat=True))
        incoming_ids = set()

        for section_data in sections_data:
            questions_data = section_data.pop('questions', [])
            section_id = section_data.pop('id', None)

            if section_id and section_id in existing_ids:
                # UPDATE
                section = TestSection.objects.get(id=section_id)
                for attr, value in section_data.items():
                    setattr(section, attr, value)
                section.save()
                incoming_ids.add(section_id)
            else:
                # CREATE
                section = TestSection.objects.create(test=test, **section_data)
                incoming_ids.add(section.id)

            self._upsert_questions(section, questions_data)

        # DELETE removed sections
        TestSection.objects.filter(id__in=existing_ids - incoming_ids).delete()

    def _upsert_questions(self, section, questions_data):
        existing_ids = set(section.questions.values_list('id', flat=True))
        incoming_ids = set()

        for question_data in questions_data:
            options_data = question_data.pop('options', [])
            question_id = question_data.pop('id', None)

            if question_id and question_id in existing_ids:
                # UPDATE
                question = TestQuestion.objects.get(id=question_id)
                for attr, value in question_data.items():
                    setattr(question, attr, value)
                question.save()
                incoming_ids.add(question_id)
            else:
                # CREATE
                question = TestQuestion.objects.create(section=section, **question_data)
                incoming_ids.add(question.id)

            self._upsert_options(question, options_data)

        # DELETE removed questions + file cleanup
        for q in TestQuestion.objects.filter(id__in=existing_ids - incoming_ids):
            if q.file:
                q.file.delete(save=False)
            q.delete()

    def _upsert_options(self, question, options_data):
        existing_ids = set(question.options.values_list('id', flat=True))
        incoming_ids = set()

        for option_data in options_data:
            option_id = option_data.pop('id', None)

            if option_id and option_id in existing_ids:
                # UPDATE
                option = QuestionOption.objects.get(id=option_id)
                for attr, value in option_data.items():
                    setattr(option, attr, value)
                option.save()
                incoming_ids.add(option_id)
            else:
                # CREATE
                option = QuestionOption.objects.create(question=question, **option_data)
                incoming_ids.add(option.id)

        # DELETE removed options
        QuestionOption.objects.filter(id__in=existing_ids - incoming_ids).delete()

class TestAnswerEvaluationSerializer(serializers.ModelSerializer):

    class Meta:
        model = TestAnswer
        fields = [
            "id",
            "marks_awarded",
            "feedback"
        ]

    def validate(self, attrs):

        marks = attrs.get("marks_awarded")
        question_marks = self.instance.question.marks or 0

        if marks is not None and marks > question_marks:
            raise serializers.ValidationError({
                "marks_awarded": f"Maximum marks is {question_marks}"
            })

        return attrs



# serializers/instructor.py

from rest_framework import serializers
from ..models import ReportTemplate, TemplateSection, TemplateField
from ..constants import FIELD_CONFIG_DEFAULTS, FIELD_CONFIG_REQUIRED_KEYS


# ─────────────────────────────────────────
# READ Serializers (List & Detail)
# ─────────────────────────────────────────

class TemplateFieldReadSerializer(serializers.ModelSerializer):
    class Meta:
        model  = TemplateField
        fields = ['id', 'label', 'field_type', 'placeholder',
                  'is_required', 'order', 'config']


class TemplateSectionReadSerializer(serializers.ModelSerializer):
    fields      = TemplateFieldReadSerializer(many=True, read_only=True)
    field_count = serializers.SerializerMethodField()

    class Meta:
        model  = TemplateSection
        fields = ['id', 'title', 'order', 'field_count', 'fields']

    def get_field_count(self, obj):
        return obj.fields.count()


class ReportTemplateListSerializer(serializers.ModelSerializer):
    section_count = serializers.SerializerMethodField()

    class Meta:
        model  = ReportTemplate
        fields = ['id', 'name', 'description', 'course',
                  'is_active', 'section_count', 'created_at']

    def get_section_count(self, obj):
        return obj.sections.count()


class ReportTemplateDetailSerializer(serializers.ModelSerializer):
    sections      = TemplateSectionReadSerializer(many=True, read_only=True)
    section_count = serializers.SerializerMethodField()

    class Meta:
        model  = ReportTemplate
        fields = ['id', 'name', 'description', 'course', 'is_active',
                  'section_count', 'sections', 'created_at', 'updated_at']

    def get_section_count(self, obj):
        return obj.sections.count()


# ─────────────────────────────────────────
# WRITE Serializers (Create & Update)
# ─────────────────────────────────────────

class TemplateFieldWriteSerializer(serializers.ModelSerializer):
    class Meta:
        model  = TemplateField
        fields = ['label', 'field_type', 'order',
                  'is_required', 'placeholder', 'config']

    def validate(self, attrs):
        field_type = attrs.get('field_type')
        config     = attrs.get('config') or {}

        required_keys = FIELD_CONFIG_REQUIRED_KEYS.get(field_type, [])

        # ── 1. Required keys missing check ──────────────────────────
        missing = [k for k in required_keys if k not in config]
        if missing:
            # Auto-fill from defaults instead of error
            defaults = FIELD_CONFIG_DEFAULTS.get(field_type, {})
            for key in missing:
                config[key] = defaults[key]

        # ── 2. Invalid/extra keys check ─────────────────────────────
        if required_keys:  # only for typed fields
            invalid_keys = [k for k in config if k not in required_keys]
            if invalid_keys:
                raise serializers.ValidationError({
                    "config": f"Invalid config keys: {invalid_keys}. "
                              f"Allowed keys for '{field_type}': {required_keys}"
                })

        # ── 3. Type-specific value validation ───────────────────────
        if field_type == "rating":
            max_stars = config.get("max_stars", 5)
            if not isinstance(max_stars, int) or not (1 <= max_stars <= 10):
                raise serializers.ValidationError({
                    "config": "max_stars must be an integer between 1 and 10."
                })

        if field_type == "dropdown":
            options = config.get("options", [])
            if not isinstance(options, list) or len(options) == 0:
                raise serializers.ValidationError({
                    "config": "dropdown options must be a non-empty list."
                })

        if field_type in ("table", "checkbox_grid"):
            rows    = config.get("rows", [])
            columns = config.get("columns", [])
            if not isinstance(rows, list) or len(rows) == 0:
                raise serializers.ValidationError({
                    "config": "rows must be a non-empty list."
                })
            if not isinstance(columns, list) or len(columns) == 0:
                raise serializers.ValidationError({
                    "config": "columns must be a non-empty list."
                })

        attrs['config'] = config
        return attrs


class TemplateSectionWriteSerializer(serializers.ModelSerializer):
    fields = TemplateFieldWriteSerializer(many=True)

    class Meta:
        model  = TemplateSection
        fields = ['title', 'order', 'fields']


class ReportTemplateWriteSerializer(serializers.ModelSerializer):
    sections = TemplateSectionWriteSerializer(many=True)

    class Meta:
        model  = ReportTemplate
        fields = ['name', 'description', 'course', 'is_active', 'sections']

    # ── Validation ───────────────────────────────────────────────────
    def validate_sections(self, sections):
        if not sections:
            raise serializers.ValidationError("At least one section is required.")
        for section in sections:
            if not section.get('title', '').strip():
                raise serializers.ValidationError("Section title cannot be empty.")
            fields = section.get('fields', [])
            if not fields:
                raise serializers.ValidationError(
                    f"Section '{section['title']}' must have at least one field."
                )
            for field in fields:
                if not field.get('label', '').strip():
                    raise serializers.ValidationError("Field label cannot be empty.")
        return sections

    # ── Helpers ───────────────────────────────────────────────────────
    def _set_config_defaults(self, field_data):
        if not field_data.get('config'):
            field_data['config'] = FIELD_CONFIG_DEFAULTS.get(
                field_data['field_type'], {}
            )
        return field_data

    def _create_sections_and_fields(self, template, sections_data):
        for section_data in sections_data:
            fields_data = section_data.pop('fields', [])
            section = TemplateSection.objects.create(
                template=template, **section_data
            )
            for field_data in fields_data:
                field_data = self._set_config_defaults(field_data)
                TemplateField.objects.create(section=section, **field_data)

    # ── Create ────────────────────────────────────────────────────────
    def create(self, validated_data):
        sections_data = validated_data.pop('sections', [])
        template = ReportTemplate.objects.create(**validated_data)
        self._create_sections_and_fields(template, sections_data)
        return template

    # ── Update ────────────────────────────────────────────────────────
    def update(self, instance, validated_data):
        sections_data = validated_data.pop('sections', [])

        # Update template fields
        instance.name        = validated_data.get('name', instance.name)
        instance.description = validated_data.get('description', instance.description)
        instance.is_active   = validated_data.get('is_active', instance.is_active)
        instance.save()

        # Delete old sections & recreate
        instance.sections.all().delete()
        self._create_sections_and_fields(instance, sections_data)

        return instance

    # ── Response — return full detail after save ──────────────────────
    def to_representation(self, instance):
        return ReportTemplateDetailSerializer(instance).data



# # serializers.py

# from rest_framework import serializers
# from ..models import ReportTemplate, TemplateSection, TemplateField
# from ..constants import FIELD_CONFIG_DEFAULTS



# # ─────────────────────────────────────────
# # TemplateField
# # ─────────────────────────────────────────
# class TemplateFieldSerializer(serializers.ModelSerializer):

#     class Meta:
#         model  = TemplateField
#         fields = [
#             'id', 'label', 'field_type',
#             'placeholder', 'is_required',
#             'order', 'config',
#         ]

#     def validate(self, attrs):
#         field_type = attrs.get('field_type') or (
#             self.instance.field_type if self.instance else None
#         )
#         # Auto-set default config if not provided
#         if not attrs.get('config') and field_type in FIELD_CONFIG_DEFAULTS:
#             attrs['config'] = FIELD_CONFIG_DEFAULTS[field_type]
#         return attrs


# # ─────────────────────────────────────────
# # TemplateSection
# # ─────────────────────────────────────────
# class TemplateSectionSerializer(serializers.ModelSerializer):
#     fields = TemplateFieldSerializer(many=True, read_only=True)
#     field_count = serializers.SerializerMethodField()

#     class Meta:
#         model  = TemplateSection
#         fields = ['id', 'title', 'order', 'field_count', 'fields']

#     def get_field_count(self, obj):
#         return obj.fields.count()


# # ─────────────────────────────────────────
# # ReportTemplate — List (lightweight)
# # ─────────────────────────────────────────
# class ReportTemplateListSerializer(serializers.ModelSerializer):
#     section_count = serializers.SerializerMethodField()

#     class Meta:
#         model  = ReportTemplate
#         fields = [
#             'id', 'name', 'description',
#             'is_active', 'section_count', 'created_at',
#         ]

#     def get_section_count(self, obj):
#         return obj.sections.count()


# # ─────────────────────────────────────────
# # ReportTemplate — Detail (full nested)
# # ─────────────────────────────────────────
# class ReportTemplateDetailSerializer(serializers.ModelSerializer):
#     sections = TemplateSectionSerializer(many=True, read_only=True)
#     section_count = serializers.SerializerMethodField()

#     class Meta:
#         model  = ReportTemplate
#         fields = [
#             'id', 'name', 'description', 'course',
#             'is_active', 'section_count',
#             'created_at', 'updated_at', 'sections',
#         ]

#     def get_section_count(self, obj):
#         return obj.sections.count()


class ReportFieldValueSerializer(serializers.ModelSerializer):
    field_label = serializers.CharField(source='field.label', read_only=True)
    field_type = serializers.CharField(source='field.field_type', read_only=True)

    class Meta:
        model = ReportFieldValue
        fields = [
            'id',
            'field',
            'field_label',
            'field_type',
            'value',
        ]


class StudentReportSerializer(serializers.ModelSerializer):
    field_values = ReportFieldValueSerializer(many=True)
    student_name = serializers.CharField(source='student.get_full_name', read_only=True)
    batch_name = serializers.CharField(source='batch.batch_number', read_only=True)
    template_name = serializers.CharField(source='template.name', read_only=True)
    faculty_name = serializers.CharField(source='faculty.get_full_name', read_only=True)

    class Meta:
        model = StudentReport
        fields = [
            'id',
            'student',
            'student_name',
            'batch',
            'batch_name',
            'template',
            'template_name',
            'faculty',
            'faculty_name',
            # 'remarks',
            'submitted_at',
            'field_values',
        ]

    def validate(self, attrs):

        template = attrs.get(
            "template",
            getattr(self.instance, "template", None)
        )

        field_values = self.initial_data.get(
            "field_values",
            []
        )

        valid_field_ids = set(
            TemplateField.objects.filter(
                section__template=template
            ).values_list("id", flat=True)
        )

        incoming_field_ids = {
            item.get("field")
            for item in field_values
        }

        invalid_fields = (
            incoming_field_ids - valid_field_ids
        )

        if invalid_fields:

            raise serializers.ValidationError({
                "field_values":
                    f"Invalid fields for this template: "
                    f"{list(invalid_fields)}"
            })

        return attrs
    def update(self, instance, validated_data):

        field_values_data = validated_data.pop(
            'field_values',
            []
        )

        for attr, value in validated_data.items():
            setattr(instance, attr, value)

        instance.save()

        for item in field_values_data:

            field = item.get("field")
            value = item.get("value")

            ReportFieldValue.objects.update_or_create(
                report=instance,
                field=field,
                defaults={
                    "value": value
                }
            )

        return instance

    def create(self, validated_data):

        field_values_data = validated_data.pop('field_values')
        request = self.context.get('request')
        faculty = request.user.staff_profile.faculty_profile
        report = StudentReport.objects.create(faculty=faculty, **validated_data)

        for item in field_values_data:
            ReportFieldValue.objects.create(report=report, **item)
        return report
