from django.utils import timezone
from rest_framework import serializers

from accounts.models import StaffProfile
from ..models import AssetAssignment, CompanyAsset


def _get_staff_employee_id(staff):
    job_detail = getattr(staff, "job_detail", None)
    return job_detail.employee_id if job_detail else None


class AssetAssignmentSerializer(serializers.ModelSerializer):
    asset_code = serializers.CharField(source="asset.asset_code", read_only=True)
    asset_name = serializers.CharField(source="asset.name", read_only=True)
    asset_category = serializers.CharField(source="asset.category", read_only=True)
    staff_name = serializers.SerializerMethodField()
    staff_email = serializers.EmailField(source="staff.user.email", read_only=True)
    employee_id = serializers.SerializerMethodField()
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    assigned_by_name = serializers.SerializerMethodField()

    class Meta:
        model = AssetAssignment
        fields = [
            "id",
            "asset",
            "asset_code",
            "asset_name",
            "asset_category",
            "staff",
            "staff_name",
            "staff_email",
            "employee_id",
            "assigned_date",
            "returned_date",
            "status",
            "status_display",
            "assigned_by",
            "assigned_by_name",
            "notes",
            "created_at",
            "updated_at",
        ]

    def get_staff_name(self, obj):
        return obj.staff.get_full_name()

    def get_employee_id(self, obj):
        return _get_staff_employee_id(obj.staff)

    def get_assigned_by_name(self, obj):
        if not obj.assigned_by:
            return None
        return obj.assigned_by.get_full_name() or obj.assigned_by.email


class CompanyAssetListSerializer(serializers.ModelSerializer):
    category_display = serializers.CharField(source="get_category_display", read_only=True)
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    current_assignment = serializers.SerializerMethodField()

    class Meta:
        model = CompanyAsset
        fields = [
            "id",
            "asset_code",
            "name",
            "category",
            "category_display",
            "serial_number",
            "status",
            "status_display",
            "purchase_date",
            "notes",
            "current_assignment",
            "created_at",
            "updated_at",
        ]

    def get_current_assignment(self, obj):
        if hasattr(obj, "active_assignments"):
            assignment = obj.active_assignments[0] if obj.active_assignments else None
        else:
            assignment = (
                obj.assignments.filter(status="assigned")
                .select_related("staff__user")
                .first()
            )
        if not assignment:
            return None
        return {
            "assignment_id": assignment.id,
            "staff_id": assignment.staff_id,
            "staff_name": assignment.staff.get_full_name(),
            "assigned_date": assignment.assigned_date,
        }


class CompanyAssetDetailSerializer(CompanyAssetListSerializer):
    assignments = AssetAssignmentSerializer(many=True, read_only=True)

    class Meta(CompanyAssetListSerializer.Meta):
        fields = CompanyAssetListSerializer.Meta.fields + ["assignments"]


class CompanyAssetWriteSerializer(serializers.ModelSerializer):
    class Meta:
        model = CompanyAsset
        fields = [
            "id",
            "asset_code",
            "name",
            "category",
            "serial_number",
            "status",
            "purchase_date",
            "notes",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def validate_serial_number(self, value):
        if value is not None:
            stripped = value.strip()
            return stripped or None
        return None

    def validate_status(self, value):
        if value == "assigned" and (
            not self.instance or self.instance.status != "assigned"
        ):
            raise serializers.ValidationError(
                "Assets can only be marked as 'assigned' via the assign endpoint."
            )
        return value

    def validate(self, attrs):
        if self.instance and "status" in attrs:
            has_active_assignment = (
                self.instance.status == "assigned"
                or self.instance.assignments.filter(status="assigned").exists()
            )
            if has_active_assignment and attrs["status"] != "assigned":
                raise serializers.ValidationError(
                    {
                        "status": (
                            "Cannot manually change status of an assigned asset. "
                            "Use the return endpoint instead."
                        )
                    }
                )
        return attrs


class AssetAssignSerializer(serializers.Serializer):
    staff = serializers.PrimaryKeyRelatedField(queryset=StaffProfile.objects.all())
    assigned_date = serializers.DateField(required=False, default=timezone.localdate)
    notes = serializers.CharField(required=False, allow_blank=True, allow_null=True)


class AssetReturnSerializer(serializers.Serializer):
    RETURN_STATUS_CHOICES = (
        ("returned", "Returned"),
        ("damaged", "Damaged"),
        ("lost", "Lost"),
    )

    status = serializers.ChoiceField(choices=RETURN_STATUS_CHOICES, default="returned")
    returned_date = serializers.DateField(required=False, default=timezone.localdate)
    notes = serializers.CharField(required=False, allow_blank=True, allow_null=True)
