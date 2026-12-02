from datetime import timedelta
from decimal import Decimal

from django.utils import timezone
from rest_framework import serializers

from accounts.models import StaffProfile
from project_management.models import ProjectManagement, ProjectMember, Task, TaskAssign

from ..models import AssetAssignment, ExitHandover, ExitRequest
from .asset_management import AssetAssignmentSerializer


def _get_job_detail(staff):
    return getattr(staff, "job_detail", None)


class ExitHandoverSerializer(serializers.ModelSerializer):
    project_name = serializers.CharField(source="project.project_name", read_only=True, default=None)
    task_name = serializers.CharField(source="task.task_name", read_only=True, default=None)
    handover_to_name = serializers.SerializerMethodField()
    handover_to_email = serializers.EmailField(source="handover_to.user.email", read_only=True, default=None)
    status_display = serializers.CharField(source="get_status_display", read_only=True)

    class Meta:
        model = ExitHandover
        fields = [
            "id",
            "exit_request",
            "title",
            "project",
            "project_name",
            "task",
            "task_name",
            "handover_to",
            "handover_to_name",
            "handover_to_email",
            "status",
            "status_display",
            "notes",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "exit_request", "created_at", "updated_at"]

    def get_handover_to_name(self, obj):
        if not obj.handover_to:
            return None
        return obj.handover_to.get_full_name()

    def validate(self, attrs):
        exit_request = self.context.get("exit_request") or (
            self.instance.exit_request if self.instance else None
        )
        handover_to = attrs.get("handover_to", self.instance.handover_to if self.instance else None)
        project = attrs.get("project", self.instance.project if self.instance else None)
        task = attrs.get("task", self.instance.task if self.instance else None)

        if exit_request and handover_to and handover_to.pk == exit_request.staff_id:
            raise serializers.ValidationError(
                {"handover_to": "Cannot assign handover to the exiting employee themselves."}
            )

        if task and project and task.project_id and task.project_id != project.pk:
            raise serializers.ValidationError(
                {"task": "Selected task does not belong to the selected project."}
            )

        return attrs


class ExitRequestListSerializer(serializers.ModelSerializer):
    staff_name = serializers.SerializerMethodField()
    staff_email = serializers.EmailField(source="staff.user.email", read_only=True)
    employee_id = serializers.SerializerMethodField()
    department = serializers.SerializerMethodField()
    role = serializers.SerializerMethodField()
    exit_type_display = serializers.CharField(source="get_exit_type_display", read_only=True)
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    settlement_status_display = serializers.CharField(
        source="get_settlement_status_display", read_only=True
    )
    days_remaining = serializers.IntegerField(read_only=True)
    notice_status = serializers.CharField(read_only=True)
    net_settlement = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)
    pending_handovers_count = serializers.SerializerMethodField()
    unreturned_assets_count = serializers.SerializerMethodField()
    has_experience_certificate = serializers.SerializerMethodField()

    class Meta:
        model = ExitRequest
        fields = [
            "id",
            "staff",
            "staff_name",
            "staff_email",
            "employee_id",
            "department",
            "role",
            "exit_type",
            "exit_type_display",
            "resignation_date",
            "status",
            "status_display",
            "notice_period_days",
            "last_working_day",
            "days_remaining",
            "notice_status",
            "assets_cleared",
            "unreturned_assets_count",
            "pending_handovers_count",
            "settlement_status",
            "settlement_status_display",
            "net_settlement",
            "has_experience_certificate",
            "created_at",
            "updated_at",
        ]

    def get_staff_name(self, obj):
        return obj.staff.get_full_name()

    def get_employee_id(self, obj):
        job_detail = _get_job_detail(obj.staff)
        return job_detail.employee_id if job_detail else None

    def get_department(self, obj):
        job_detail = _get_job_detail(obj.staff)
        if job_detail and job_detail.department:
            return job_detail.department.name
        return None

    def get_role(self, obj):
        job_detail = _get_job_detail(obj.staff)
        return job_detail.role if job_detail else None

    def get_pending_handovers_count(self, obj):
        if hasattr(obj, "prefetched_handovers"):
            return sum(1 for h in obj.prefetched_handovers if h.status == "pending")
        return obj.handovers.filter(status="pending").count()

    def get_unreturned_assets_count(self, obj):
        return AssetAssignment.objects.filter(staff=obj.staff, status="assigned").count()

    def get_has_experience_certificate(self, obj):
        return obj.experience_certificate_id is not None


