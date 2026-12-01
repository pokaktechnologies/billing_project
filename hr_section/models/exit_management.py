from decimal import Decimal

from django.db import models
from django.utils import timezone

from accounts.models import CustomUser, StaffProfile
from certificates.models import CertificateRecord
from project_management.models import ProjectManagement, Task

from .asset_management import AssetAssignment


class ExitRequest(models.Model):
    """Tracks an employee's offboarding lifecycle from resignation/exit to completion."""

    EXIT_TYPE_CHOICES = (
        ("resignation", "Resignation"),
        ("termination", "Termination"),
        ("contract_end", "Contract End"),
        ("absconding", "Absconding"),
    )

    STATUS_CHOICES = (
        ("pending", "Pending"),
        ("approved", "Approved"),
        ("rejected", "Rejected"),
        ("withdrawn", "Withdrawn"),
        ("completed", "Completed"),
    )

    SETTLEMENT_STATUS_CHOICES = (
        ("pending", "Pending"),
        ("paid", "Paid"),
    )

    # Core & Review
    staff = models.ForeignKey(
        StaffProfile,
        on_delete=models.CASCADE,
        related_name="exit_requests",
    )
    exit_type = models.CharField(
        max_length=20,
        choices=EXIT_TYPE_CHOICES,
        default="resignation",
    )
    resignation_date = models.DateField(default=timezone.localdate)
    reason = models.TextField()
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="pending",
    )
    remarks = models.TextField(blank=True, null=True)
    created_by = models.ForeignKey(
        CustomUser,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_exit_requests",
    )
    reviewed_by = models.ForeignKey(
        CustomUser,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reviewed_exit_requests",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)

    # Notice Period
    notice_period_days = models.PositiveIntegerField(default=30)
    last_working_day = models.DateField(null=True, blank=True)

    # Asset Clearance (linked to Phase 1 AssetAssignment)
    assets_cleared = models.BooleanField(default=False)
    assets_cleared_by = models.ForeignKey(
        CustomUser,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="cleared_exit_assets",
    )
    assets_cleared_at = models.DateTimeField(null=True, blank=True)
    asset_clearance_notes = models.TextField(blank=True, null=True)

    # Final Settlement (F&F)
    pending_salary = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))
    bonus_or_other_dues = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))
    deductions = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))
    settlement_status = models.CharField(
        max_length=20,
        choices=SETTLEMENT_STATUS_CHOICES,
        default="pending",
    )
    settlement_paid_date = models.DateField(null=True, blank=True)
    settlement_notes = models.TextField(blank=True, null=True)

    # Experience Certificate & Completion
    experience_certificate = models.OneToOneField(
        CertificateRecord,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="exit_request",
    )
    completed_by = models.ForeignKey(
        CustomUser,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="completed_exit_requests",
    )
    completed_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Exit Request"
        verbose_name_plural = "Exit Requests"

    @property
    def days_remaining(self):
        if not self.last_working_day or self.status not in ("approved", "completed"):
            return None
        delta = (self.last_working_day - timezone.localdate()).days
        return max(delta, 0)

    @property
    def notice_status(self):
        if self.status in ("completed",):
            return "completed"
        if not self.last_working_day or self.status != "approved":
            return "not_started"
        today = timezone.localdate()
        if today < self.resignation_date:
            return "not_started"
        if today >= self.last_working_day:
            return "completed"
        return "serving"

    @property
    def net_settlement(self):
        return (
            (self.pending_salary or Decimal("0.00"))
            + (self.bonus_or_other_dues or Decimal("0.00"))
            - (self.deductions or Decimal("0.00"))
        )

    def get_unreturned_assignments(self):
        return (
            AssetAssignment.objects.filter(staff=self.staff, status="assigned")
            .select_related("asset", "assigned_by")
            .order_by("-assigned_date", "-created_at")
        )

    def get_damaged_or_lost_assignments(self):
        return (
            AssetAssignment.objects.filter(staff=self.staff, status__in=["damaged", "lost"])
            .select_related("asset", "assigned_by")
            .order_by("-returned_date", "-created_at")
        )

    def __str__(self):
        return f"Exit #{self.id} - {self.staff.get_full_name()} ({self.status})"


class ExitHandover(models.Model):
    """Tracks knowledge-transfer, task, project, or access revocation handovers for an exit."""

    STATUS_CHOICES = (
        ("pending", "Pending"),
        ("completed", "Completed"),
    )

    exit_request = models.ForeignKey(
        ExitRequest,
        on_delete=models.CASCADE,
        related_name="handovers",
    )
    title = models.CharField(max_length=255)
    project = models.ForeignKey(
        ProjectManagement,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="exit_handovers",
    )
    task = models.ForeignKey(
        Task,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="exit_handovers",
    )
    handover_to = models.ForeignKey(
        StaffProfile,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="received_exit_handovers",
    )
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="pending",
    )
    notes = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["status", "-created_at"]
        verbose_name = "Exit Handover"
        verbose_name_plural = "Exit Handovers"

    def __str__(self):
        return f"{self.title} ({self.status})"
