from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import StaffProfile
from certificates.models import CertificateRecord
from certificates.serializers import EligibleStaffSerializer, EligibleStudentSerializer
from internship.models import Student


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
            'job_detail__department',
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
