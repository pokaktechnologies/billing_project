from datetime import timedelta

from django.db import transaction
from django.db.models import Prefetch, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, generics, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import ModulePermission
from certificates.models import CertificateRecord
from project_management.models import Member, ProjectMember

from ..models import ExitHandover, ExitRequest
from ..serializers import (
    ExitAssetClearanceSerializer,
    ExitCertificateIssueSerializer,
    ExitCompleteSerializer,
    ExitHandoverSerializer,
    ExitRequestCreateSerializer,
    ExitRequestDetailSerializer,
    ExitRequestListSerializer,
    ExitRequestUpdateSerializer,
    ExitReviewSerializer,
    ExitSettlementSerializer,
    ExitWithdrawSerializer,
)


def _is_hr_exit_manager(user):
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    return ModulePermission.objects.filter(user=user, module_name="hr_exit_management").exists()


def _exit_detail_queryset():
    return ExitRequest.objects.select_related(
        "staff__user",
        "staff__job_detail__department",
        "created_by",
        "reviewed_by",
        "assets_cleared_by",
        "completed_by",
        "experience_certificate",
    ).prefetch_related(
        Prefetch(
            "handovers",
            queryset=ExitHandover.objects.select_related(
                "project",
                "task",
                "handover_to__user",
            ).order_by("status", "-created_at"),
        )
    )


def _check_clearance_gate(exit_request):
    """Returns a list of unmet clearance requirements before certificate/completion."""
    blockers = []
    pending_handovers = exit_request.handovers.filter(status="pending").count()
    if pending_handovers:
        blockers.append(f"{pending_handovers} handover item(s) are still pending.")

    unreturned_assets = exit_request.get_unreturned_assignments().count()
    if unreturned_assets:
        blockers.append(
            f"{unreturned_assets} company asset(s) are still assigned and unreturned."
        )

    if not exit_request.assets_cleared:
        blockers.append("Asset clearance has not been confirmed (assets_cleared=False).")

    if exit_request.settlement_status != "paid":
        blockers.append("Final settlement has not been marked as 'paid'.")

    return blockers


