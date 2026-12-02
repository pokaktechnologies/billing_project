from django.db.models import Q
from django.utils.dateparse import parse_date
from rest_framework import status, views
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from accounts.services.pagination import paginate_response
from certificates.models import CertificateRecord
from certificates.serializers import CertificateRecordSerializer


class CertificateRecordReportView(views.APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        certificates = CertificateRecord.objects.select_related(
            'user',
            'user__user',
        ).prefetch_related(
            'signatories',
            'signatories__signatory',
        ).all()

        certificate_type = request.query_params.get('certificate_type')
        search = request.query_params.get('search')
        department = request.query_params.get('department')
        employee_id = request.query_params.get('employee_id')
        start_date = request.query_params.get('start_date')
        end_date = request.query_params.get('end_date')
        issue_from = request.query_params.get('issue_from')
        issue_to = request.query_params.get('issue_to')

        if certificate_type:
            certificates = certificates.filter(certificate_type=certificate_type)

        if search:
            certificates = certificates.filter(
                Q(full_name__icontains=search)
                | Q(certificate_number__icontains=search)
                | Q(designation__icontains=search)
                | Q(course__icontains=search)
                | Q(training_topic__icontains=search)
                | Q(webinar_title__icontains=search)
                | Q(employee_id__icontains=search)
                | Q(department__icontains=search)
            )

        if department:
            certificates = certificates.filter(department__icontains=department)

        if employee_id:
            certificates = certificates.filter(employee_id__icontains=employee_id)

        if start_date:
            parsed_start_date = parse_date(start_date)
            if not parsed_start_date:
                return Response(
                    {"Status": "0", "message": "Invalid start_date format. Use YYYY-MM-DD"},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            certificates = certificates.filter(start_date__gte=parsed_start_date)

        if end_date:
            parsed_end_date = parse_date(end_date)
            if not parsed_end_date:
                return Response(
                    {"Status": "0", "message": "Invalid end_date format. Use YYYY-MM-DD"},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            certificates = certificates.filter(end_date__lte=parsed_end_date)

        if issue_from:
            parsed_issue_from = parse_date(issue_from)
            if not parsed_issue_from:
                return Response(
                    {"Status": "0", "message": "Invalid issue_from format. Use YYYY-MM-DD"},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            certificates = certificates.filter(issue_date__gte=parsed_issue_from)

        if issue_to:
            parsed_issue_to = parse_date(issue_to)
            if not parsed_issue_to:
                return Response(
                    {"Status": "0", "message": "Invalid issue_to format. Use YYYY-MM-DD"},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            certificates = certificates.filter(issue_date__lte=parsed_issue_to)

        certificates = certificates.order_by('-created_at')

        summary = {
            "total_certificates": certificates.count(),
            "internship_count": certificates.filter(certificate_type='Internship').count(),
            "job_training_count": certificates.filter(certificate_type='Job Training').count(),
            "experience_count": certificates.filter(certificate_type='Experience').count(),
            "employee_count": certificates.filter(certificate_type='Employee').count(),
            "webinar_count": certificates.filter(certificate_type='Webinar').count(),
            "internship_college_count": certificates.filter(certificate_type='Internship College').count(),
        }

        response = paginate_response(
            queryset=certificates,
            request=request,
            serializer_class=CertificateRecordSerializer,
        )
        response.data["summary"] = summary
        return response
