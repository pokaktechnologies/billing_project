from decimal import Decimal

import django_filters
from django.db.models import Prefetch
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters
from rest_framework.generics import ListAPIView

from django.db.models import Prefetch, Q
from rest_framework.response import Response

from internship.models.applications import InternshipApplication

from internship.models import (Student,StudentCourseEnrollment,StudentInstallmentItem)
from internship.serializers.registration import ConvertedStudentRegistrationSerializer,StudentRegistrationReportSerializer






class StudentRegistrationReportFilter(django_filters.FilterSet):

    center = django_filters.NumberFilter(
        field_name="student__center"
    )

    councellor = django_filters.NumberFilter(
        field_name="student__councellor"
    )

    status = django_filters.CharFilter(
        field_name="student__status"
    )

    enrollment_learning_type = django_filters.CharFilter(
        field_name="learning_type"
    )

    created_at__date = django_filters.DateFilter(
        field_name="enrollment_date"
    )

    created_at__date__gte = django_filters.DateFilter(
        field_name="enrollment_date",
        lookup_expr="gte"
    )

    created_at__date__lte = django_filters.DateFilter(
        field_name="enrollment_date",
        lookup_expr="lte"
    )

    learning_type = django_filters.CharFilter(
        field_name="learning_type"
    )

    class Meta:
        model = StudentCourseEnrollment
        fields = []

from rest_framework.filters import OrderingFilter
class StudentRegistrationOrderingFilter(OrderingFilter):

    ordering_map = {
        "created_at": "enrollment_date",
        "student_code": "student__student_id",
        "status": "student__status",
        "center": "student__center__name",
        "councellor": "student__councellor__profile__user__first_name",
        "course": "course__title",
        "enrollment_learning_type": "learning_type",
        "learning_type": "learning_type",
    }

    def get_ordering(self, request, queryset, view):
        params = request.query_params.get(self.ordering_param)

        if not params:
            return getattr(view, "ordering", None)

        ordering = []

        for field in params.split(","):
            desc = field.startswith("-")
            key = field.lstrip("-")

            mapped = self.ordering_map.get(key, key)

            if desc:
                mapped = "-" + mapped

            ordering.append(mapped)

        return ordering
class StudentRegistrationReportView(ListAPIView):
    serializer_class = StudentRegistrationReportSerializer

    filter_backends = [
        DjangoFilterBackend,
        filters.SearchFilter,
        StudentRegistrationOrderingFilter,
    ]

    search_fields = [
        "student__profile__user__first_name",
        "student__profile__user__last_name",
        "student__profile__phone_number",
        "student__student_id",
    ]

    filterset_class = StudentRegistrationReportFilter


    ordering = ["-enrollment_date"]

    queryset = (
        StudentCourseEnrollment.objects
        .select_related(
            "student__profile__user",
            "student__center",
            "student__councellor",
            "course",
            "batch",
            "installment_plan",
        )
        .prefetch_related(
            Prefetch(
                "student_installment_items",
                queryset=StudentInstallmentItem.objects.prefetch_related(
                    "course_payments"
                ),
            ),
            "student__course_payments",
            "student__converted_applications",
            "batch__faculties__user__user",
        )
    )

    def get_queryset(self):
        queryset = super().get_queryset()

        # Course Search
        course = self.request.query_params.get("course")
        if course:
            queryset = queryset.filter(
                course__title__icontains=course
            )

        # Payment Status Filter
        payment_status = self.request.query_params.get("payment_status")
        if payment_status:
            serializer = self.serializer_class()

            enrollment_ids = []

            for enrollment in queryset:
                status = serializer.get_payment_status(enrollment)

                if (
                    status
                    and status.lower() == payment_status.lower()
                ):
                    enrollment_ids.append(enrollment.id)

            queryset = queryset.filter(id__in=enrollment_ids)

        return queryset

    

    def _converted_application_queryset(self):
        applications = InternshipApplication.objects.filter(
            is_converted=True,
            converted_students__isnull=False,
            converted_students__enrollments__isnull=True,
        ).select_related(
            "converted_students__profile__user",
            "converted_students__center",
            "converted_students__councellor",
            "course",
        )

        params = self.request.query_params

        if params.get("center"):
            applications = applications.filter(
                converted_students__center_id=params["center"]
            )
        if params.get("councellor"):
            applications = applications.filter(
                converted_students__councellor_id=params["councellor"]
            )
        if params.get("status"):
            applications = applications.filter(
                converted_students__status=params["status"]
            )
        if params.get("course"):
            applications = applications.filter(
                course__title__icontains=params["course"]
            )


        if params.get("search"):
            search = params["search"]
            applications = applications.filter(
                Q(converted_students__profile__user__first_name__icontains=search)
                | Q(converted_students__profile__user__last_name__icontains=search)
                | Q(converted_students__profile__phone_number__icontains=search)
                | Q(converted_students__student_id__icontains=search)
            )

        for parameter, lookup in (
            ("created_at__date", "created_at__date"),
            ("created_at__date__gte", "created_at__date__gte"),
            ("created_at__date__lte", "created_at__date__lte"),
        ):
            if params.get(parameter):
                applications = applications.filter(
                    **{lookup: params[parameter]}
                )

        # These filters rely on enrollment/payment data, which these rows lack.
        if (
            params.get("enrollment_learning_type")
            or params.get("payment_status")
        ):
            applications = applications.none()

        if (
            params.get("enrollment_learning_type")
            or params.get("learning_type")
            or params.get("payment_status")
        ):
            applications = applications.none()

        return applications.order_by("-created_at", "-id")



    def list(self, request, *args, **kwargs):
        enrollments = self.filter_queryset(self.get_queryset())
        enrollment_rows = list(
            self.get_serializer(enrollments, many=True).data
        )

        rows_by_student = {}
        for row in enrollment_rows:
            rows_by_student.setdefault(row["student_id"], []).append(row)

        student_ids = list(rows_by_student)
        latest_application_by_student = {}

        if student_ids:
            applications = InternshipApplication.objects.filter(
                is_converted=True,
                converted_students_id__in=student_ids,
            ).order_by("-created_at", "-id")

            for application in applications:
                latest_application_by_student.setdefault(
                    application.converted_students_id,
                    application,
                )

        converted_entries = []
        converted_student_ids = set()

        for student_id, application in latest_application_by_student.items():
            converted_student_ids.add(student_id)
            for row in rows_by_student[student_id]:
                converted_entries.append(
                    (application.created_at, application.id, row)
                )

        converted_only_applications = self._converted_application_queryset()
        converted_serializer = ConvertedStudentRegistrationSerializer(
            context=self.get_serializer_context()
        )
        seen_converted_only_ids = set()

        for application in converted_only_applications:
            student_id = application.converted_students_id
            if student_id in seen_converted_only_ids:
                continue

            seen_converted_only_ids.add(student_id)
            converted_student_ids.add(student_id)
            row = converted_serializer.to_representation(application)
            converted_entries.append(
                (application.created_at, application.id, row)
            )

        converted_entries.sort(
            key=lambda entry: (entry[0], entry[1]),
            reverse=True,
        )


        converted_rows = [entry[2] for entry in converted_entries]
        remaining_rows = [
            row for row in enrollment_rows
            if row["student_id"] not in converted_student_ids
        ]
        response_data = converted_rows + remaining_rows

        page = self.paginate_queryset(response_data)
        if page is not None:
            return self.get_paginated_response(page)

        return Response(response_data)
