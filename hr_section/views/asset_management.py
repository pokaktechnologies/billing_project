from django.db import transaction
from django.db.models import Prefetch
from django.shortcuts import get_object_or_404
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, generics, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import StaffProfile
from accounts.permissions import HasModulePermission
from ..models import AssetAssignment, CompanyAsset
from ..serializers import (
    AssetAssignmentSerializer,
    AssetAssignSerializer,
    AssetReturnSerializer,
    CompanyAssetDetailSerializer,
    CompanyAssetListSerializer,
    CompanyAssetWriteSerializer,
)


ASSET_PERMISSIONS = [IsAuthenticated, HasModulePermission]

RETURN_STATUS_TO_ASSET_STATUS = {
    "returned": "available",
    "damaged": "damaged",
    "lost": "lost",
}


def _asset_detail_queryset():
    return CompanyAsset.objects.prefetch_related(
        Prefetch(
            "assignments",
            queryset=AssetAssignment.objects.select_related(
                "staff__user",
                "staff__job_detail",
                "assigned_by",
            ).order_by("-assigned_date", "-created_at"),
        ),
        Prefetch(
            "assignments",
            queryset=AssetAssignment.objects.filter(status="assigned").select_related("staff__user"),
            to_attr="active_assignments",
        ),
    )


class CompanyAssetListCreateView(generics.ListCreateAPIView):
    """
    GET  /hr/assets/  — List all company assets (filter by status, category, search)
    POST /hr/assets/  — Create a new company asset
    """

    permission_classes = ASSET_PERMISSIONS
    required_module = "hr_asset_management"
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ["status", "category"]
    search_fields = ["asset_code", "name", "serial_number", "notes"]
    ordering_fields = ["created_at", "updated_at", "purchase_date", "name", "asset_code"]
    ordering = ["-created_at"]

    def get_queryset(self):
        return CompanyAsset.objects.prefetch_related(
            Prefetch(
                "assignments",
                queryset=AssetAssignment.objects.filter(status="assigned").select_related("staff__user"),
                to_attr="active_assignments",
            )
        )

    def get_serializer_class(self):
        if self.request.method == "POST":
            return CompanyAssetWriteSerializer
        return CompanyAssetListSerializer

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        asset = serializer.save()
        detail = _asset_detail_queryset().get(pk=asset.pk)
        return Response(
            CompanyAssetDetailSerializer(detail, context=self.get_serializer_context()).data,
            status=status.HTTP_201_CREATED,
        )


class CompanyAssetCodeGeneratorView(APIView):
    """GET /hr/assets/generate-code/ — Generate the next human-readable asset code."""

    permission_classes = ASSET_PERMISSIONS
    required_module = "hr_asset_management"

    def get(self, request):
        prefix = "AST-"
        latest_number = 1000

        for asset_code in CompanyAsset.objects.filter(
            asset_code__startswith=prefix
        ).values_list("asset_code", flat=True):
            suffix = asset_code[len(prefix):]
            if suffix.isdigit():
                latest_number = max(latest_number, int(suffix))

        return Response(
            {
                "status": "1",
                "message": "Success",
                "asset_code": f"{prefix}{latest_number + 1}",
            },
            status=status.HTTP_200_OK,
        )