class ExitRequestListCreateView(generics.ListCreateAPIView):
    """
    GET  /hr/exit-management/ — List exit requests (HR: all, Staff: own)
    POST /hr/exit-management/ — Submit resignation (Staff: self) or initiate exit (HR: any staff)
    """

    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ["status", "exit_type", "settlement_status", "assets_cleared", "staff"]
    search_fields = [
        "staff__user__first_name",
        "staff__user__last_name",
        "staff__user__email",
        "staff__job_detail__employee_id",
        "reason",
    ]
    ordering_fields = ["created_at", "resignation_date", "last_working_day", "updated_at"]
    ordering = ["-created_at"]

    def get_queryset(self):
        user = self.request.user
        base_qs = ExitRequest.objects.select_related(
            "staff__user",
            "staff__job_detail__department",
            "experience_certificate",
        ).prefetch_related(
            Prefetch(
                "handovers",
                queryset=ExitHandover.objects.only("id", "exit_request_id", "status"),
                to_attr="prefetched_handovers",
            )
        )
        if _is_hr_exit_manager(user):
            return base_qs
        staff_profile = getattr(user, "staff_profile", None)
        if not staff_profile:
            return base_qs.none()
        return base_qs.filter(staff=staff_profile)

    def get_serializer_class(self):
        if self.request.method == "POST":
            return ExitRequestCreateSerializer
        return ExitRequestListSerializer

    def create(self, request, *args, **kwargs):
        is_hr = _is_hr_exit_manager(request.user)
        staff_profile = getattr(request.user, "staff_profile", None)

        if not is_hr and not staff_profile:
            return Response(
                {"detail": "Only staff members with a StaffProfile or HR managers can submit an exit request."},
                status=status.HTTP_403_FORBIDDEN,
            )

        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        validated = serializer.validated_data

        target_staff = validated.get("staff")
        exit_type = validated.get("exit_type", "resignation")

        if is_hr:
            if not target_staff:
                target_staff = staff_profile
            if not target_staff:
                return Response(
                    {"staff": ["Please specify the staff member for this exit request."]},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        else:
            if target_staff and target_staff.pk != staff_profile.pk:
                return Response(
                    {"detail": "You can only submit a resignation request for yourself."},
                    status=status.HTTP_403_FORBIDDEN,
                )
            if exit_type != "resignation":
                return Response(
                    {"exit_type": ["Employees can only submit 'resignation' requests."]},
                    status=status.HTTP_403_FORBIDDEN,
                )
            target_staff = staff_profile

        with transaction.atomic():
            if ExitRequest.objects.filter(
                staff=target_staff,
                status__in=["pending", "approved"],
            ).exists():
                return Response(
                    {"detail": "This staff member already has an active (pending or approved) exit request."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            exit_request = ExitRequest.objects.create(
                staff=target_staff,
                exit_type=exit_type,
                resignation_date=validated["resignation_date"],
                reason=validated["reason"],
                notice_period_days=validated.get("notice_period_days", 30),
                created_by=request.user,
            )

        detail = _exit_detail_queryset().get(pk=exit_request.pk)
        return Response(
            ExitRequestDetailSerializer(detail, context=self.get_serializer_context()).data,
            status=status.HTTP_201_CREATED,
        )


class ExitRequestDetailView(generics.RetrieveUpdateDestroyAPIView):
    """
    GET    /hr/exit-management/<pk>/ — Full exit detail with live Phase 1 assets & PM summary
    PATCH  /hr/exit-management/<pk>/ — Update while pending (or HR adjusting notice/LWD while approved)
    DELETE /hr/exit-management/<pk>/ — Delete while pending
    """

    permission_classes = [IsAuthenticated]
    http_method_names = ["get", "patch", "delete", "head", "options"]

    def get_queryset(self):
        return _exit_detail_queryset()

    def get_serializer_class(self):
        if self.request.method == "PATCH":
            return ExitRequestUpdateSerializer
        return ExitRequestDetailSerializer

    def _get_authorized_object(self):
        obj = self.get_object()
        is_hr = _is_hr_exit_manager(self.request.user)
        staff_profile = getattr(self.request.user, "staff_profile", None)
        if not is_hr and (not staff_profile or obj.staff_id != staff_profile.pk):
            self.permission_denied(self.request, message="You do not have permission to access this exit request.")
        return obj, is_hr

    def retrieve(self, request, *args, **kwargs):
        instance, _ = self._get_authorized_object()
        return Response(ExitRequestDetailSerializer(instance, context=self.get_serializer_context()).data)

    def partial_update(self, request, *args, **kwargs):
        instance, is_hr = self._get_authorized_object()

        if instance.status == "pending":
            allowed_fields = {"resignation_date", "reason", "notice_period_days"}
            if is_hr:
                allowed_fields.add("remarks")
        elif instance.status == "approved" and is_hr:
            allowed_fields = {"notice_period_days", "last_working_day", "remarks"}
        else:
            return Response(
                {"detail": f"Exit request cannot be edited when status is '{instance.status}'."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        disallowed = set(request.data.keys()) - allowed_fields
        if disallowed:
            return Response(
                {"detail": f"Fields not editable in '{instance.status}' status: {', '.join(sorted(disallowed))}."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = ExitRequestUpdateSerializer(instance, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        updated = serializer.save()

        # Recalculate last_working_day if notice_period_days changed while approved without explicit LWD
        if (
            updated.status == "approved"
            and "notice_period_days" in request.data
            and "last_working_day" not in request.data
        ):
            updated.last_working_day = updated.resignation_date + timedelta(days=updated.notice_period_days)
            updated.save(update_fields=["last_working_day", "updated_at"])

        if updated.last_working_day and updated.last_working_day < updated.resignation_date:
            return Response(
                {"last_working_day": ["Last working day cannot be earlier than resignation date."]},
                status=status.HTTP_400_BAD_REQUEST,
            )

        detail = _exit_detail_queryset().get(pk=updated.pk)
        return Response(ExitRequestDetailSerializer(detail, context=self.get_serializer_context()).data)

    def destroy(self, request, *args, **kwargs):
        instance, _ = self._get_authorized_object()
        if instance.status != "pending":
            return Response(
                {"detail": f"Cannot delete an exit request with status '{instance.status}'. Only pending requests can be deleted."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        instance.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class ExitRequestReviewView(APIView):
    """
    POST /hr/exit-management/<pk>/review/ — HR approves or rejects a pending exit request.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        if not _is_hr_exit_manager(request.user):
            return Response(
                {"detail": "You do not have permission to review exit requests."},
                status=status.HTTP_403_FORBIDDEN,
            )

        with transaction.atomic():
            exit_request = get_object_or_404(ExitRequest.objects.select_for_update(), pk=pk)
            if exit_request.status != "pending":
                return Response(
                    {"detail": f"Cannot review an exit request whose status is '{exit_request.status}'."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            serializer = ExitReviewSerializer(
                data=request.data,
                context={"exit_request": exit_request},
            )
            serializer.is_valid(raise_exception=True)
            data = serializer.validated_data

            if data["action"] == "approve":
                notice_days = data.get("notice_period_days", exit_request.notice_period_days)
                lwd = data.get("last_working_day") or (
                    exit_request.resignation_date + timedelta(days=notice_days)
                )
                exit_request.status = "approved"
                exit_request.notice_period_days = notice_days
                exit_request.last_working_day = lwd
            else:
                exit_request.status = "rejected"

            if "remarks" in data and data["remarks"] is not None:
                exit_request.remarks = data["remarks"]
            exit_request.reviewed_by = request.user
            exit_request.reviewed_at = timezone.now()
            exit_request.save()

        detail = _exit_detail_queryset().get(pk=exit_request.pk)
        return Response(ExitRequestDetailSerializer(detail).data, status=status.HTTP_200_OK)


class ExitRequestWithdrawView(APIView):
    """
    POST /hr/exit-management/<pk>/withdraw/
    - Staff can withdraw their own request while status == 'pending'.
    - HR can withdraw/cancel a 'pending' or 'approved' (retention) request.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        is_hr = _is_hr_exit_manager(request.user)
        staff_profile = getattr(request.user, "staff_profile", None)

        with transaction.atomic():
            exit_request = get_object_or_404(ExitRequest.objects.select_for_update(), pk=pk)

            if not is_hr and (not staff_profile or exit_request.staff_id != staff_profile.pk):
                return Response(
                    {"detail": "You do not have permission to withdraw this exit request."},
                    status=status.HTTP_403_FORBIDDEN,
                )

            if not is_hr and exit_request.status != "pending":
                return Response(
                    {"detail": f"Employees can only withdraw a request while it is 'pending' (current: '{exit_request.status}')."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if is_hr and exit_request.status not in ("pending", "approved"):
                return Response(
                    {"detail": f"Cannot withdraw an exit request with status '{exit_request.status}'."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            serializer = ExitWithdrawSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)

            exit_request.status = "withdrawn"
            if serializer.validated_data.get("remarks"):
                exit_request.remarks = serializer.validated_data["remarks"]
            exit_request.save(update_fields=["status", "remarks", "updated_at"])

        detail = _exit_detail_queryset().get(pk=exit_request.pk)
        return Response(ExitRequestDetailSerializer(detail).data, status=status.HTTP_200_OK)


class ExitHandoverListCreateView(APIView):
    """
    GET  /hr/exit-management/<pk>/handovers/ — List handover items for an exit request
    POST /hr/exit-management/<pk>/handovers/ — Add a handover item (HR only)
    """

    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        exit_request = get_object_or_404(ExitRequest, pk=pk)
        is_hr = _is_hr_exit_manager(request.user)
        staff_profile = getattr(request.user, "staff_profile", None)
        if not is_hr and (not staff_profile or exit_request.staff_id != staff_profile.pk):
            return Response({"detail": "Permission denied."}, status=status.HTTP_403_FORBIDDEN)

        handovers = exit_request.handovers.select_related(
            "project", "task", "handover_to__user"
        ).order_by("status", "-created_at")
        return Response(ExitHandoverSerializer(handovers, many=True).data, status=status.HTTP_200_OK)

    def post(self, request, pk):
        if not _is_hr_exit_manager(request.user):
            return Response(
                {"detail": "Only HR managers can add handover items."},
                status=status.HTTP_403_FORBIDDEN,
            )

        exit_request = get_object_or_404(ExitRequest, pk=pk)
        if exit_request.status not in ("pending", "approved"):
            return Response(
                {"detail": f"Cannot add handovers when exit status is '{exit_request.status}'."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = ExitHandoverSerializer(data=request.data, context={"exit_request": exit_request})
        serializer.is_valid(raise_exception=True)
        handover = serializer.save(exit_request=exit_request)
        return Response(ExitHandoverSerializer(handover).data, status=status.HTTP_201_CREATED)


class ExitHandoverDetailView(APIView):
    """
    PATCH  /hr/exit-management/handovers/<item_id>/ — Update handover item (HR only)
    DELETE /hr/exit-management/handovers/<item_id>/ — Delete handover item (HR only)
    """

    permission_classes = [IsAuthenticated]

    def patch(self, request, item_id):
        if not _is_hr_exit_manager(request.user):
            return Response(
                {"detail": "Only HR managers can update handover items."},
                status=status.HTTP_403_FORBIDDEN,
            )

        handover = get_object_or_404(
            ExitHandover.objects.select_related("exit_request"),
            pk=item_id,
        )
        if handover.exit_request.status not in ("pending", "approved"):
            return Response(
                {"detail": f"Cannot modify handovers when exit status is '{handover.exit_request.status}'."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = ExitHandoverSerializer(
            handover,
            data=request.data,
            partial=True,
            context={"exit_request": handover.exit_request},
        )
        serializer.is_valid(raise_exception=True)
        updated = serializer.save()
        return Response(ExitHandoverSerializer(updated).data, status=status.HTTP_200_OK)

    def delete(self, request, item_id):
        if not _is_hr_exit_manager(request.user):
            return Response(
                {"detail": "Only HR managers can delete handover items."},
                status=status.HTTP_403_FORBIDDEN,
            )

        handover = get_object_or_404(
            ExitHandover.objects.select_related("exit_request"),
            pk=item_id,
        )
        if handover.exit_request.status not in ("pending", "approved"):
            return Response(
                {"detail": f"Cannot delete handovers when exit status is '{handover.exit_request.status}'."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        handover.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class ExitAssetClearanceView(APIView):
    """
    POST /hr/exit-management/<pk>/asset-clearance/
    Confirms asset clearance against Phase 1 AssetAssignment records.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        if not _is_hr_exit_manager(request.user):
            return Response(
                {"detail": "Only HR managers can confirm asset clearance."},
                status=status.HTTP_403_FORBIDDEN,
            )

        serializer = ExitAssetClearanceSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        with transaction.atomic():
            exit_request = get_object_or_404(ExitRequest.objects.select_for_update(), pk=pk)
            if exit_request.status not in ("approved",):
                return Response(
                    {"detail": f"Asset clearance can only be updated when exit status is 'approved' (current: '{exit_request.status}')."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            unreturned_qs = exit_request.get_unreturned_assignments()
            unreturned_count = unreturned_qs.count()

            if data["assets_cleared"] and unreturned_count > 0 and not data.get("force", False):
                unreturned_codes = [a.asset.asset_code for a in unreturned_qs]
                return Response(
                    {
                        "detail": (
                            f"Staff still has {unreturned_count} unreturned asset(s) in Asset Management: "
                            f"{', '.join(unreturned_codes)}. Return them via /hr/assets/assignments/<id>/return/ "
                            "or pass force=true to override."
                        ),
                        "unreturned_count": unreturned_count,
                        "unreturned_asset_codes": unreturned_codes,
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            exit_request.assets_cleared = data["assets_cleared"]
            if "asset_clearance_notes" in data and data["asset_clearance_notes"] is not None:
                exit_request.asset_clearance_notes = data["asset_clearance_notes"]
            if data["assets_cleared"]:
                exit_request.assets_cleared_by = request.user
                exit_request.assets_cleared_at = timezone.now()
            else:
                exit_request.assets_cleared_by = None
                exit_request.assets_cleared_at = None
            exit_request.save(
                update_fields=[
                    "assets_cleared",
                    "asset_clearance_notes",
                    "assets_cleared_by",
                    "assets_cleared_at",
                    "updated_at",
                ]
            )

        detail = _exit_detail_queryset().get(pk=exit_request.pk)
        return Response(ExitRequestDetailSerializer(detail).data, status=status.HTTP_200_OK)


class ExitSettlementView(APIView):
    """
    PATCH /hr/exit-management/<pk>/settlement/ — Update F&F settlement amounts and payment status.
    """

    permission_classes = [IsAuthenticated]

    def patch(self, request, pk):
        if not _is_hr_exit_manager(request.user):
            return Response(
                {"detail": "Only HR managers can update final settlement."},
                status=status.HTTP_403_FORBIDDEN,
            )

        with transaction.atomic():
            exit_request = get_object_or_404(ExitRequest.objects.select_for_update(), pk=pk)
            if exit_request.status in ("pending", "rejected", "withdrawn"):
                return Response(
                    {"detail": f"Cannot update settlement when exit status is '{exit_request.status}'."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if exit_request.status == "completed" and exit_request.settlement_status == "paid":
                return Response(
                    {"detail": "Final settlement is already paid and exit is completed."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            serializer = ExitSettlementSerializer(exit_request, data=request.data, partial=True)
            serializer.is_valid(raise_exception=True)
            updated = serializer.save()

            if updated.settlement_status == "paid" and not updated.settlement_paid_date:
                updated.settlement_paid_date = timezone.localdate()
                updated.save(update_fields=["settlement_paid_date", "updated_at"])

        detail = _exit_detail_queryset().get(pk=exit_request.pk)
        return Response(ExitRequestDetailSerializer(detail).data, status=status.HTTP_200_OK)


class ExitExperienceCertificateView(APIView):
    """
    POST /hr/exit-management/<pk>/experience-certificate/
    Creates and links a CertificateRecord (Experience) in the certificates app.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        if not _is_hr_exit_manager(request.user):
            return Response(
                {"detail": "Only HR managers can issue experience certificates."},
                status=status.HTTP_403_FORBIDDEN,
            )

        serializer = ExitCertificateIssueSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        force = serializer.validated_data.get("force", False)

        with transaction.atomic():
            exit_request = get_object_or_404(
                ExitRequest.objects.select_related(
                    "staff__user",
                    "staff__job_detail__department",
                    "experience_certificate",
                ).select_for_update(),
                pk=pk,
            )

            if exit_request.status not in ("approved", "completed"):
                return Response(
                    {"detail": f"Experience certificate can only be issued for 'approved' or 'completed' exits (current: '{exit_request.status}')."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if exit_request.experience_certificate_id:
                return Response(
                    {
                        "detail": "An experience certificate has already been issued for this exit request.",
                        "certificate_number": exit_request.experience_certificate.certificate_number,
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            blockers = _check_clearance_gate(exit_request)
            if blockers and not force:
                return Response(
                    {
                        "detail": "Clearance requirements are not met. Resolve blockers or pass force=true to override.",
                        "blockers": blockers,
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            job_detail = getattr(exit_request.staff, "job_detail", None)
            department_name = (
                job_detail.department.name
                if job_detail and job_detail.department
                else None
            )

            certificate = CertificateRecord.objects.create(
                user=exit_request.staff,
                certificate_type=CertificateRecord.CertificateType.EXPERIENCE,
                full_name=exit_request.staff.get_full_name(),
                designation=job_detail.role if job_detail else None,
                start_date=job_detail.start_date if job_detail else None,
                end_date=exit_request.last_working_day or timezone.localdate(),
                department=department_name,
                employee_id=job_detail.employee_id if job_detail else None,
                reason_for_leaving=exit_request.reason,
            )

            exit_request.experience_certificate = certificate
            exit_request.save(update_fields=["experience_certificate", "updated_at"])

        detail = _exit_detail_queryset().get(pk=exit_request.pk)
        return Response(ExitRequestDetailSerializer(detail).data, status=status.HTTP_201_CREATED)


class ExitCompleteView(APIView):
    """
    POST /hr/exit-management/<pk>/complete/
    Finalizes offboarding:
    - Marks ExitRequest.status = 'completed'
    - Updates JobDetail.status ('terminated' for termination, else 'resigned')
    - Deactivates CustomUser + sets force_logout_time (if deactivate_user=True)
    - Marks project_management Member & ProjectMember records inactive
    """

    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        if not _is_hr_exit_manager(request.user):
            return Response(
                {"detail": "Only HR managers can complete exit requests."},
                status=status.HTTP_403_FORBIDDEN,
            )

        serializer = ExitCompleteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        force = data.get("force", False)
        deactivate_user = data.get("deactivate_user", True)

        with transaction.atomic():
            exit_request = get_object_or_404(
                ExitRequest.objects.select_related("staff__user", "staff__job_detail").select_for_update(),
                pk=pk,
            )

            if exit_request.status != "approved":
                return Response(
                    {"detail": f"Only 'approved' exit requests can be completed (current: '{exit_request.status}')."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            blockers = _check_clearance_gate(exit_request)
            if blockers and not force:
                return Response(
                    {
                        "detail": "Clearance requirements are not met. Resolve blockers or pass force=true to override.",
                        "blockers": blockers,
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            exit_request.status = "completed"
            exit_request.completed_by = request.user
            exit_request.completed_at = timezone.now()
            if data.get("remarks"):
                exit_request.remarks = data["remarks"]
            exit_request.save(
                update_fields=["status", "completed_by", "completed_at", "remarks", "updated_at"]
            )

            job_detail = getattr(exit_request.staff, "job_detail", None)
            if job_detail:
                job_detail.status = "terminated" if exit_request.exit_type == "termination" else "resigned"
                job_detail.save(update_fields=["status"])

            user = exit_request.staff.user
            if deactivate_user:
                user.is_active = False
                user.force_logout_time = timezone.now()
                user.save(update_fields=["is_active", "force_logout_time"])

            Member.objects.filter(user=user).update(status="inactive", is_active=False)
            ProjectMember.objects.filter(member__user=user).update(status="inactive", is_active=False)

        detail = _exit_detail_queryset().get(pk=exit_request.pk)
        return Response(ExitRequestDetailSerializer(detail).data, status=status.HTTP_200_OK)
