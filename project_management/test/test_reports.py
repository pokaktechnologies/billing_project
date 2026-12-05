import json
from datetime import date, datetime
from unittest.mock import patch

from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient, APITestCase

from accounts.models import CustomUser
from project_management.models import Member, ProjectManagement, ProjectMember, Report


class ReportStatusAndBlockingTests(APITestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = CustomUser.objects.create_user(
            email="emp1@example.com",
            password="password123",
            first_name="Alice",
            last_name="Smith",
        )
        self.member = Member.objects.create(user=self.user)
        self.project = ProjectManagement.objects.create(
            user=self.user,
            project_name="Test Project",
            start_date=date(2026, 12, 1),
            end_date=date(2026, 12, 31),
        )
        self.pm = ProjectMember.objects.create(
            project=self.project,
            member=self.member,
        )
        # Ensure created_at is before our test dates
        ProjectMember.objects.filter(id=self.pm.id).update(
            created_at=timezone.make_aware(datetime(2026, 12, 1, 9, 0, 0))
        )
        self.client.force_authenticate(user=self.user)

    def _post_report(self, payload):
        data = {
            "project": self.project.id,
            "executive_summary": "Daily progress summary",
            "tasks": json.dumps([{"task_name": "Test Task", "status": "completed", "progress_percentage": 100}]),
            "challenges": json.dumps([]),
            "links": json.dumps([]),
            **payload,
        }
        return self.client.post("/project_management/report/", data, format="multipart")

    def test_daily_on_time_submission_and_summary(self):
        now_dt = timezone.make_aware(datetime(2026, 12, 4, 17, 0, 0))
        with patch("django.utils.timezone.now", return_value=now_dt):
            res = self._post_report({"report_type": "daily", "report_date": "2026-12-04"})
            self.assertEqual(res.status_code, status.HTTP_201_CREATED, res.data)

            summary = self.client.get(
                f"/project_management/manager/daily_report_summary/?project={self.project.id}&date=2026-12-04"
            )
            self.assertEqual(summary.status_code, status.HTTP_200_OK)
            self.assertEqual(summary.data["submitted"], 1)
            self.assertEqual(summary.data["late"], 0)
            self.assertEqual(summary.data["absent"], 0)
            self.assertEqual(summary.data["employees"][0]["status"], "Submitted")

    def test_daily_late_submission_after_1830(self):
        now_dt = timezone.make_aware(datetime(2026, 12, 4, 19, 0, 0))
        with patch("django.utils.timezone.now", return_value=now_dt):
            res = self._post_report({"report_type": "daily", "report_date": "2026-12-04"})
            self.assertEqual(res.status_code, status.HTTP_201_CREATED, res.data)

            summary = self.client.get(
                f"/project_management/manager/daily_report_summary/?project={self.project.id}&date=2026-12-04"
            )
            self.assertEqual(summary.status_code, status.HTTP_200_OK)
            self.assertEqual(summary.data["late"], 1)
            self.assertEqual(summary.data["absent"], 0)
            self.assertEqual(summary.data["employees"][0]["status"], "Late")

    def test_daily_submission_blocked_next_day_and_marked_absent(self):
        next_day = timezone.make_aware(datetime(2026, 12, 5, 0, 5, 0))
        with patch("django.utils.timezone.now", return_value=next_day):
            res = self._post_report({"report_type": "daily", "report_date": "2026-12-04"})
            self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

            summary = self.client.get(
                f"/project_management/manager/daily_report_summary/?project={self.project.id}&date=2026-12-04"
            )
            self.assertEqual(summary.status_code, status.HTTP_200_OK)
            self.assertEqual(summary.data["absent"], 1)
            self.assertEqual(summary.data["pending"], 0)
            self.assertEqual(summary.data["employees"][0]["status"], "Absent")

    def test_weekly_submission_blocked_after_week_end(self):
        after_week = timezone.make_aware(datetime(2026, 12, 7, 9, 0, 0))
        with patch("django.utils.timezone.now", return_value=after_week):
            res = self._post_report(
                {"report_type": "weekly", "week_start": "2026-11-30", "week_end": "2026-12-05"}
            )
            self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

    def test_monthly_submission_blocked_after_month_end(self):
        after_month = timezone.make_aware(datetime(2027, 1, 1, 0, 1, 0))
        with patch("django.utils.timezone.now", return_value=after_month):
            res = self._post_report({"report_type": "monthly", "month": 12, "year": 2026})
            self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

    def test_staff_reports_submission_status(self):
        # Create a daily report submitted at 19:00 (Late)
        late_dt = timezone.make_aware(datetime(2026, 12, 4, 19, 0, 0))
        report = Report.objects.create(
            project=self.project,
            submitted_by=self.user,
            report_type="daily",
            report_date=date(2026, 12, 4),
        )
        Report.objects.filter(id=report.id).update(submitted_at=late_dt)

        res = self.client.get(f"/project_management/manager/staff_reports/?project={self.project.id}")
        self.assertEqual(res.status_code, status.HTTP_200_OK)

    def test_daily_edit_to_previous_date_blocked(self):
        now_dt = timezone.make_aware(datetime(2026, 12, 4, 17, 0, 0))
        with patch("django.utils.timezone.now", return_value=now_dt):
            res = self._post_report({"report_type": "daily", "report_date": "2026-12-04"})
            self.assertEqual(res.status_code, status.HTTP_201_CREATED, res.data)
            report_id = Report.objects.latest("id").id

            from project_management.serializers.reports import ReportUpdateSerializer

            report = Report.objects.get(id=report_id)
            serializer = ReportUpdateSerializer(
                instance=report,
                data={
                    "executive_summary": "Updated",
                    "report_date": "2026-12-03",
                    "tasks": [{"task_name": "Test Task", "status": "completed", "progress_percentage": 100}],
                },
                partial=True,
            )
            self.assertFalse(serializer.is_valid())
