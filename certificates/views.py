from rest_framework import generics, permissions, views
from rest_framework.response import Response
from rest_framework import status
from django.conf import settings
from django.utils import timezone
from django.core.mail import EmailMessage
from django.http import HttpResponse
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
from rest_framework.permissions import IsAuthenticated
from django.utils.dateparse import parse_date
from activity_logs.base_view import BaseAPIView, BaseGenericAPIView
from accounts.services.pagination import paginate_response, api_response
from internship.models import Student
from .models import Certificate, CertificateHistory, CertificateRecord
from .serializers import (
    CertificateSerializer, 
    CertificateSendSerializer,
    ManagementStaffSignatureSerializer, 
    PublicCertificateRequestSerializer,
    CertificateHistorySerializer
)
from accounts.permissions import HasModulePermission
from accounts.models import JobDetail, StaffProfile, CustomUser  # Import here to avoid circular imports
import base64
import logging
import re
from django.db.models import Q

logger = logging.getLogger(__name__)

#------------
#  pagination class
#--------------
from rest_framework.pagination import PageNumberPagination
class Pagination(PageNumberPagination):
    page_size_query_param = 'page_size'

    def get_page_size(self, request):
        page_size = request.query_params.get('page_size')
        if page_size is None:
            return None 
        return int(page_size)
    

class CertificateListCreateView(BaseGenericAPIView, generics.ListCreateAPIView):
    serializer_class = CertificateSerializer
    permission_classes = [HasModulePermission]

    def get_permissions(self):
        if self.request.method == 'POST':
            return []  # Allow unauthenticated POST
        return [HasModulePermission()]  # Require permission for GET
    required_module = 'certificate'

    def get_queryset(self):
        queryset = Certificate.objects.all()
        status = self.request.query_params.get('status', None)
        category = self.request.query_params.get('category', None)
        start_date = self.request.query_params.get('start_date', None)
        end_date = self.request.query_params.get('end_date', None)
        search = self.request.query_params.get('search', None)

        queryset = queryset.order_by('-requested_at')
        if status:
            queryset = queryset.filter(status__iexact=status)
        if category:
            queryset = queryset.filter(category__iexact=category)
        if start_date:
            queryset = queryset.filter(requested_at__gte=start_date)
        if end_date:
            queryset = queryset.filter(requested_at__lte=end_date)
        if search:
            queryset = queryset.filter(full_name__icontains=search) | queryset.filter(email__icontains=search)
        return queryset

    def perform_create(self, serializer):
        serializer.save()

class CertificateDetailView(BaseGenericAPIView, generics.RetrieveUpdateDestroyAPIView):
    queryset = Certificate.objects.all()
    serializer_class = CertificateSerializer
    permission_classes = [HasModulePermission]
    required_module = 'certificate'

    def partial_update(self, request, *args, **kwargs):
        kwargs['partial'] = True
        try:
            return super().update(request, *args, **kwargs)
        except Exception as e:
            logger.error(f"Error in partial_update for certificate {kwargs.get('pk')}: {str(e)}")
            raise

class CertificateProofView(BaseAPIView):
    permission_classes = [HasModulePermission]
    required_module = 'certificate'

    def get(self, request, pk):
        try:
            certificate = Certificate.objects.get(pk=pk)
            if certificate.proof_document:
                return Response({"proof_document": request.build_absolute_uri(certificate.proof_document.url)})
            return Response({"proof_document": None}, status=status.HTTP_404_NOT_FOUND)
        except Certificate.DoesNotExist:
            return Response({"error": "Certificate not found"}, status=status.HTTP_404_NOT_FOUND)

