from datetime import date

from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from accounts.models import CustomUser, JobDetail, ModulePermission, StaffProfile
from hr_section.models import AssetAssignment, CompanyAsset


LIST_URL = reverse("hr-asset-list-create")
ASSIGNMENT_LIST_URL = reverse("hr-asset-assignment-list")


def detail_url(pk):
    return reverse("hr-asset-detail", kwargs={"pk": pk})


def assign_url(pk):
    return reverse("hr-asset-assign", kwargs={"pk": pk})


def return_url(assignment_id):
    return reverse("hr-asset-assignment-return", kwargs={"assignment_id": assignment_id})


def staff_assets_url(staff_id):
    return reverse("hr-asset-staff-detail", kwargs={"staff_id": staff_id})


@override_settings(ALLOWED_HOSTS=["*"])
class AssetManagementAPITests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.superuser = CustomUser.objects.create_user(
            first_name="Admin",
            last_name="User",
            email="asset.admin@pokaktechnologies.com",
            password="testpassword123",
            is_staff=True,
            is_superuser=True,
        )
        cls.hr_user = CustomUser.objects.create_user(
            first_name="HR",
            last_name="Executive",
            email="asset.hr@pokaktechnologies.com",
            password="testpassword123",
        )
        ModulePermission.objects.create(user=cls.hr_user, module_name="hr_asset_management")

        cls.no_perm_user = CustomUser.objects.create_user(
            first_name="Regular",
            last_name="User",
            email="asset.noperm@pokaktechnologies.com",
            password="testpassword123",
        )

        cls.staff_user_1 = CustomUser.objects.create_user(
            first_name="Alice",
            last_name="Developer",
            email="alice.dev@pokaktechnologies.com",
            password="testpassword123",
        )
        cls.staff_1 = StaffProfile.objects.create(user=cls.staff_user_1, phone_number="9876543210")
        JobDetail.objects.create(
            staff=cls.staff_1,
            employee_id="EMP-ASSET-001",
            role="Developer",
            salary="50000.00",
            start_date=date(2025, 1, 1),
        )

        cls.staff_user_2 = CustomUser.objects.create_user(
            first_name="Bob",
            last_name="Designer",
            email="bob.des@pokaktechnologies.com",
            password="testpassword123",
        )
        cls.staff_2 = StaffProfile.objects.create(user=cls.staff_user_2, phone_number="9876543211")

    def setUp(self):
        self.client = APIClient()
        self.client.force_authenticate(user=self.hr_user)

    def _create_asset(self, **overrides):
        payload = {
            "asset_code": "AST-1001",
            "name": "MacBook Pro 14",
            "category": "laptop",
            "serial_number": "SN-MBP-001",
            "purchase_date": "2026-01-15",
            "notes": "M3 Pro 18GB",
        }
        payload.update(overrides)
        return self.client.post(LIST_URL, payload, format="json")

    # ------------------------------------------------------------------
    # Permissions
    # ------------------------------------------------------------------
    def test_unauthenticated_denied(self):
        response = APIClient().get(LIST_URL)
        self.assertIn(response.status_code, (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN))

    def test_user_without_module_permission_denied(self):
        client = APIClient()
        client.force_authenticate(user=self.no_perm_user)
        response = client.get(LIST_URL)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_superuser_allowed(self):
        client = APIClient()
        client.force_authenticate(user=self.superuser)
        response = client.get(LIST_URL)
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    # ------------------------------------------------------------------
    # Inventory CRUD & Filtering
    # ------------------------------------------------------------------
    def test_create_list_retrieve_patch_delete_asset(self):
        create_res = self._create_asset()
        self.assertEqual(create_res.status_code, status.HTTP_201_CREATED, create_res.data)
        asset_id = create_res.data["id"]
        self.assertEqual(create_res.data["status"], "available")
        self.assertIsNone(create_res.data["current_assignment"])

        list_res = self.client.get(LIST_URL)
        self.assertEqual(list_res.status_code, status.HTTP_200_OK)
        self.assertEqual(len(list_res.data), 1)

        detail_res = self.client.get(detail_url(asset_id))
        self.assertEqual(detail_res.status_code, status.HTTP_200_OK)
        self.assertEqual(detail_res.data["asset_code"], "AST-1001")
        self.assertEqual(detail_res.data["assignments"], [])

        patch_res = self.client.patch(
            detail_url(asset_id),
            {"name": "MacBook Pro 14 (Upgraded)", "status": "retired"},
            format="json",
        )
        self.assertEqual(patch_res.status_code, status.HTTP_200_OK, patch_res.data)
        self.assertEqual(patch_res.data["name"], "MacBook Pro 14 (Upgraded)")
        self.assertEqual(patch_res.data["status"], "retired")

        del_res = self.client.delete(detail_url(asset_id))
        self.assertEqual(del_res.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(CompanyAsset.objects.filter(pk=asset_id).exists())

    def test_blank_serial_numbers_allowed_for_multiple_assets(self):
        r1 = self._create_asset(asset_code="AST-2001", name="Office Chair 1", category="furniture", serial_number="")
        r2 = self._create_asset(asset_code="AST-2002", name="Office Chair 2", category="furniture", serial_number="   ")
        self.assertEqual(r1.status_code, status.HTTP_201_CREATED, r1.data)
        self.assertEqual(r2.status_code, status.HTTP_201_CREATED, r2.data)
        self.assertIsNone(r1.data["serial_number"])
        self.assertIsNone(r2.data["serial_number"])

    def test_duplicate_serial_number_and_asset_code_rejected(self):
        self._create_asset(asset_code="AST-3001", serial_number="SN-UNIQ-1")
        dup_code = self._create_asset(asset_code="AST-3001", serial_number="SN-UNIQ-2")
        dup_sn = self._create_asset(asset_code="AST-3002", serial_number="SN-UNIQ-1")
        self.assertEqual(dup_code.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(dup_sn.status_code, status.HTTP_400_BAD_REQUEST)

    def test_filter_and_search_assets(self):
        self._create_asset(asset_code="AST-4001", name="Dell Monitor", category="monitor", serial_number="SN-MON-1")
        self._create_asset(asset_code="AST-4002", name="iPhone 15", category="mobile", serial_number="SN-MOB-1", status="damaged")

        by_cat = self.client.get(LIST_URL, {"category": "monitor"})
        self.assertEqual(len(by_cat.data), 1)
        self.assertEqual(by_cat.data[0]["asset_code"], "AST-4001")

        by_status = self.client.get(LIST_URL, {"status": "damaged"})
        self.assertEqual(len(by_status.data), 1)
        self.assertEqual(by_status.data[0]["asset_code"], "AST-4002")

        by_search = self.client.get(LIST_URL, {"search": "iPhone"})
        self.assertEqual(len(by_search.data), 1)
        self.assertEqual(by_search.data[0]["asset_code"], "AST-4002")

    # ------------------------------------------------------------------
    # Assignment & Return Lifecycle
    # ------------------------------------------------------------------
    def test_assign_and_return_lifecycle_with_reassignment(self):
        asset_id = self._create_asset(asset_code="AST-5001", serial_number="SN-5001").data["id"]

        # Assign to staff_1
        assign_res = self.client.post(
            assign_url(asset_id),
            {"staff": self.staff_1.id, "assigned_date": "2026-02-01", "notes": "Issued for project"},
            format="json",
        )
        self.assertEqual(assign_res.status_code, status.HTTP_201_CREATED, assign_res.data)
        assignment_id = assign_res.data["id"]
        self.assertEqual(assign_res.data["status"], "assigned")
        self.assertEqual(assign_res.data["assigned_by"], self.hr_user.id)
        self.assertEqual(assign_res.data["employee_id"], "EMP-ASSET-001")

        asset = CompanyAsset.objects.get(pk=asset_id)
        self.assertEqual(asset.status, "assigned")

        # Return as returned -> asset becomes available again
        ret_res = self.client.post(
            return_url(assignment_id),
            {"status": "returned", "returned_date": "2026-02-15", "notes": "Good condition"},
            format="json",
        )
        self.assertEqual(ret_res.status_code, status.HTTP_200_OK, ret_res.data)
        self.assertEqual(ret_res.data["status"], "returned")
        self.assertEqual(ret_res.data["returned_date"], "2026-02-15")

        asset.refresh_from_db()
        self.assertEqual(asset.status, "available")

        # Re-assign to staff_2 and return as damaged
        assign_2 = self.client.post(
            assign_url(asset_id),
            {"staff": self.staff_2.id, "assigned_date": "2026-02-20"},
            format="json",
        )
        self.assertEqual(assign_2.status_code, status.HTTP_201_CREATED)
        ret_2 = self.client.post(
            return_url(assign_2.data["id"]),
            {"status": "damaged", "returned_date": "2026-02-25", "notes": "Cracked screen"},
            format="json",
        )
        self.assertEqual(ret_2.status_code, status.HTTP_200_OK)
        asset.refresh_from_db()
        self.assertEqual(asset.status, "damaged")

    def test_return_as_lost_updates_asset_status(self):
        asset_id = self._create_asset(asset_code="AST-5002", serial_number="SN-5002").data["id"]
        assign_res = self.client.post(
            assign_url(asset_id),
            {"staff": self.staff_1.id, "assigned_date": "2026-03-01"},
            format="json",
        )
        ret_res = self.client.post(
            return_url(assign_res.data["id"]),
            {"status": "lost", "returned_date": "2026-03-10"},
            format="json",
        )
        self.assertEqual(ret_res.status_code, status.HTTP_200_OK)
        self.assertEqual(CompanyAsset.objects.get(pk=asset_id).status, "lost")

    # ------------------------------------------------------------------
    # Safeguards
    # ------------------------------------------------------------------
    def test_cannot_assign_non_available_asset(self):
        for non_available_status in ("damaged", "lost", "retired"):
            asset_id = self._create_asset(
                asset_code=f"AST-NA-{non_available_status}",
                serial_number=None,
                status=non_available_status,
            ).data["id"]
            res = self.client.post(assign_url(asset_id), {"staff": self.staff_1.id}, format="json")
            self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

        # Also cannot assign an already assigned asset
        avail_id = self._create_asset(asset_code="AST-NA-assigned", serial_number=None).data["id"]
        self.client.post(assign_url(avail_id), {"staff": self.staff_1.id}, format="json")
        res_dup = self.client.post(assign_url(avail_id), {"staff": self.staff_2.id}, format="json")
        self.assertEqual(res_dup.status_code, status.HTTP_400_BAD_REQUEST)

    def test_cannot_delete_assigned_asset(self):
        asset_id = self._create_asset(asset_code="AST-DEL-1", serial_number=None).data["id"]
        self.client.post(assign_url(asset_id), {"staff": self.staff_1.id}, format="json")

        del_res = self.client.delete(detail_url(asset_id))
        self.assertEqual(del_res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertTrue(CompanyAsset.objects.filter(pk=asset_id).exists())

    def test_cannot_directly_set_assigned_status_or_override_via_patch(self):
        bad_create = self._create_asset(asset_code="AST-BAD-1", status="assigned")
        self.assertEqual(bad_create.status_code, status.HTTP_400_BAD_REQUEST)

        asset_id = self._create_asset(asset_code="AST-BAD-2", serial_number=None).data["id"]
        bad_patch = self.client.patch(detail_url(asset_id), {"status": "assigned"}, format="json")
        self.assertEqual(bad_patch.status_code, status.HTTP_400_BAD_REQUEST)

        self.client.post(assign_url(asset_id), {"staff": self.staff_1.id}, format="json")
        override_patch = self.client.patch(detail_url(asset_id), {"status": "available"}, format="json")
        self.assertEqual(override_patch.status_code, status.HTTP_400_BAD_REQUEST)

    def test_return_safeguards(self):
        asset_id = self._create_asset(asset_code="AST-RET-1", serial_number=None).data["id"]
        assign_res = self.client.post(
            assign_url(asset_id),
            {"staff": self.staff_1.id, "assigned_date": "2026-04-10"},
            format="json",
        )
        assignment_id = assign_res.data["id"]

        # Returned date before assigned date
        early_ret = self.client.post(
            return_url(assignment_id),
            {"status": "returned", "returned_date": "2026-04-05"},
            format="json",
        )
        self.assertEqual(early_ret.status_code, status.HTTP_400_BAD_REQUEST)

        # Valid return
        ok_ret = self.client.post(
            return_url(assignment_id),
            {"status": "returned", "returned_date": "2026-04-12"},
            format="json",
        )
        self.assertEqual(ok_ret.status_code, status.HTTP_200_OK)

        # Re-returning closed assignment blocked
        repeat_ret = self.client.post(
            return_url(assignment_id),
            {"status": "returned", "returned_date": "2026-04-13"},
            format="json",
        )
        self.assertEqual(repeat_ret.status_code, status.HTTP_400_BAD_REQUEST)

    # ------------------------------------------------------------------
    # History & Staff Endpoints
    # ------------------------------------------------------------------
    def test_assignment_history_and_staff_assets_endpoints(self):
        a1 = self._create_asset(asset_code="AST-H-1", serial_number=None).data["id"]
        a2 = self._create_asset(asset_code="AST-H-2", serial_number=None).data["id"]

        asgn1 = self.client.post(
            assign_url(a1),
            {"staff": self.staff_1.id, "assigned_date": "2026-05-01"},
            format="json",
        ).data["id"]
        self.client.post(
            assign_url(a2),
            {"staff": self.staff_1.id, "assigned_date": "2026-05-02"},
            format="json",
        )
        # Return a1 so staff_1 has 1 active and 2 total history records
        self.client.post(
            return_url(asgn1),
            {"status": "returned", "returned_date": "2026-05-05"},
            format="json",
        )

        hist_res = self.client.get(ASSIGNMENT_LIST_URL, {"staff": self.staff_1.id, "status": "assigned"})
        self.assertEqual(hist_res.status_code, status.HTTP_200_OK)
        self.assertEqual(len(hist_res.data), 1)
        self.assertEqual(hist_res.data[0]["asset"], a2)

        staff_res = self.client.get(staff_assets_url(self.staff_1.id))
        self.assertEqual(staff_res.status_code, status.HTTP_200_OK)
        self.assertEqual(staff_res.data["staff"]["employee_id"], "EMP-ASSET-001")
        self.assertEqual(staff_res.data["active_count"], 1)
        self.assertEqual(len(staff_res.data["current_assets"]), 1)
        self.assertEqual(len(staff_res.data["assignment_history"]), 2)

        missing_staff = self.client.get(staff_assets_url(999999))
        self.assertEqual(missing_staff.status_code, status.HTTP_404_NOT_FOUND)
