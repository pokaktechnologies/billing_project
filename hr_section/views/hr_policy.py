from django.db.models import Count, Prefetch, Q
from django.shortcuts import get_object_or_404
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, generics, status, viewsets
from rest_framework.views import APIView
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from django.utils.dateparse import parse_date
from django.core.mail import EmailMessage
from django.conf import settings
import json
from rest_framework.exceptions import ValidationError as DRFValidationError

from accounts.permissions import HasModulePermission
from accounts.models import StaffProfile
from ..models import HRPolicy, HRPolicySection, HRPolicySubtitle, HRPolicyPoint
from ..serializers import (
    HRPolicyListSerializer,
    HRPolicyDetailSerializer,
    HRPolicyCreateSerializer,
    HRPolicyPatchSerializer,
    HRPolicySectionSerializer,
    HRPolicySubtitleSerializer,
    HRPolicySectionWriteSerializer,
    HRPolicySubtitleWriteSerializer,
    HRPolicyPointWriteSerializer,
)


PERMISSIONS = [IsAuthenticated, HasModulePermission]


class HRPolicyCodeGeneratorView(generics.GenericAPIView):
    """GET /hr/policies/generate-code/ — Generate the next policy number."""

    permission_classes = PERMISSIONS

    def get(self, request):
        prefix = "HR-POL-"
        latest_number = 0

        for policy_code in HRPolicy.objects.filter(
            policy_code__startswith=prefix
        ).values_list("policy_code", flat=True):
            suffix = policy_code[len(prefix):]
            if suffix.isdigit():
                latest_number = max(latest_number, int(suffix))

        return Response(
            {
                "status": "1",
                "message": "Success",
                "policy_code": f"{prefix}{latest_number + 1:03d}",
            },
            status=status.HTTP_200_OK,
        )


