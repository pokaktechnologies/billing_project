from django.db import models


class CertificateRecord(models.Model):
    class CertificateType(models.TextChoices):
        INTERNSHIP = 'Internship', 'Internship'
        JOB_TRAINING = 'Job Training', 'Job Training'
        EXPERIENCE = 'Experience', 'Experience'
        EMPLOYEE = 'Employee', 'Employee'
        WEBINAR = 'Webinar', 'Webinar'
        INTERNSHIP_COLLEGE = 'Internship College', 'Internship College'

    class DurationUnit(models.TextChoices):
        HOURS = 'Hours', 'Hours'
        DAYS = 'Days', 'Days'

    # ── User link ──────────────────────────────────────────────────────────
    user = models.ForeignKey(
        'accounts.StaffProfile',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='certificates',
    )

    # ── Common fields (all types) ──────────────────────────────────────────
    certificate_type = models.CharField(max_length=50, choices=CertificateType.choices)
    certificate_number = models.CharField(max_length=100, unique=True, blank=True)
    full_name = models.CharField(max_length=255)
    designation = models.CharField(max_length=255, null=True, blank=True)
    issue_date = models.DateField(auto_now_add=True)

    # ── Date fields (not used in Webinar) ─────────────────────────────────
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)

    # ── Webinar-specific ───────────────────────────────────────────────────
    webinar_title = models.CharField(max_length=255, null=True, blank=True)
    topics_covered = models.TextField(null=True, blank=True)
    webinar_date = models.DateField(null=True, blank=True)

    # ── Internship College-specific ────────────────────────────────────────
    college_name = models.CharField(max_length=255, null=True, blank=True)
    duration_value = models.PositiveIntegerField(null=True, blank=True)
    duration_unit = models.CharField(max_length=20, choices=DurationUnit.choices, null=True, blank=True)

    # ── Internship / College shared ────────────────────────────────────────
    course = models.CharField(max_length=255, null=True, blank=True)

    # ── Job Training-specific ──────────────────────────────────────────────
    training_topic = models.CharField(max_length=255, null=True, blank=True)

    # ── Experience / Employee-specific ─────────────────────────────────────
    department = models.CharField(max_length=255, null=True, blank=True)
    employee_id = models.CharField(max_length=100, null=True, blank=True)
    reason_for_leaving = models.TextField(null=True, blank=True)

    # ── Meta ───────────────────────────────────────────────────────────────
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def clean(self):
        from django.core.exceptions import ValidationError

        no_user_types = ['Webinar', 'Internship College']
        if self.certificate_type not in no_user_types and self.user is None:
            raise ValidationError("User is required for this certificate type.")

    def save(self, *args, **kwargs):
        if not self.certificate_number:
            from certificates.utils import generate_certificate_number

            self.certificate_number = generate_certificate_number(self.certificate_type)
        super().save(*args, **kwargs)

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'Certificate Record'
        verbose_name_plural = 'Certificate Records'

    def __str__(self):
        return f"{self.full_name} — {self.certificate_type} ({self.issue_date})"