class CompanyAssetDetailView(generics.RetrieveUpdateDestroyAPIView):
    """
    GET    /hr/assets/<pk>/  — View asset details & assignment history
    PATCH  /hr/assets/<pk>/  — Update asset fields
    DELETE /hr/assets/<pk>/  — Delete asset (blocked if currently assigned)
    """

    permission_classes = ASSET_PERMISSIONS
    required_module = "hr_asset_management"
    http_method_names = ["get", "patch", "delete", "head", "options"]

    def get_queryset(self):
        return _asset_detail_queryset()

    def get_serializer_class(self):
        if self.request.method == "PATCH":
            return CompanyAssetWriteSerializer
        return CompanyAssetDetailSerializer

    def partial_update(self, request, *args, **kwargs):
        instance = self.get_object()
        serializer = self.get_serializer(instance, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        detail = _asset_detail_queryset().get(pk=instance.pk)
        return Response(
            CompanyAssetDetailSerializer(detail, context=self.get_serializer_context()).data,
            status=status.HTTP_200_OK,
        )

    def destroy(self, request, *args, **kwargs):
        asset = self.get_object()
        if asset.status == "assigned" or asset.assignments.filter(status="assigned").exists():
            return Response(
                {"detail": "Cannot delete an asset that is currently assigned to a staff member."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        asset.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class CompanyAssetAssignView(APIView):
    """
    POST /hr/assets/<pk>/assign/ — Assign an available asset to a StaffProfile.
    """

    permission_classes = ASSET_PERMISSIONS
    required_module = "hr_asset_management"

    def post(self, request, pk):
        serializer = AssetAssignSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        with transaction.atomic():
            asset = get_object_or_404(CompanyAsset.objects.select_for_update(), pk=pk)

            if asset.status != "available":
                return Response(
                    {"detail": f"Asset cannot be assigned because its current status is '{asset.status}'."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if asset.assignments.filter(status="assigned").exists():
                return Response(
                    {"detail": "Asset already has an active assignment."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            assignment = AssetAssignment.objects.create(
                asset=asset,
                staff=serializer.validated_data["staff"],
                assigned_date=serializer.validated_data["assigned_date"],
                status="assigned",
                assigned_by=request.user,
                notes=serializer.validated_data.get("notes"),
            )
            asset.status = "assigned"
            asset.save(update_fields=["status", "updated_at"])

        assignment = AssetAssignment.objects.select_related(
            "asset", "staff__user", "staff__job_detail", "assigned_by"
        ).get(pk=assignment.pk)
        return Response(AssetAssignmentSerializer(assignment).data, status=status.HTTP_201_CREATED)


class AssetAssignmentReturnView(APIView):
    """
    POST /hr/assets/assignments/<assignment_id>/return/ — Mark assignment returned/damaged/lost.
    """

    permission_classes = ASSET_PERMISSIONS
    required_module = "hr_asset_management"

    def post(self, request, assignment_id):
        serializer = AssetReturnSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        with transaction.atomic():
            assignment = get_object_or_404(
                AssetAssignment.objects.select_related("asset").select_for_update(),
                pk=assignment_id,
            )

            if assignment.status != "assigned":
                return Response(
                    {"detail": f"Assignment is already closed with status '{assignment.status}'."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            returned_date = serializer.validated_data["returned_date"]
            if returned_date < assignment.assigned_date:
                return Response(
                    {"returned_date": ["Returned date cannot be earlier than assigned date."]},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            new_status = serializer.validated_data["status"]
            assignment.status = new_status
            assignment.returned_date = returned_date
            if "notes" in serializer.validated_data and serializer.validated_data["notes"] is not None:
                assignment.notes = serializer.validated_data["notes"]
            assignment.save(update_fields=["status", "returned_date", "notes", "updated_at"])

            asset = CompanyAsset.objects.select_for_update().get(pk=assignment.asset_id)
            asset.status = RETURN_STATUS_TO_ASSET_STATUS[new_status]
            asset.save(update_fields=["status", "updated_at"])

        assignment = AssetAssignment.objects.select_related(
            "asset", "staff__user", "staff__job_detail", "assigned_by"
        ).get(pk=assignment.pk)
        return Response(AssetAssignmentSerializer(assignment).data, status=status.HTTP_200_OK)


class AssetAssignmentListView(generics.ListAPIView):
    """
    GET /hr/assets/assignments/ — Full assignment history (filter by staff, asset, status).
    """

    permission_classes = ASSET_PERMISSIONS
    required_module = "hr_asset_management"
    serializer_class = AssetAssignmentSerializer
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ["staff", "asset", "status"]
    search_fields = [
        "asset__asset_code",
        "asset__name",
        "staff__user__first_name",
        "staff__user__last_name",
        "staff__user__email",
        "staff__job_detail__employee_id",
    ]
    ordering_fields = ["assigned_date", "returned_date", "created_at"]
    ordering = ["-assigned_date", "-created_at"]

    def get_queryset(self):
        return AssetAssignment.objects.select_related(
            "asset",
            "staff__user",
            "staff__job_detail",
            "assigned_by",
        )


class StaffAssetsView(APIView):
    """
    GET /hr/assets/staff/<staff_id>/ — View all assets currently held by a staff member + history.
    """

    permission_classes = ASSET_PERMISSIONS
    required_module = "hr_asset_management"

    def get(self, request, staff_id):
        staff = get_object_or_404(
            StaffProfile.objects.select_related("user", "job_detail"),
            pk=staff_id,
        )
        assignments = list(
            AssetAssignment.objects.filter(staff=staff)
            .select_related("asset", "staff__user", "staff__job_detail", "assigned_by")
            .order_by("-assigned_date", "-created_at")
        )
        current_assets = [a for a in assignments if a.status == "assigned"]
        job_detail = getattr(staff, "job_detail", None)

        return Response(
            {
                "staff": {
                    "id": staff.id,
                    "name": staff.get_full_name(),
                    "email": staff.user.email,
                    "employee_id": job_detail.employee_id if job_detail else None,
                },
                "active_count": len(current_assets),
                "current_assets": AssetAssignmentSerializer(current_assets, many=True).data,
                "assignment_history": AssetAssignmentSerializer(assignments, many=True).data,
            },
            status=status.HTTP_200_OK,
        )
