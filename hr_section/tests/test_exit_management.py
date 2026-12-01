from datetime import date, timedelta

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from accounts.models import (
    CustomUser,
    Department,
    JobDetail,
    ModulePermission,
    StaffProfile,
)
from certificates.models import CertificateRecord
from hr_section.models import (
    AssetAssignment,
    CompanyAsset,
    ExitHandover,
    ExitRequest,
)
from project_management.models import Member, ProjectManagement, ProjectMember, Task, TaskAssign


LIST_URL = reverse("hr-exit-list-create")


def detail_url(pk):
    return reverse("hr-exit-detail", kwargs={"pk": pk})


def review_url(pk):
    return reverse("hr-exit-review", kwargs={"pk": pk})


def withdraw_url(pk):
    return reverse("hr-exit-withdraw", kwargs={"pk": pk})


def handovers_url(pk):
    return reverse("hr-exit-handover-list-create", kwargs={"pk": pk})


def handover_detail_url(item_id):
    return reverse("hr-exit-handover-detail", kwargs={"item_id": item_id})


def asset_clearance_url(pk):
    return reverse("hr-exit-asset-clearance", kwargs={"pk": pk})


def settlement_url(pk):
    return reverse("hr-exit-settlement", kwargs={"pk": pk})


def experience_cert_url(pk):
    return reverse("hr-exit-experience-certificate", kwargs={"pk": pk})


def complete_url(pk):
    return reverse("hr-exit-complete", kwargs={"pk": pk})