class ExitRequestDetailSerializer(ExitRequestListSerializer):
    created_by_name = serializers.SerializerMethodField()
    reviewed_by_name = serializers.SerializerMethodField()
    assets_cleared_by_name = serializers.SerializerMethodField()
    completed_by_name = serializers.SerializerMethodField()
    handovers = ExitHandoverSerializer(many=True, read_only=True)
    asset_clearance_summary = serializers.SerializerMethodField()
    active_projects_summary = serializers.SerializerMethodField()
    experience_certificate_summary = serializers.SerializerMethodField()

    class Meta(ExitRequestListSerializer.Meta):
        fields = ExitRequestListSerializer.Meta.fields + [
            "reason",
            "remarks",
            "created_by",
            "created_by_name",
            "reviewed_by",
            "reviewed_by_name",
            "reviewed_at",
            "assets_cleared_by",
            "assets_cleared_by_name",
            "assets_cleared_at",
            "asset_clearance_notes",
            "pending_salary",
            "bonus_or_other_dues",
            "deductions",
            "settlement_paid_date",
            "settlement_notes",
            "experience_certificate",
            "experience_certificate_summary",
            "completed_by",
            "completed_by_name",
            "completed_at",
            "handovers",
            "asset_clearance_summary",
            "active_projects_summary",
        ]

    def _user_display(self, user):
        if not user:
            return None
        return user.get_full_name() or user.email

    def get_created_by_name(self, obj):
        return self._user_display(obj.created_by)

    def get_reviewed_by_name(self, obj):
        return self._user_display(obj.reviewed_by)

    def get_assets_cleared_by_name(self, obj):
        return self._user_display(obj.assets_cleared_by)

    def get_completed_by_name(self, obj):
        return self._user_display(obj.completed_by)

    def get_asset_clearance_summary(self, obj):
        unreturned = list(obj.get_unreturned_assignments())
        damaged_or_lost = list(obj.get_damaged_or_lost_assignments())
        return {
            "assets_cleared": obj.assets_cleared,
            "unreturned_count": len(unreturned),
            "unreturned_assets": AssetAssignmentSerializer(unreturned, many=True).data,
            "damaged_or_lost_count": len(damaged_or_lost),
            "damaged_or_lost_assets": AssetAssignmentSerializer(damaged_or_lost, many=True).data,
        }

    def get_active_projects_summary(self, obj):
        user = obj.staff.user
        active_memberships = list(
            ProjectMember.objects.filter(member__user=user, is_active=True)
            .select_related("project")
            .order_by("project__project_name")
        )
        active_tasks = list(
            TaskAssign.objects.filter(assigned_to__member__user=user)
            .exclude(task__status="completed")
            .select_related("task", "task__project")
            .order_by("task__end_date")
        )
        return {
            "active_projects": [
                {
                    "project_member_id": pm.id,
                    "project_id": pm.project_id,
                    "project_name": pm.project.project_name,
                    "status": pm.status,
                }
                for pm in active_memberships
            ],
            "open_tasks": [
                {
                    "task_id": ta.task_id,
                    "task_name": ta.task.task_name,
                    "project_id": ta.task.project_id,
                    "project_name": ta.task.project.project_name if ta.task.project else None,
                    "status": ta.task.status,
                    "end_date": ta.task.end_date,
                }
                for ta in active_tasks
            ],
        }

    def get_experience_certificate_summary(self, obj):
        cert = obj.experience_certificate
        if not cert:
            return None
        return {
            "id": cert.id,
            "certificate_number": cert.certificate_number,
            "certificate_type": cert.certificate_type,
            "issue_date": cert.issue_date,
            "start_date": cert.start_date,
            "end_date": cert.end_date,
            "designation": cert.designation,
            "department": cert.department,
        }


class ExitRequestCreateSerializer(serializers.ModelSerializer):
    staff = serializers.PrimaryKeyRelatedField(
        queryset=StaffProfile.objects.all(),
        required=False,
    )
    resignation_date = serializers.DateField(required=False, default=timezone.localdate)
    notice_period_days = serializers.IntegerField(required=False, default=30, min_value=0)

    class Meta:
        model = ExitRequest
        fields = [
            "staff",
            "exit_type",
            "resignation_date",
            "reason",
            "notice_period_days",
        ]


class ExitRequestUpdateSerializer(serializers.ModelSerializer):
    notice_period_days = serializers.IntegerField(required=False, min_value=0)

    class Meta:
        model = ExitRequest
        fields = [
            "resignation_date",
            "reason",
            "notice_period_days",
            "last_working_day",
            "remarks",
        ]


class ExitReviewSerializer(serializers.Serializer):
    ACTION_CHOICES = (
        ("approve", "Approve"),
        ("reject", "Reject"),
    )

    action = serializers.ChoiceField(choices=ACTION_CHOICES)
    notice_period_days = serializers.IntegerField(required=False, min_value=0)
    last_working_day = serializers.DateField(required=False, allow_null=True)
    remarks = serializers.CharField(required=False, allow_blank=True, allow_null=True)

    def validate(self, attrs):
        exit_request = self.context.get("exit_request")
        if attrs["action"] == "approve" and attrs.get("last_working_day") and exit_request:
            if attrs["last_working_day"] < exit_request.resignation_date:
                raise serializers.ValidationError(
                    {"last_working_day": "Last working day cannot be earlier than resignation date."}
                )
        return attrs


class ExitWithdrawSerializer(serializers.Serializer):
    remarks = serializers.CharField(required=False, allow_blank=True, allow_null=True)


class ExitAssetClearanceSerializer(serializers.Serializer):
    assets_cleared = serializers.BooleanField(default=True)
    asset_clearance_notes = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    force = serializers.BooleanField(required=False, default=False)


class ExitSettlementSerializer(serializers.ModelSerializer):
    pending_salary = serializers.DecimalField(
        max_digits=10, decimal_places=2, required=False, min_value=Decimal("0.00")
    )
    bonus_or_other_dues = serializers.DecimalField(
        max_digits=10, decimal_places=2, required=False, min_value=Decimal("0.00")
    )
    deductions = serializers.DecimalField(
        max_digits=10, decimal_places=2, required=False, min_value=Decimal("0.00")
    )

    class Meta:
        model = ExitRequest
        fields = [
            "pending_salary",
            "bonus_or_other_dues",
            "deductions",
            "settlement_status",
            "settlement_paid_date",
            "settlement_notes",
        ]


class ExitCertificateIssueSerializer(serializers.Serializer):
    force = serializers.BooleanField(required=False, default=False)


class ExitCompleteSerializer(serializers.Serializer):
    deactivate_user = serializers.BooleanField(required=False, default=True)
    force = serializers.BooleanField(required=False, default=False)
    remarks = serializers.CharField(required=False, allow_blank=True, allow_null=True)
