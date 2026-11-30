from django.db import models
from django.utils import timezone

from accounts.models import CustomUser, StaffProfile


class CompanyAsset(models.Model):
    """Represents a physical or digital company asset tracked by HR."""

    CATEGORY_CHOICES = (
        ("laptop", "Laptop"),
        ("desktop", "Desktop"),
        ("monitor", "Monitor"),
        ("mobile", "Mobile"),
        ("accessory", "Accessory"),
        ("id_card", "ID Card"),
        ("access_card", "Access Card"),
        ("sim_card", "SIM Card"),
        ("software_license", "Software License"),
        ("furniture", "Furniture"),
        ("other", "Other"),
    )

    STATUS_CHOICES = (
        ("available", "Available"),
        ("assigned", "Assigned"),
        ("damaged", "Damaged"),
        ("lost", "Lost"),
        ("retired", "Retired"),
    )

    asset_code = models.CharField(max_length=50, unique=True)
    name = models.CharField(max_length=255)
    category = models.CharField(max_length=50, choices=CATEGORY_CHOICES, default="other")
    serial_number = models.CharField(max_length=100, blank=True, null=True, unique=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="available")
    purchase_date = models.DateField(blank=True, null=True)
    notes = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Company Asset"
        verbose_name_plural = "Company Assets"

    def save(self, *args, **kwargs):
        # Store blank serial numbers as NULL so MySQL unique index allows multiple assets without one.
        if self.serial_number is not None:
            stripped = self.serial_number.strip()
            self.serial_number = stripped or None
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.asset_code} - {self.name} ({self.status})"


class AssetAssignment(models.Model):
    """Tracks the assignment and return lifecycle of a CompanyAsset to a StaffProfile."""

    STATUS_CHOICES = (
        ("assigned", "Assigned"),
        ("returned", "Returned"),
        ("damaged", "Damaged"),
        ("lost", "Lost"),
    )

    asset = models.ForeignKey(
        CompanyAsset,
        on_delete=models.CASCADE,
        related_name="assignments",
    )
    staff = models.ForeignKey(
        StaffProfile,
        on_delete=models.CASCADE,
        related_name="asset_assignments",
    )
    assigned_date = models.DateField(default=timezone.localdate)
    returned_date = models.DateField(blank=True, null=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="assigned")
    assigned_by = models.ForeignKey(
        CustomUser,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="assigned_assets",
    )
    notes = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-assigned_date", "-created_at"]
        verbose_name = "Asset Assignment"
        verbose_name_plural = "Asset Assignments"

    def __str__(self):
        return f"{self.asset.asset_code} -> {self.staff.get_full_name()} ({self.status})"
