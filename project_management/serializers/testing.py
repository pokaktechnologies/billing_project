
from rest_framework import serializers

from ..models.testing import BugReport
from accounts.models import CustomUser
from ..models import ProjectMember
from urllib.parse import urlsplit


class BugReportSerializer(serializers.ModelSerializer):

    project_name = serializers.CharField(
        source='project.project_name',
        read_only=True
    )

    reported_by_name = serializers.CharField(
        source='reported_by.first_name',
        read_only=True
    )

    fixed_by_name = serializers.CharField(
        source='fixed_by.first_name',
        read_only=True,
        allow_null=True
    )

    assigned_frontend_developer = serializers.PrimaryKeyRelatedField(
        queryset=CustomUser.objects.all(),
        required=False,
        allow_null=True,
    )

    assigned_backend_developer = serializers.PrimaryKeyRelatedField(
        queryset=CustomUser.objects.all(),
        required=False,
        allow_null=True,
    )

    fixed_members = serializers.SerializerMethodField()

    def validate(self, attrs):
        project = attrs.get(
            'project',
            getattr(self.instance, 'project', None)
        )

        assigned_frontend = attrs.get(
            'assigned_frontend_developer',
            getattr(self.instance, 'assigned_frontend_developer', None)
        )

        assigned_backend = attrs.get(
            'assigned_backend_developer',
            getattr(self.instance, 'assigned_backend_developer', None)
        )

        if project is None:
            raise serializers.ValidationError({
                'project': 'Project is required.'
            })

        assignments = [
            (
                'assigned_frontend_developer',
                assigned_frontend,
            ),
            (
                'assigned_backend_developer',
                assigned_backend,
            ),
        ]

        for field_name, user in assignments:
            if user is None:
                continue

            is_project_member = ProjectMember.objects.filter(
                project=project,
                member__user=user,
            ).exists()

            if not is_project_member:
                raise serializers.ValidationError({
                    field_name: 'Selected developer is not a member of this project.'
                })

        return attrs

    def validate_screenshot_url(self, value):
        if not value:
            return value

        try:
            parsed_url = urlsplit(value)
        except ValueError:
            raise serializers.ValidationError(
                'Enter a valid HTTP or HTTPS URL.'
            )

        if (
            parsed_url.scheme.lower() not in ('http', 'https')
            or not parsed_url.hostname
            or parsed_url.username
            or parsed_url.password
        ):
            raise serializers.ValidationError(
                'Enter a valid HTTP or HTTPS URL.'
            )

        return value

    class Meta:
        model = BugReport

        fields = [
            'id',
            'bug_id',

            'project',
            'project_name',

            'module',
            'title',

            'steps_to_reproduce',
            'expected_result',
            'actual_result',

            'screenshot',
            'screenshot_url',

            'severity',
            'status',

            'qa_command',
            'developer_command',

            'reported_by',
            'reported_by_name',

            'fixed_by',
            'fixed_by_name',
            'fixed_members',

            'assigned_frontend_developer',
            'assigned_backend_developer',

            'created_at',
            'updated_at',

            'fixed_at',
            'verified_at',
        ]

        read_only_fields = [
            'id',
            'bug_id',
            'status',

            'reported_by',
            'reported_by_name',

            'fixed_by',
            'fixed_by_name',
            'fixed_members',

            'created_at',
            'updated_at',

            'fixed_at',
            'verified_at',
        ]



    def get_fixed_members(self, obj):
        if obj.status != 'fixed':
            return []

        members = []
        seen_ids = set()

        for user in (
            obj.assigned_frontend_developer,
            obj.assigned_backend_developer,
        ):
            if user and user.id not in seen_ids:
                seen_ids.add(user.id)
                members.append({
                    "id": user.id,
                    "name": user.get_full_name().strip() or user.username,
                })

        return members
