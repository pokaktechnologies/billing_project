from django.db import models


class SignatoryPerson(models.Model):
    name = models.CharField(max_length=255)
    designation = models.CharField(max_length=255)
    signature = models.ImageField(upload_to='signatures/', null=True, blank=True)
    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.name} — {self.designation}"


class CertificateSignatory(models.Model):
    certificate = models.ForeignKey(
        'certificates.CertificateRecord',
        on_delete=models.CASCADE,
        related_name='signatories',
    )
    signatory = models.ForeignKey(
        'certificates.SignatoryPerson',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='certificate_signatories',
    )
    order = models.PositiveSmallIntegerField(default=1)

    class Meta:
        ordering = ['order']
        unique_together = ('certificate', 'order')

    def __str__(self):
        return f"{self.certificate} — Signatory {self.order}: {self.signatory}"