class CertificateDataView(views.APIView):
    permission_classes = [HasModulePermission]
    required_module = 'certificate'

    def get(self, request, pk):
        try:
            certificate = Certificate.objects.get(pk=pk)
            if certificate.status not in ['Approved', 'Issued'] and not certificate.is_internal:
                return Response({"error": "Only approved, issued, or internal certificates can be retrieved for generation"}, status=status.HTTP_400_BAD_REQUEST)
            data = {
                "id": certificate.id,
                "full_name": certificate.full_name,
                "designation": certificate.designation,
                "category": certificate.category,
                "start_date": certificate.start_date.isoformat(),
                "end_date": certificate.end_date.isoformat(),
                "email": certificate.email,
                "issued_date": certificate.processed_at.isoformat() if certificate.processed_at else timezone.now().isoformat()
            }
            return Response(data)
        except Certificate.DoesNotExist:
            return Response({"error": "Certificate not found"}, status=status.HTTP_404_NOT_FOUND)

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

class CertificateDownloadView(BaseAPIView):
    permission_classes = [HasModulePermission]
    required_module = 'certificate'

    def post(self, request, pk):
        try:
            certificate = Certificate.objects.get(pk=pk)
            if certificate.status != 'Issued':
                return Response({"error": "Only issued certificates can be downloaded"}, status=status.HTTP_400_BAD_REQUEST)
            pdf_data = request.data.get('pdf_data')
            if not pdf_data:
                return Response({"error": "PDF data is required"}, status=status.HTTP_400_BAD_REQUEST)

            pdf_binary = base64.b64decode(pdf_data)
            response = HttpResponse(pdf_binary, content_type='application/pdf')
            response['Content-Disposition'] = f'attachment; filename="certificate_{pk}.pdf"'
            return response
        except Certificate.DoesNotExist:
            return Response({"error": "Certificate not found"}, status=status.HTTP_404_NOT_FOUND)
        except Exception as e:
            logger.error(f"Error downloading certificate {pk}: {str(e)}")
            return Response({"error": f"Failed to generate download: {str(e)}"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

# New Views for Staff Certificates
class StaffListView(views.APIView):
    permission_classes = [HasModulePermission]
    required_module = 'certificate'

    def get(self, request):
        if not (request.user.is_superuser or (request.user.is_staff and HasModulePermission().has_permission(request, self))):
            return Response({"error": "Permission denied"}, status=status.HTTP_403_FORBIDDEN)

        staff = JobDetail.objects.filter(status='active').select_related('staff__user')
        staff_data = [
            {
                'id': user.id,
                'name': f"{user.first_name} {user.last_name}",
                'email': user.email,
                'designation': job.role
            }
            for job in staff
            for user in [job.staff.user] if user.is_staff
        ]
        return Response(staff_data)

class StaffDetailView(views.APIView):
    permission_classes = [HasModulePermission]
    required_module = 'certificate'

    def get(self, request, id):
        if not (request.user.is_superuser or (request.user.is_staff and HasModulePermission().has_permission(request, self))):
            return Response({"error": "Permission denied"}, status=status.HTTP_403_FORBIDDEN)

        try:
            user = CustomUser.objects.get(id=id)
            staff_profile = StaffProfile.objects.get(user=user)
            job_detail = JobDetail.objects.get(staff=staff_profile)
            data = {
                'full_name': f"{user.first_name} {user.last_name}",
                'designation': job_detail.role,
                'email': user.email,
                'start_date': job_detail.start_date.isoformat()
            }
            return Response(data)
        except (CustomUser.DoesNotExist, StaffProfile.DoesNotExist, JobDetail.DoesNotExist):
            return Response({"error": "Staff details not found"}, status=status.HTTP_404_NOT_FOUND)

class EmployeeCertificateCreateView(BaseAPIView):
    permission_classes = [HasModulePermission]
    required_module = 'certificate'

    def post(self, request):
        if not (request.user.is_superuser or (request.user.is_staff and HasModulePermission().has_permission(request, self))):
            return Response({"error": "Permission denied"}, status=status.HTTP_403_FORBIDDEN)

        try:
            user_id = request.data.get('user_id')
            user = CustomUser.objects.get(id=user_id)
            staff_profile = StaffProfile.objects.get(user=user)
            job_detail = JobDetail.objects.get(staff=staff_profile)

            certificate_data = {
                'full_name': f"{user.first_name} {user.last_name}",
                'start_date': job_detail.start_date,
                'end_date': timezone.now().date(),  # Default to current date; can be overridden
                'designation': job_detail.role,
                'email': user.email,
                'category': request.data.get('category', 'Employee'),  # Default to 'Employee' category
                'is_internal': True,
                'employee': user,
                'status': 'Issued',  # Auto-issue for staff
                'processed_at': timezone.now()
            }
            serializer = CertificateSerializer(data=certificate_data)
            if serializer.is_valid():
                serializer.save()
                return Response(serializer.data, status=status.HTTP_201_CREATED)
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        except (CustomUser.DoesNotExist, StaffProfile.DoesNotExist, JobDetail.DoesNotExist):
            return Response({"error": "Invalid user or staff details"}, status=status.HTTP_400_BAD_REQUEST)
        
class ManagementSignatureListView(views.APIView):
    permission_classes = [ HasModulePermission]
    required_module = 'certificate'

    def get(self, request):
        staffs = JobDetail.objects.filter(
            department__name__iexact="Management",
            signature_image__isnull=False
        ).select_related("staff__user")

        serializer = ManagementStaffSignatureSerializer(staffs, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)
    
# Reports 

class CertificateReportView(views.APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        certificates = Certificate.objects.all()

        category = request.query_params.get('category')
        status = request.query_params.get('status')
        search = request.query_params.get('search')

        if search:
            certificates = certificates.filter(
                (Q(full_name__icontains=search) | Q(email__icontains=search))
            )

        if status:
            certificates = certificates.filter(status=status)

        if category:
            certificates = certificates.filter(category=category)

        paginator = Pagination()
        result_page = paginator.paginate_queryset(certificates, request)

        if result_page is not None:
            serializer = CertificateSerializer(result_page, many=True)
            return paginator.get_paginated_response(serializer.data)

        serializer = CertificateSerializer(certificates, many=True)
        return Response(serializer.data)


class PublicCertificateRequestView(generics.CreateAPIView):
    queryset = Certificate.objects.all()
    serializer_class = PublicCertificateRequestSerializer
    permission_classes = [permissions.AllowAny]

    def perform_create(self, serializer):
        # Ensure status is always Pending for public requests
        serializer.save(status='Pending')

class CertificateHistoryListCreateView(BaseGenericAPIView, generics.ListCreateAPIView):
    queryset = CertificateHistory.objects.all().order_by('-created_at')
    serializer_class = CertificateHistorySerializer
    permission_classes = [IsAuthenticated, HasModulePermission]
    required_module = 'certificate'



#-------------------------------------------------------------------------------------------------------------------------------------


from rest_framework import status
from rest_framework.views import APIView
from rest_framework.response import Response
from django.shortcuts import get_object_or_404
from .models import CertificateRecord, SignatoryPerson
from .serializers import CertificateRecordSerializer, SignatoryPersonSerializer


# ── Certificate CRUD ───────────────────────────────────────────────────────

class CertificateListCreateAPIView(APIView):
    """
    GET  /api/certificates/       → list all
    POST /api/certificates/       → create new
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
                    status=status.HTTP_400_BAD_REQUEST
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
    GET    /api/certificates/<id>/  → retrieve
    PUT    /api/certificates/<id>/  → update
    DELETE /api/certificates/<id>/  → delete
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
            status=status.HTTP_204_NO_CONTENT
        )


# ── Signatory Person CRUD ──────────────────────────────────────────────────
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser

class SignatoryPersonListCreateAPIView(APIView):
    """
    GET  /api/signatories/   → list all active
    POST /api/signatories/   → create new
    """
    parser_classes = [MultiPartParser, FormParser, JSONParser] 
    
    def get(self, request):
        signatories = SignatoryPerson.objects.filter(is_active=True)
        serializer = SignatoryPersonSerializer(signatories, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

    def post(self, request):
        serializer = SignatoryPersonSerializer(data=request.data)
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class SignatoryPersonDetailAPIView(APIView):
    """
    GET    /api/signatories/<id>/  → retrieve
    PUT    /api/signatories/<id>/  → update
    DELETE /api/signatories/<id>/  → soft delete (is_active=False)
    """
    parser_classes = [MultiPartParser, FormParser, JSONParser]
    
    def get_object(self, pk):
        return get_object_or_404(SignatoryPerson, pk=pk)

    def get(self, request, pk):
        signatory = self.get_object(pk)
        serializer = SignatoryPersonSerializer(signatory)
        return Response(serializer.data, status=status.HTTP_200_OK)

    def put(self, request, pk):
        signatory = self.get_object(pk)
        serializer = SignatoryPersonSerializer(
            signatory, data=request.data, partial=True
        )
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data, status=status.HTTP_200_OK)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    def delete(self, request, pk):
        signatory = self.get_object(pk)
        signatory.is_active = False  # soft delete
        signatory.save()
        return Response(
            {"message": "Signatory deactivated successfully."},
            status=status.HTTP_200_OK
        )
    

from .utils import generate_certificate_number

class CertificateNumberPreviewView(APIView):

    def get(self, request):
        certificate_type = request.query_params.get('type')

        if not certificate_type:
            return Response(
                {"error": "type parameter is required."},
                status=status.HTTP_400_BAD_REQUEST
            )

        valid_types = [choice[0] for choice in CertificateRecord.CertificateType.choices]
        if certificate_type not in valid_types:
            return Response(
                {"error": f"Invalid type. Choices are: {valid_types}"},
                status=status.HTTP_400_BAD_REQUEST
            )

        preview_number = generate_certificate_number(certificate_type)
        return Response(
            {
                "certificate_type": certificate_type,
                "preview_number": preview_number
            },
            status=status.HTTP_200_OK
        )


from .serializers import EligibleStudentSerializer
class CompletedStudentsForCertificateView(APIView):

    def get(self, request):
        filter_param = request.query_params.get('filter')

        certified_staff_ids = CertificateRecord.objects.filter(
            user__isnull=False
        ).values_list('user_id', flat=True).distinct()

        students = Student.objects.filter(
            status='completed'
        ).select_related(
            'profile__user',
            'center',
        )

        if filter_param == 'certified':
            students = students.filter(profile_id__in=certified_staff_ids)
        elif filter_param == 'not_certified':
            students = students.exclude(profile_id__in=certified_staff_ids)

        serializer = EligibleStudentSerializer(students, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)
    

from .serializers import EligibleStaffSerializer
class EligibleStaffForCertificateView(APIView):

    def get(self, request):
        filter_param = request.query_params.get('filter')
        status_param = request.query_params.get('status', 'active')

        certified_staff_ids = CertificateRecord.objects.filter(
            user__isnull=False
        ).values_list('user_id', flat=True).distinct()

        student_staff_ids = Student.objects.values_list(
            'profile_id', flat=True
        ).distinct()

        eligible_staff = StaffProfile.objects.exclude(
            id__in=student_staff_ids
        ).select_related(
            'user',
            'job_detail__department'
        )

        if status_param == 'exited':
            eligible_staff = eligible_staff.filter(job_detail__status__in=['resigned', 'terminated', 'inactive'])
        elif status_param != 'all':
            eligible_staff = eligible_staff.filter(job_detail__status='active')

        if filter_param == 'certified':
            eligible_staff = eligible_staff.filter(id__in=certified_staff_ids)
        elif filter_param == 'not_certified':
            eligible_staff = eligible_staff.exclude(id__in=certified_staff_ids)

        serializer = EligibleStaffSerializer(eligible_staff, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)



# REPORT NEW

class CertificateRecordReportView(views.APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):

        certificates = CertificateRecord.objects.select_related(
            'user',
            'user__user'
        ).prefetch_related(
            'signatories',
            'signatories__signatory'
        ).all()

        # QUERY PARAMS

        certificate_type = request.query_params.get('certificate_type')
        search = request.query_params.get('search')

        department = request.query_params.get('department')
        employee_id = request.query_params.get('employee_id')

        start_date = request.query_params.get('start_date')
        end_date = request.query_params.get('end_date')

        issue_from = request.query_params.get('issue_from')
        issue_to = request.query_params.get('issue_to')

        # FILTER : CERTIFICATE TYPE


        if certificate_type:
            certificates = certificates.filter(
                certificate_type=certificate_type
            )

        # FILTER : SEARCH

        if search:
            certificates = certificates.filter(
                Q(full_name__icontains=search) |
                Q(certificate_number__icontains=search) |
                Q(designation__icontains=search) |
                Q(course__icontains=search) |
                Q(training_topic__icontains=search) |
                Q(webinar_title__icontains=search) |
                Q(employee_id__icontains=search) |
                Q(department__icontains=search)
            )

        # FILTER : DEPARTMENT


        if department:
            certificates = certificates.filter(
                department__icontains=department
            )

        # FILTER : EMPLOYEE ID

        if employee_id:
            certificates = certificates.filter(
                employee_id__icontains=employee_id
            )

        # FILTER : START DATE

        if start_date:

            parsed_start_date = parse_date(start_date)

            if not parsed_start_date:
                return Response(
                    {
                        "Status": "0",
                        "message": "Invalid start_date format. Use YYYY-MM-DD"
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            certificates = certificates.filter(
                start_date__gte=parsed_start_date
            )

        # FILTER : END DATE

        if end_date:

            parsed_end_date = parse_date(end_date)

            if not parsed_end_date:
                return Response(
                    {
                        "Status": "0",
                        "message": "Invalid end_date format. Use YYYY-MM-DD"
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            certificates = certificates.filter(
                end_date__lte=parsed_end_date
            )

        # FILTER : ISSUE FROM

        if issue_from:

            parsed_issue_from = parse_date(issue_from)

            if not parsed_issue_from:
                return Response(
                    {
                        "Status": "0",
                        "message": "Invalid issue_from format. Use YYYY-MM-DD"
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            certificates = certificates.filter(
                issue_date__gte=parsed_issue_from
            )

        # FILTER : ISSUE TO

        if issue_to:

            parsed_issue_to = parse_date(issue_to)

            if not parsed_issue_to:
                return Response(
                    {
                        "Status": "0",
                        "message": "Invalid issue_to format. Use YYYY-MM-DD"
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            certificates = certificates.filter(
                issue_date__lte=parsed_issue_to
            )

        # ORDERING
        certificates = certificates.order_by('-created_at')

        # SUMMARY
        summary = {
            "total_certificates": certificates.count(),

            "internship_count": certificates.filter(
                certificate_type='Internship'
            ).count(),

            "job_training_count": certificates.filter(
                certificate_type='Job Training'
            ).count(),

            "experience_count": certificates.filter(
                certificate_type='Experience'
            ).count(),

            "employee_count": certificates.filter(
                certificate_type='Employee'
            ).count(),

            "webinar_count": certificates.filter(
                certificate_type='Webinar'
            ).count(),

            "internship_college_count": certificates.filter(
                certificate_type='Internship College'
            ).count(),
        }

        # ---------------------------------------------------
        # PAGINATION RESPONSE
        # ---------------------------------------------------

        response = paginate_response(
            queryset=certificates,
            request=request,
            serializer_class=CertificateRecordSerializer
        )

        # Inject summary
        response.data["summary"] = summary

        return response