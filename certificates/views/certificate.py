import logging
import re

from django.conf import settings
from django.core.mail import EmailMessage
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import HasModulePermission
from activity_logs.base_view import BaseAPIView
from certificates.models import CertificateRecord
from certificates.serializers import CertificateRecordSerializer, CertificateSendSerializer
from certificates.utils import generate_certificate_number

logger = logging.getLogger(__name__)


class CertificateListCreateAPIView(APIView):
    """
    GET  /certificate/certificates/       -> list all
    POST /certificate/certificates/       -> create new
    """

    def get(self, request):
        certificate_type = request.query_params.get('type')

        certificates = CertificateRecord.objects.select_related(
            'user'
        ).prefetch_related(
            'signatories__signatory'
        ).all()

        if certificate_type:
            valid_types = [choice[0] for choice in CertificateRecord.CertificateType.choices]
            if certificate_type not in valid_types:
                return Response(
                    {"error": f"Invalid type. Choices are: {valid_types}"},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            certificates = certificates.filter(certificate_type=certificate_type)

        serializer = CertificateRecordSerializer(certificates, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

    def post(self, request):
        serializer = CertificateRecordSerializer(data=request.data)
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class CertificateDetailAPIView(APIView):
    """
    GET    /certificate/certificates/<id>/  -> retrieve
    PUT    /certificate/certificates/<id>/  -> update
    DELETE /certificate/certificates/<id>/  -> delete
    """

    def get_object(self, pk):
        return get_object_or_404(CertificateRecord, pk=pk)

    def get(self, request, pk):
        certificate = self.get_object(pk)
        serializer = CertificateRecordSerializer(certificate)
        return Response(serializer.data, status=status.HTTP_200_OK)

    def put(self, request, pk):
        certificate = self.get_object(pk)
        serializer = CertificateRecordSerializer(
            certificate, data=request.data, partial=True
        )
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data, status=status.HTTP_200_OK)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    def delete(self, request, pk):
        certificate = self.get_object(pk)
        certificate.delete()
        return Response(
            {"message": "Certificate deleted successfully."},
            status=status.HTTP_204_NO_CONTENT,
        )


class CertificateSendView(BaseAPIView):
    permission_classes = [HasModulePermission]
    required_module = 'certificate'
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def post(self, request, pk):
        try:
            certificate = CertificateRecord.objects.select_related('user__user').get(pk=pk)
        except CertificateRecord.DoesNotExist:
            return Response({"error": "Certificate not found"}, status=status.HTTP_404_NOT_FOUND)

        serializer = CertificateSendSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        validated = serializer.validated_data
        linked_email = (
            certificate.user.user.email
            if certificate.user and getattr(certificate.user, 'user', None)
            else None
        )
        recipient_email = validated.get('email') or linked_email

        if not recipient_email:
            return Response(
                {"error": "Recipient email is required for this certificate."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        subject = validated.get('subject') or (
            f"{certificate.certificate_type} Certificate - {certificate.full_name}"
        )
        cert_ref = (
            f" (Certificate No: {certificate.certificate_number})"
            if certificate.certificate_number
            else ""
        )
        body = validated.get('message') or (
            f"Dear {certificate.full_name},\n\n"
            f"Please find attached your {certificate.certificate_type} certificate{cert_ref}.\n\n"
            f"Best regards,\nPokak Billing Team"
        )

        safe_name = re.sub(
            r'[^A-Za-z0-9._-]',
            '_',
            certificate.certificate_number or f"certificate_{certificate.pk}",
        )
        filename = f"{safe_name}.pdf"
        from_email = getattr(settings, 'DEFAULT_FROM_EMAIL', None) or getattr(
            settings, 'EMAIL_HOST_USER', None
        )

        try:
            email_msg = EmailMessage(
                subject=subject,
                body=body,
                from_email=from_email,
                to=[recipient_email],
            )
            email_msg.attach(filename, validated['pdf_bytes'], 'application/pdf')
            email_msg.send(fail_silently=False)

            return Response(
                {
                    "message": "Certificate sent successfully",
                    "certificate_id": certificate.pk,
                    "certificate_number": certificate.certificate_number,
                    "email": recipient_email,
                },
                status=status.HTTP_200_OK,
            )
        except Exception as e:
            logger.error(f"Error sending certificate {pk}: {str(e)}")
            return Response(
                {"error": f"Failed to send email: {str(e)}"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class CertificateNumberPreviewView(APIView):
    def get(self, request):
        certificate_type = request.query_params.get('type')

        if not certificate_type:
            return Response(
                {"error": "type parameter is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        valid_types = [choice[0] for choice in CertificateRecord.CertificateType.choices]
        if certificate_type not in valid_types:
            return Response(
                {"error": f"Invalid type. Choices are: {valid_types}"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        preview_number = generate_certificate_number(certificate_type)
        return Response(
            {
                "certificate_type": certificate_type,
                "preview_number": preview_number,
            },
            status=status.HTTP_200_OK,
        )