class HRPolicyShareAPIView(APIView):
    """Send a generated policy PDF to one or more active staff members."""
    permission_classes = PERMISSIONS
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request, policy_id):
        policy = get_object_or_404(HRPolicy, pk=policy_id)
        pdf = request.FILES.get("pdf")
        if not pdf or pdf.content_type != "application/pdf":
            return Response(
                {"status": "0", "message": "A PDF file is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        send_to_all = str(request.data.get("send_to_all", "false")).lower() == "true"
        raw_staff_ids = request.data.get("staff_ids", "[]")
        try:
            staff_ids = json.loads(raw_staff_ids) if isinstance(raw_staff_ids, str) else raw_staff_ids
            if not isinstance(staff_ids, list):
                raise ValueError
            staff_ids = [int(staff_id) for staff_id in staff_ids]
        except (TypeError, ValueError, json.JSONDecodeError):
            return Response(
                {"status": "0", "message": "staff_ids must be a JSON array of staff IDs."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        staff = StaffProfile.objects.select_related("user").filter(
            user__is_staff=True,
            user__is_active=True,
        ).filter(
            Q(staff_email__isnull=False, staff_email__gt="") |
            Q(user__email__isnull=False, user__email__gt="")
        )
        if not send_to_all:
            if not staff_ids:
                return Response(
                    {"status": "0", "message": "Provide staff_ids or set send_to_all=true."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            staff = staff.filter(Q(id__in=staff_ids) | Q(user_id__in=staff_ids))

        recipients = list(staff.values_list("id", "staff_email", "user__email"))
        if not recipients:
            return Response(
                {"status": "0", "message": "No eligible staff members found."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        subject = request.data.get("subject") or policy.title
        message = request.data.get("message", "")
        sent, failed = [], []
        pdf_content = pdf.read()
        for staff_id, staff_email, user_email in recipients:
            recipient = staff_email or user_email
            try:
                mail = EmailMessage(
                    subject=subject,
                    body=message,
                    from_email=settings.DEFAULT_FROM_EMAIL,
                    to=[recipient],
                )
                mail.attach(pdf.name, pdf_content, "application/pdf")
                mail.send(fail_silently=False)
                sent.append({"staff_id": staff_id, "email": recipient})
            except Exception as exc:
                failed.append({"staff_id": staff_id, "email": recipient, "error": str(exc)})

        return Response(
            {
                "status": "1" if sent else "0",
                "message": "Policy sent successfully." if sent else "Failed to send policy.",
                "data": {"policy_id": policy.id, "sent": sent, "failed": failed},
            },
            status=status.HTTP_200_OK if sent else status.HTTP_500_INTERNAL_SERVER_ERROR,
        )


def _policy_tree_queryset():
    return HRPolicy.objects.select_related('created_by').annotate(
        sections_count=Count('sections', distinct=True)
    ).prefetch_related(
        Prefetch('sections', queryset=HRPolicySection.objects.order_by('id')),
        Prefetch('sections__direct_points', queryset=HRPolicyPoint.objects.order_by('id')),
        Prefetch('sections__subtitles', queryset=HRPolicySubtitle.objects.order_by('id')),
        Prefetch('sections__subtitles__points', queryset=HRPolicyPoint.objects.order_by('id')),
    )


class HRPolicyViewSet(viewsets.ModelViewSet):
    """
    /hr/policies/          GET list, POST create (optionally with full nested sections)
    /hr/policies/{id}/     GET full tree, PATCH/PUT update, DELETE
    """
    permission_classes = PERMISSIONS
    parser_classes = [JSONParser, MultiPartParser, FormParser]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['status']
    search_fields = ['title', 'policy_code', 'description']
    ordering_fields = ['created_at', 'updated_at', 'effective_date', 'title']
    ordering = ['-created_at']

    def get_queryset(self):
        if self.action == 'list':
            queryset = HRPolicy.objects.select_related('created_by').annotate(
                sections_count=Count('sections', distinct=True)
            )

            start_date = self.request.query_params.get('start_date')
            end_date = self.request.query_params.get('end_date')
            parsed_start = parse_date(start_date) if start_date else None
            parsed_end = parse_date(end_date) if end_date else None

            if start_date and not parsed_start:
                raise DRFValidationError({'start_date': 'Use YYYY-MM-DD format.'})
            if end_date and not parsed_end:
                raise DRFValidationError({'end_date': 'Use YYYY-MM-DD format.'})
            if parsed_start and parsed_end and parsed_start > parsed_end:
                raise DRFValidationError({'detail': 'start_date cannot be after end_date.'})

            if parsed_start:
                queryset = queryset.filter(effective_date__gte=parsed_start)
            if parsed_end:
                queryset = queryset.filter(effective_date__lte=parsed_end)

            return queryset
        return _policy_tree_queryset()

    def get_serializer_class(self):
        if self.action == 'list':
            return HRPolicyListSerializer
        if self.action == 'create':
            return HRPolicyCreateSerializer
        if self.action in ('update', 'partial_update'):
            return HRPolicyPatchSerializer
        return HRPolicyDetailSerializer

    def _detail_response(self, policy_id, http_status):
        policy = _policy_tree_queryset().get(pk=policy_id)
        return Response(
            HRPolicyDetailSerializer(policy, context=self.get_serializer_context()).data,
            status=http_status,
        )

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        policy = serializer.save()
        return self._detail_response(policy.pk, status.HTTP_201_CREATED)

    def update(self, request, *args, **kwargs):
        partial = kwargs.pop('partial', False)
        instance = self.get_object()
        serializer = self.get_serializer(instance, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return self._detail_response(instance.pk, status.HTTP_200_OK)


# ---------------------------------------------------------------------------
# Granular sub-resource endpoints
# ---------------------------------------------------------------------------

class HRPolicySectionCreateView(generics.CreateAPIView):
    """POST /hr/policies/{policy_id}/sections/  -> add a section to a policy."""
    permission_classes = PERMISSIONS
    serializer_class = HRPolicySectionWriteSerializer

    def perform_create(self, serializer):
        policy = get_object_or_404(HRPolicy, pk=self.kwargs['policy_id'])
        serializer.save(policy=policy)


class HRPolicySectionDetailView(generics.RetrieveUpdateDestroyAPIView):
    """GET/PATCH/DELETE /hr/policies/sections/{pk}/"""
    permission_classes = PERMISSIONS
    queryset = HRPolicySection.objects.prefetch_related('direct_points', 'subtitles__points')
    http_method_names = ['get', 'patch', 'delete', 'head', 'options']

    def get_serializer_class(self):
        if self.request.method == 'GET':
            return HRPolicySectionSerializer
        return HRPolicySectionWriteSerializer


class HRPolicySubtitleCreateView(generics.CreateAPIView):
    """POST /hr/policies/sections/{section_id}/subtitles/"""
    permission_classes = PERMISSIONS
    serializer_class = HRPolicySubtitleWriteSerializer

    def perform_create(self, serializer):
        section = get_object_or_404(HRPolicySection, pk=self.kwargs['section_id'])
        serializer.save(section=section)


class HRPolicySubtitleDetailView(generics.RetrieveUpdateDestroyAPIView):
    """GET/PATCH/DELETE /hr/policies/subtitles/{pk}/"""
    permission_classes = PERMISSIONS
    queryset = HRPolicySubtitle.objects.prefetch_related('points')
    http_method_names = ['get', 'patch', 'delete', 'head', 'options']

    def get_serializer_class(self):
        if self.request.method == 'GET':
            return HRPolicySubtitleSerializer
        return HRPolicySubtitleWriteSerializer


class HRPolicySectionPointCreateView(generics.CreateAPIView):
    """POST /hr/policies/sections/{section_id}/points/  -> direct point (no subtitle)."""
    permission_classes = PERMISSIONS
    serializer_class = HRPolicyPointWriteSerializer

    def perform_create(self, serializer):
        section = get_object_or_404(HRPolicySection, pk=self.kwargs['section_id'])
        serializer.save(section=section, subtitle=None)


class HRPolicySubtitlePointCreateView(generics.CreateAPIView):
    """POST /hr/policies/subtitles/{subtitle_id}/points/"""
    permission_classes = PERMISSIONS
    serializer_class = HRPolicyPointWriteSerializer

    def perform_create(self, serializer):
        subtitle = get_object_or_404(HRPolicySubtitle, pk=self.kwargs['subtitle_id'])
        serializer.save(subtitle=subtitle, section=None)


class HRPolicyPointDetailView(generics.RetrieveUpdateDestroyAPIView):
    """GET/PATCH/DELETE /hr/policies/points/{pk}/"""
    permission_classes = PERMISSIONS
    queryset = HRPolicyPoint.objects.all()
    serializer_class = HRPolicyPointWriteSerializer
    http_method_names = ['get', 'patch', 'delete', 'head', 'options']
