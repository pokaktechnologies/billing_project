import base64

from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from accounts.models import CustomUser, ModulePermission, StaffProfile
from certificates.models import CertificateRecord


SAMPLE_PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"
SAMPLE_PDF_B64 = base64.b64encode(SAMPLE_PDF_BYTES).decode("ascii")


def send_url(pk):
    return reverse("certificate-send", kwargs={"pk": pk})


@override_settings(
    ALLOWED_HOSTS=["*"],
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    DEFAULT_FROM_EMAIL="noreply@pokaktechnologies.com",
)
class CertificateSendAPITests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.cert_admin = CustomUser.objects.create_user(
            first_name="Cert",
            last_name="Admin",
            email="cert.admin@pokaktechnologies.com",
            password="testpassword123",
        )
        ModulePermission.objects.create(user=cls.cert_admin, module_name="certificate")

        cls.no_perm_user = CustomUser.objects.create_user(
            first_name="Plain",
            last_name="User",
            email="plain.user@pokaktechnologies.com",
            password="testpassword123",
        )

        cls.staff_user = CustomUser.objects.create_user(
            first_name="Ananya",
            last_name="Rao",
            email="ananya.rao@pokaktechnologies.com",
            password="testpassword123",
        )
        cls.staff_profile = StaffProfile.objects.create(
            user=cls.staff_user,
            phone_number="9876543210",
        )

        cls.linked_cert = CertificateRecord.objects.create(
            user=cls.staff_profile,
            certificate_type=CertificateRecord.CertificateType.INTERNSHIP,
            full_name="Ananya Rao",
            designation="Python Intern",
        )

        cls.unlinked_cert = CertificateRecord.objects.create(
            user=None,
            certificate_type=CertificateRecord.CertificateType.WEBINAR,
            full_name="External Participant",
            webinar_title="Django REST Best Practices",
        )

    def setUp(self):
        self.client = APIClient()
        self.client.force_authenticate(user=self.cert_admin)
        mail.outbox = []

    def test_send_linked_certificate_with_base64_falls_back_to_user_email(self):
        response = self.client.post(
            send_url(self.linked_cert.pk),
            {"pdf_data": SAMPLE_PDF_B64},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["certificate_id"], self.linked_cert.pk)
        self.assertEqual(response.data["certificate_number"], self.linked_cert.certificate_number)
        self.assertEqual(response.data["email"], "ananya.rao@pokaktechnologies.com")

        self.assertEqual(len(mail.outbox), 1)
        sent = mail.outbox[0]
        self.assertEqual(sent.from_email, "noreply@pokaktechnologies.com")
        self.assertEqual(sent.to, ["ananya.rao@pokaktechnologies.com"])
        self.assertIn(self.linked_cert.full_name, sent.subject)
        self.assertIn(self.linked_cert.certificate_number, sent.body)
        self.assertEqual(len(sent.attachments), 1)
        filename, content, mimetype = sent.attachments[0]
        self.assertEqual(filename, f"{self.linked_cert.certificate_number}.pdf")
        self.assertEqual(content, SAMPLE_PDF_BYTES)
        self.assertEqual(mimetype, "application/pdf")

    def test_send_with_data_uri_prefix_and_custom_subject_message(self):
        response = self.client.post(
            send_url(self.linked_cert.pk),
            {
                "email": "override@example.com",
                "subject": "Custom Subject",
                "message": "Custom Body",
                "pdf_data": f"data:application/pdf;base64,{SAMPLE_PDF_B64}",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(mail.outbox), 1)
        sent = mail.outbox[0]
        self.assertEqual(sent.to, ["override@example.com"])
        self.assertEqual(sent.subject, "Custom Subject")
        self.assertEqual(sent.body, "Custom Body")
        self.assertEqual(sent.attachments[0][1], SAMPLE_PDF_BYTES)

    def test_send_unlinked_certificate_with_multipart_pdf_upload(self):
        pdf_file = SimpleUploadedFile(
            "webinar_cert.pdf",
            SAMPLE_PDF_BYTES,
            content_type="application/pdf",
        )
        response = self.client.post(
            send_url(self.unlinked_cert.pk),
            {"email": "external@example.com", "pdf": pdf_file},
            format="multipart",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["email"], "external@example.com")
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["external@example.com"])
        self.assertEqual(mail.outbox[0].attachments[0][1], SAMPLE_PDF_BYTES)

    def test_unlinked_certificate_without_email_returns_400(self):
        response = self.client.post(
            send_url(self.unlinked_cert.pk),
            {"pdf_data": SAMPLE_PDF_B64},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(len(mail.outbox), 0)

    def test_missing_pdf_and_pdf_data_returns_400(self):
        response = self.client.post(
            send_url(self.linked_cert.pk),
            {"email": "test@example.com"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(len(mail.outbox), 0)

    def test_invalid_base64_pdf_data_returns_400(self):
        response = self.client.post(
            send_url(self.linked_cert.pk),
            {"pdf_data": "!!!not-valid-base64!!!"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(len(mail.outbox), 0)

    def test_nonexistent_certificate_returns_404(self):
        response = self.client.post(
            send_url(999999),
            {"pdf_data": SAMPLE_PDF_B64},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_user_without_certificate_permission_returns_403(self):
        self.client.force_authenticate(user=self.no_perm_user)
        response = self.client.post(
            send_url(self.linked_cert.pk),
            {"pdf_data": SAMPLE_PDF_B64},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