@override_settings(ALLOWED_HOSTS=["*"])
class ExitManagementAPITests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.department = Department.objects.create(name="Engineering")

        cls.hr_user = CustomUser.objects.create_user(
            first_name="HR",
            last_name="Manager",
            email="exit.hr@pokaktechnologies.com",
            password="testpassword123",
        )
        ModulePermission.objects.create(user=cls.hr_user, module_name="hr_exit_management")
        ModulePermission.objects.create(user=cls.hr_user, module_name="hr_asset_management")

        cls.no_profile_user = CustomUser.objects.create_user(
            first_name="Plain",
            last_name="User",
            email="exit.plain@pokaktechnologies.com",
            password="testpassword123",
        )

        # Staff 1: Arjun Nair (full JobDetail + Department)
        cls.arjun_user = CustomUser.objects.create_user(
            first_name="Arjun",
            last_name="Nair",
            email="arjun.nair@pokaktechnologies.com",
            password="testpassword123",
        )
        cls.arjun = StaffProfile.objects.create(user=cls.arjun_user, phone_number="9876543210")
        cls.arjun_job = JobDetail.objects.create(
            staff=cls.arjun,
            employee_id="EMP-042",
            department=cls.department,
            role="Senior Developer",
            salary="60000.00",
            start_date=date(2024, 1, 15),
        )

        # Staff 2: Priya (successor, no JobDetail to also test missing JobDetail safety elsewhere)
        cls.priya_user = CustomUser.objects.create_user(
            first_name="Priya",
            last_name="Menon",
            email="priya.menon@pokaktechnologies.com",
            password="testpassword123",
        )
        cls.priya = StaffProfile.objects.create(user=cls.priya_user, phone_number="9876543211")

        # Staff 3: Rahul (with JobDetail but no department)
        cls.rahul_user = CustomUser.objects.create_user(
            first_name="Rahul",
            last_name="Varma",
            email="rahul.varma@pokaktechnologies.com",
            password="testpassword123",
        )
        cls.rahul = StaffProfile.objects.create(user=cls.rahul_user, phone_number="9876543212")
        JobDetail.objects.create(
            staff=cls.rahul,
            employee_id="EMP-099",
            department=None,
            role="QA Engineer",
            salary="40000.00",
            start_date=date(2025, 3, 1),
        )

    def setUp(self):
        self.client = APIClient()
        self.client.force_authenticate(user=self.hr_user)

    def _create_exit(self, staff=None, user=None, resignation_date="2026-12-01", exit_type="resignation"):
        if user:
            self.client.force_authenticate(user=user)
        payload = {
            "resignation_date": resignation_date,
            "reason": "Pursuing higher studies",
            "notice_period_days": 30,
        }
        if staff and (not user or user == self.hr_user):
            payload["staff"] = staff.id
        if exit_type != "resignation":
            payload["exit_type"] = exit_type
        return self.client.post(LIST_URL, payload, format="json")

    def test_permissions_and_staff_isolation(self):
        # User without StaffProfile and without hr_exit_management cannot submit
        self.client.force_authenticate(user=self.no_profile_user)
        resp = self.client.post(LIST_URL, {"reason": "Leaving"}, format="json")
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)

        # Arjun submits his own resignation
        resp = self._create_exit(user=self.arjun_user)
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)
        exit_id = resp.data["id"]

        # Arjun cannot submit a termination or submit for Priya
        self.assertEqual(
            self.client.post(
                LIST_URL,
                {"staff": self.priya.id, "reason": "Other"},
                format="json",
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.client.post(
                LIST_URL,
                {"exit_type": "termination", "reason": "Self term"},
                format="json",
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )

        # Priya cannot view Arjun's exit
        self.client.force_authenticate(user=self.priya_user)
        self.assertEqual(self.client.get(detail_url(exit_id)).status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(len(self.client.get(LIST_URL).data), 0)

        # Arjun cannot call HR-only endpoints
        self.client.force_authenticate(user=self.arjun_user)
        self.assertEqual(
            self.client.post(review_url(exit_id), {"action": "approve"}, format="json").status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.client.post(asset_clearance_url(exit_id), {"assets_cleared": True}, format="json").status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.client.patch(settlement_url(exit_id), {"pending_salary": "1000.00"}, format="json").status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.client.post(experience_cert_url(exit_id), {}, format="json").status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.client.post(complete_url(exit_id), {}, format="json").status_code,
            status.HTTP_403_FORBIDDEN,
        )

    def test_duplicate_and_state_transition_guards(self):
        resp = self._create_exit(user=self.arjun_user)
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)
        exit_id = resp.data["id"]

        # Duplicate pending exit blocked
        dup = self._create_exit(user=self.arjun_user)
        self.assertEqual(dup.status_code, status.HTTP_400_BAD_REQUEST)

        # HR approves -> auto LWD = 2026-12-31
        self.client.force_authenticate(user=self.hr_user)
        rev = self.client.post(
            review_url(exit_id),
            {"action": "approve", "notice_period_days": 30, "remarks": "Approved"},
            format="json",
        )
        self.assertEqual(rev.status_code, status.HTTP_200_OK)
        self.assertEqual(rev.data["status"], "approved")
        self.assertEqual(rev.data["last_working_day"], "2026-12-31")

        # Cannot re-review an approved request
        self.assertEqual(
            self.client.post(review_url(exit_id), {"action": "reject"}, format="json").status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        # Employee cannot withdraw or delete after approval
        self.client.force_authenticate(user=self.arjun_user)
        self.assertEqual(
            self.client.post(withdraw_url(exit_id), {}, format="json").status_code,
            status.HTTP_400_BAD_REQUEST,
        )
        self.assertEqual(self.client.delete(detail_url(exit_id)).status_code, status.HTTP_400_BAD_REQUEST)

        # HR can withdraw/cancel an approved request (retention)
        self.client.force_authenticate(user=self.hr_user)
        wd = self.client.post(
            withdraw_url(exit_id),
            {"remarks": "Employee decided to stay"},
            format="json",
        )
        self.assertEqual(wd.status_code, status.HTTP_200_OK)
        self.assertEqual(wd.data["status"], "withdrawn")

        # After withdrawal, employee can submit a new exit request
        new_resp = self._create_exit(user=self.arjun_user)
        self.assertEqual(new_resp.status_code, status.HTTP_201_CREATED)

    def test_handover_validation_and_pm_summary(self):
        project = ProjectManagement.objects.create(
            user=self.hr_user,
            project_name="Billing API Migration",
            start_date=date(2026, 1, 1),
            end_date=date(2027, 1, 1),
        )
        other_project = ProjectManagement.objects.create(
            user=self.hr_user,
            project_name="Other Project",
            start_date=date(2026, 1, 1),
            end_date=date(2027, 1, 1),
        )
        task = Task.objects.create(
            project=project,
            task_name="Migrate Invoices",
            description="Migrate v2 endpoints",
            end_date=date(2026, 12, 20),
            status="in_progress",
        )
        member = Member.objects.create(user=self.arjun_user)
        pm = ProjectMember.objects.create(project=project, member=member)
        TaskAssign.objects.create(assigned_by=self.hr_user, task=task, assigned_to=pm)

        resp = self._create_exit(staff=self.arjun)
        exit_id = resp.data["id"]

        # Detail includes active_projects_summary
        detail = self.client.get(detail_url(exit_id)).data
        self.assertEqual(len(detail["active_projects_summary"]["active_projects"]), 1)
        self.assertEqual(len(detail["active_projects_summary"]["open_tasks"]), 1)

        # Self-handover blocked
        bad_self = self.client.post(
            handovers_url(exit_id),
            {"title": "Self KT", "handover_to": self.arjun.id},
            format="json",
        )
        self.assertEqual(bad_self.status_code, status.HTTP_400_BAD_REQUEST)

        # Mismatched task & project blocked
        bad_proj = self.client.post(
            handovers_url(exit_id),
            {"title": "Wrong proj", "project": other_project.id, "task": task.id},
            format="json",
        )
        self.assertEqual(bad_proj.status_code, status.HTTP_400_BAD_REQUEST)

        # Valid handover creation & completion
        good = self.client.post(
            handovers_url(exit_id),
            {
                "title": "Billing API Migration",
                "project": project.id,
                "task": task.id,
                "handover_to": self.priya.id,
                "notes": "KT doc shared",
            },
            format="json",
        )
        self.assertEqual(good.status_code, status.HTTP_201_CREATED)
        ho_id = good.data["id"]

        upd = self.client.patch(
            handover_detail_url(ho_id),
            {"status": "completed"},
            format="json",
        )
        self.assertEqual(upd.status_code, status.HTTP_200_OK)
        self.assertEqual(upd.data["status"], "completed")

    def test_phase1_asset_clearance_integration_and_force_override(self):
        laptop = CompanyAsset.objects.create(
            asset_code="AST-0012",
            name="MacBook Pro 14",
            category="laptop",
            status="available",
        )
        # Assign via Phase 1 endpoint
        assign_resp = self.client.post(
            reverse("hr-asset-assign", kwargs={"pk": laptop.id}),
            {"staff": self.arjun.id, "assigned_date": "2026-01-10"},
            format="json",
        )
        self.assertEqual(assign_resp.status_code, status.HTTP_201_CREATED)
        assignment_id = assign_resp.data["id"]

        exit_id = self._create_exit(staff=self.arjun).data["id"]
        self.client.post(review_url(exit_id), {"action": "approve"}, format="json")

        # Detail shows unreturned asset from Phase 1
        detail = self.client.get(detail_url(exit_id)).data
        self.assertEqual(detail["unreturned_assets_count"], 1)
        self.assertEqual(detail["asset_clearance_summary"]["unreturned_count"], 1)

        # Cannot mark assets_cleared=True while asset is still assigned
        blocked = self.client.post(
            asset_clearance_url(exit_id),
            {"assets_cleared": True},
            format="json",
        )
        self.assertEqual(blocked.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("AST-0012", blocked.data["unreturned_asset_codes"])

        # Return asset via Phase 1 as damaged -> CompanyAsset becomes damaged, damaged_or_lost alert shows
        ret = self.client.post(
            reverse("hr-asset-assignment-return", kwargs={"assignment_id": assignment_id}),
            {"status": "damaged", "returned_date": "2026-12-30", "notes": "Cracked screen"},
            format="json",
        )
        self.assertEqual(ret.status_code, status.HTTP_200_OK)
        laptop.refresh_from_db()
        self.assertEqual(laptop.status, "damaged")

        # Now asset_clearance succeeds
        cleared = self.client.post(
            asset_clearance_url(exit_id),
            {"assets_cleared": True, "asset_clearance_notes": "Damaged deduction added to F&F"},
            format="json",
        )
        self.assertEqual(cleared.status_code, status.HTTP_200_OK)
        self.assertTrue(cleared.data["assets_cleared"])
        self.assertEqual(cleared.data["asset_clearance_summary"]["damaged_or_lost_count"], 1)

    def test_end_to_end_arjun_nair_flow_and_completion_side_effects(self):
        # 1. Assign 2 Phase 1 assets to Arjun
        macbook = CompanyAsset.objects.create(asset_code="AST-101", name="MacBook Pro", category="laptop")
        id_card = CompanyAsset.objects.create(asset_code="AST-102", name="Office ID Card", category="id_card")
        a1 = self.client.post(
            reverse("hr-asset-assign", kwargs={"pk": macbook.id}),
            {"staff": self.arjun.id, "assigned_date": "2024-01-15"},
            format="json",
        ).data["id"]
        a2 = self.client.post(
            reverse("hr-asset-assign", kwargs={"pk": id_card.id}),
            {"staff": self.arjun.id, "assigned_date": "2024-01-15"},
            format="json",
        ).data["id"]

        # Setup PM membership for Arjun
        project = ProjectManagement.objects.create(
            user=self.hr_user,
            project_name="ERP Core",
            start_date=date(2025, 1, 1),
            end_date=date(2027, 1, 1),
        )
        member = Member.objects.create(user=self.arjun_user)
        pm = ProjectMember.objects.create(project=project, member=member)

        # Grab a JWT for Arjun before completion to test BlacklistCheckMiddleware
        arjun_token = str(RefreshToken.for_user(self.arjun_user).access_token)

        # 2. Arjun submits resignation
        self.client.force_authenticate(user=self.arjun_user)
        exit_resp = self._create_exit(user=self.arjun_user, resignation_date="2026-12-01")
        self.assertEqual(exit_resp.status_code, status.HTTP_201_CREATED)
        exit_id = exit_resp.data["id"]

        # 3. HR approves with 30-day notice
        self.client.force_authenticate(user=self.hr_user)
        rev = self.client.post(
            review_url(exit_id),
            {"action": "approve", "notice_period_days": 30, "remarks": "Approved"},
            format="json",
        )
        self.assertEqual(rev.status_code, status.HTTP_200_OK)
        self.assertEqual(rev.data["last_working_day"], "2026-12-31")

        # 4. Handovers added and completed
        h1 = self.client.post(
            handovers_url(exit_id),
            {"title": "Billing API Migration", "project": project.id, "handover_to": self.priya.id},
            format="json",
        ).data["id"]
        h2 = self.client.post(
            handovers_url(exit_id),
            {"title": "Client Deployment Docs & GitHub Revocation", "handover_to": self.rahul.id},
            format="json",
        ).data["id"]
        self.client.patch(handover_detail_url(h1), {"status": "completed"}, format="json")
        self.client.patch(handover_detail_url(h2), {"status": "completed"}, format="json")

        # 5. Return Phase 1 assets and confirm clearance
        self.client.post(
            reverse("hr-asset-assignment-return", kwargs={"assignment_id": a1}),
            {"status": "returned", "returned_date": "2026-12-30"},
            format="json",
        )
        self.client.post(
            reverse("hr-asset-assignment-return", kwargs={"assignment_id": a2}),
            {"status": "returned", "returned_date": "2026-12-30"},
            format="json",
        )
        clr = self.client.post(asset_clearance_url(exit_id), {"assets_cleared": True}, format="json")
        self.assertEqual(clr.status_code, status.HTTP_200_OK)

        # 6. Final Settlement
        settle = self.client.patch(
            settlement_url(exit_id),
            {
                "pending_salary": "50000.00",
                "bonus_or_other_dues": "2000.00",
                "deductions": "3500.00",
                "settlement_status": "paid",
                "settlement_paid_date": "2026-12-31",
                "settlement_notes": "NEFT Ref #998812",
            },
            format="json",
        )
        self.assertEqual(settle.status_code, status.HTTP_200_OK)
        self.assertEqual(settle.data["net_settlement"], "48500.00")

        # 7. Experience Certificate
        cert_resp = self.client.post(experience_cert_url(exit_id), {}, format="json")
        self.assertEqual(cert_resp.status_code, status.HTTP_201_CREATED)
        cert_summary = cert_resp.data["experience_certificate_summary"]
        self.assertTrue(cert_summary["certificate_number"].startswith("CERT-EXP-"))
        self.assertEqual(cert_summary["department"], "Engineering")
        self.assertEqual(cert_summary["designation"], "Senior Developer")

        # Duplicate certificate blocked
        self.assertEqual(
            self.client.post(experience_cert_url(exit_id), {}, format="json").status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        # 8. Complete Exit
        comp = self.client.post(
            complete_url(exit_id),
            {"deactivate_user": True, "force": False},
            format="json",
        )
        self.assertEqual(comp.status_code, status.HTTP_200_OK)
        self.assertEqual(comp.data["status"], "completed")

        # Verify DB side effects
        self.arjun_job.refresh_from_db()
        self.assertEqual(self.arjun_job.status, "resigned")

        self.arjun_user.refresh_from_db()
        self.assertFalse(self.arjun_user.is_active)
        self.assertIsNotNone(self.arjun_user.force_logout_time)

        member.refresh_from_db()
        pm.refresh_from_db()
        self.assertEqual(member.status, "inactive")
        self.assertFalse(member.is_active)
        self.assertEqual(pm.status, "inactive")
        self.assertFalse(pm.is_active)

        # Verify BlacklistCheckMiddleware rejects Arjun's existing JWT
        jwt_client = APIClient()
        jwt_client.credentials(HTTP_AUTHORIZATION=f"Bearer {arjun_token}")
        blocked_jwt = jwt_client.get(LIST_URL)
        self.assertEqual(blocked_jwt.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_missing_job_detail_and_termination_flow(self):
        # Priya has no JobDetail; HR initiates a termination with force=true
        resp = self._create_exit(staff=self.priya, exit_type="termination")
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)
        exit_id = resp.data["id"]

        self.client.post(review_url(exit_id), {"action": "approve", "notice_period_days": 0}, format="json")

        # Force-complete without settlement/assets
        comp = self.client.post(complete_url(exit_id), {"force": True}, format="json")
        self.assertEqual(comp.status_code, status.HTTP_200_OK)
        self.assertEqual(comp.data["status"], "completed")

        # Issue certificate AFTER completion (force=true) without JobDetail -> no 500 error
        cert = self.client.post(experience_cert_url(exit_id), {"force": True}, format="json")
        self.assertEqual(cert.status_code, status.HTTP_201_CREATED)
        self.assertIsNone(cert.data["experience_certificate_summary"]["department"])

        # Rahul has JobDetail with department=None -> test termination sets JobDetail.status='terminated'
        rahul_exit = self._create_exit(staff=self.rahul, exit_type="termination").data["id"]
        self.client.post(review_url(rahul_exit), {"action": "approve"}, format="json")
        self.client.post(complete_url(rahul_exit), {"force": True}, format="json")
        self.rahul.job_detail.refresh_from_db()
        self.assertEqual(self.rahul.job_detail.status, "terminated")
