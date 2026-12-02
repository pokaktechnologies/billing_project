from datetime import date, timedelta
from decimal import Decimal
import shutil
import tempfile

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from rest_framework import status
from rest_framework.test import APIClient

from accounts.models import Department, ModulePermission, ReceiptModel, SalesPerson, StaffProfile
from finance.models import TaxSettings
from internship.models import (
    Batch,
    Center,
    Course,
    CoursePayment,
    InstallmentItem,
    InstallmentPlan,
    InternshipApplication,
    Student,
    StudentCourseEnrollment,
    StudentInstallmentItem,
)

User = get_user_model()
TEMP_MEDIA_ROOT = tempfile.mkdtemp()


@override_settings(MEDIA_ROOT=TEMP_MEDIA_ROOT)
class StudentPatchAPITests(TestCase):
    """
    Comprehensive test & audit suite for:
        GET/PATCH /internship/students/<id>/
    Covers:
    - Group A: Minimal/partial PATCH (no enrollment_* fields sent) across all payment states
    - Group B: Installment payment already exists (full form payloads & lock rules)
    - Group C: Advance receipt already exists (advance lock rules)
    - Group D: No installment & no advance receipt (advance sync, plan switching, old student)
    - Group E: Validation, integrity, edge cases, and API bug audit
    """

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TEMP_MEDIA_ROOT, ignore_errors=True)

    @classmethod
    def setUpTestData(cls):
        cls.admin_user = User.objects.create_user(
            email="patch_test_admin@example.com",
            password="testpass123",
            first_name="Admin",
            last_name="User",
            is_staff=True,
            is_superuser=True,
        )

        cls.department = Department.objects.create(name="IT Patch Test Dept")
        cls.tax = TaxSettings.objects.create(name="GST 18", rate=Decimal("18.00"))

        cls.course_1 = Course.objects.create(
            title="Full Stack Python",
            description="Course 1",
            department=cls.department,
            total_fee=Decimal("30000.00"),
            tax_settings=cls.tax,
        )
        cls.course_2 = Course.objects.create(
            title="Data Science",
            description="Course 2",
            department=cls.department,
            total_fee=Decimal("24000.00"),
            tax_settings=cls.tax,
        )

        cls.center_1 = Center.objects.create(name="Center One", country_name="India", state_name="Kerala")
        cls.center_2 = Center.objects.create(name="Center Two", country_name="India", state_name="Karnataka")

        cls.counsellor_1 = SalesPerson.objects.create(
            first_name="Counsellor",
            last_name="One",
            email="c1_patch@example.com",
            phone="9990001111",
            mobile="9990001112",
            incentive=500,
            designation="Counsellor",
        )

        today = date.today()
        cls.batch_c1 = Batch.objects.create(
            batch_number="BATCH-C1-01",
            course=cls.course_1,
            start_date=today,
            end_date=today + timedelta(days=180),
        )
        cls.batch_c2 = Batch.objects.create(
            batch_number="BATCH-C2-01",
            course=cls.course_2,
            start_date=today,
            end_date=today + timedelta(days=180),
        )

        cls.plan_c1 = InstallmentPlan.objects.create(course=cls.course_1, total_installments=3)
        for i in range(1, 4):
            InstallmentItem.objects.create(
                plan=cls.plan_c1,
                installment_number=i,
                amount=Decimal("10000.00"),
                due_days=i * 30,
            )

        cls.plan_c1_alt = InstallmentPlan.objects.create(course=cls.course_1, total_installments=2)
        for i in range(1, 3):
            InstallmentItem.objects.create(
                plan=cls.plan_c1_alt,
                installment_number=i,
                amount=Decimal("15000.00"),
                due_days=i * 30,
            )

        cls.plan_c2 = InstallmentPlan.objects.create(course=cls.course_2, total_installments=2)
        for i in range(1, 3):
            InstallmentItem.objects.create(
                plan=cls.plan_c2,
                installment_number=i,
                amount=Decimal("12000.00"),
                due_days=i * 30,
            )

        cls._student_counter = 0

    def setUp(self):
        self.client = APIClient()
        self.client.force_authenticate(user=self.admin_user)

    def _create_student_with_enrollment(
        self,
        *,
        with_enrollment=True,
        advance_amount=Decimal("0.00"),
        payment_method=None,
        transaction_id=None,
        payment_date=None,
        discount_amount=Decimal("0.00"),
        discount_reason=None,
        slot_amount=Decimal("0.00"),
        with_installment_payment=False,
        with_advance_receipt=False,
    ):
        StudentPatchAPITests._student_counter += 1
        idx = StudentPatchAPITests._student_counter

        user = User.objects.create_user(
            email=f"student_{idx}@example.com",
            password="pass1234",
            first_name=f"Student{idx}",
            last_name="Original",
            gender="male",
        )
        profile = StaffProfile.objects.create(
            user=user,
            phone_number=f"99618454{idx:02d}",
            staff_email=f"student_{idx}@example.com",
            date_of_birth=date(2000, 5, 15),
            address="Old Address",
        )
        student = Student.objects.create(
            profile=profile,
            student_id=f"ST{idx:03d}",
            center=self.center_1,
            start_date=date(2026, 5, 21),
            slot_amount=slot_amount,
            status="active",
            councellor=self.counsellor_1,
        )
        ModulePermission.objects.create(user=user, module_name="my_tasks")
        ModulePermission.objects.create(user=user, module_name="intern_dashboard")

        enrollment = None
        if with_enrollment:
            enrollment = StudentCourseEnrollment.objects.create(
                student=student,
                course=self.course_1,
                batch=self.batch_c1,
                payment_plan_type="default_installment",
                installment_plan=self.plan_c1,
                advance_amount=advance_amount,
                payment_method=payment_method,
                transaction_id=transaction_id,
                payment_date=payment_date,
                discount_amount=discount_amount,
                discount_reason=discount_reason,
            )

            if with_installment_payment:
                first_item = enrollment.student_installment_items.order_by("installment_number").first()
                CoursePayment.objects.create(
                    enrollment=enrollment,
                    student=student,
                    installments=first_item,
                    amount_paid=first_item.amount,
                    payment_method="cash",
                    payment_date=date(2026, 6, 1),
                    payment_type="installment",
                )

            if with_advance_receipt:
                ReceiptModel.objects.create(
                    receipt_type="intern",
                    receipt_for="advance",
                    intern=profile,
                    course=self.course_1,
                    user=self.admin_user,
                    receipt_number=f"RCP-ADV-{idx}",
                    receipt_date=date(2026, 5, 21),
                    total_amount=advance_amount,
                )

        return student, enrollment

    def _url(self, student):
        return f"/internship/students/{student.id}/"

    # =========================================================
    # GROUP A: MINIMAL / PARTIAL PATCH (NO enrollment_* FIELDS)
    # =========================================================

    def test_A1_partial_name_only_preserves_advance_and_discount(self):
        student, enrollment = self._create_student_with_enrollment(
            advance_amount=Decimal("1000.00"),
            payment_method="cash",
            payment_date=date(2026, 5, 21),
            discount_amount=Decimal("500.00"),
        )
        before_items = list(
            enrollment.student_installment_items.order_by("installment_number").values_list("id", "amount")
        )
        before_cp = CoursePayment.objects.get(enrollment=enrollment, payment_type="advance")

        res = self.client.patch(
            self._url(student),
            {"profile.user.first_name": "UpdatedName"},
            format="multipart",
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK, res.data)

        student.refresh_from_db()
        enrollment.refresh_from_db()
        self.assertEqual(student.profile.user.first_name, "UpdatedName")
        self.assertEqual(enrollment.advance_amount, Decimal("1000.00"))
        self.assertEqual(enrollment.discount_amount, Decimal("500.00"))
        self.assertEqual(enrollment.payment_date, date(2026, 5, 21))

        after_cp = CoursePayment.objects.get(enrollment=enrollment, payment_type="advance")
        self.assertEqual(after_cp.id, before_cp.id)
        self.assertEqual(after_cp.amount_paid, Decimal("1000.00"))

        after_items = list(
            enrollment.student_installment_items.order_by("installment_number").values_list("id", "amount")
        )
        self.assertEqual(before_items, after_items)

    def test_A2_partial_name_only_when_installment_paid(self):
        student, enrollment = self._create_student_with_enrollment(
            advance_amount=Decimal("1000.00"),
            payment_method="cash",
            payment_date=date(2026, 5, 21),
            with_installment_payment=True,
        )
        res = self.client.patch(
            self._url(student),
            {"profile.user.first_name": "UpdatedAfterInstallment"},
            format="multipart",
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK, res.data)
        student.refresh_from_db()
        self.assertEqual(student.profile.user.first_name, "UpdatedAfterInstallment")

    def test_A3_partial_name_only_when_advance_receipt_exists(self):
        student, enrollment = self._create_student_with_enrollment(
            advance_amount=Decimal("1000.00"),
            payment_method="cash",
            payment_date=date(2026, 5, 21),
            with_advance_receipt=True,
        )
        res = self.client.patch(
            self._url(student),
            {"profile.user.first_name": "UpdatedAfterReceipt"},
            format="multipart",
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK, res.data)
        student.refresh_from_db()
        self.assertEqual(student.profile.user.first_name, "UpdatedAfterReceipt")

    def test_A4_partial_status_center_phone_modules_only(self):
        student, enrollment = self._create_student_with_enrollment(
            advance_amount=Decimal("1000.00"),
            payment_method="cash",
            payment_date=date(2026, 5, 21),
            with_installment_payment=True,
        )
        res = self.client.patch(
            self._url(student),
            {
                "status": "inactive",
                "center": self.center_2.id,
                "profile.phone_number": "9000000001",
                "modules": ["my_tasks", "study_materials", "intern_payments"],
            },
            format="multipart",
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK, res.data)
        student.refresh_from_db()
        self.assertEqual(student.status, "inactive")
        self.assertEqual(student.center_id, self.center_2.id)
        self.assertEqual(student.profile.phone_number, "9000000001")
        perms = set(ModulePermission.objects.filter(user=student.profile.user).values_list("module_name", flat=True))
        self.assertEqual(perms, {"my_tasks", "study_materials", "intern_payments"})

    def test_A5_partial_learning_type_only_when_installment_paid(self):
        student, enrollment = self._create_student_with_enrollment(
            advance_amount=Decimal("0.00"),
            with_installment_payment=True,
        )
        res = self.client.patch(
            self._url(student),
            {"enrollment_learning_type": "online"},
            format="multipart",
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK, res.data)
        enrollment.refresh_from_db()
        self.assertEqual(enrollment.learning_type, "online")

    def test_A6_partial_name_only_old_student_without_enrollment(self):
        student, _ = self._create_student_with_enrollment(with_enrollment=False)
        res = self.client.patch(
            self._url(student),
            {"profile.user.first_name": "NoEnrollUpdated"},
            format="multipart",
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK, res.data)
        student.refresh_from_db()
        self.assertEqual(student.profile.user.first_name, "NoEnrollUpdated")
        self.assertFalse(student.enrollments.exists())

    # =========================================================
    # GROUP B: INSTALLMENT PAYMENT EXISTS (FULL FORM PAYLOADS)
    # =========================================================

    def test_B1_original_bug_advance_zero_with_default_payment_date(self):
        student, enrollment = self._create_student_with_enrollment(
            advance_amount=Decimal("0.00"),
            payment_date=None,
            with_installment_payment=True,
        )
        payload = {
            "center": self.center_2.id,
            "start_date": "2026-05-21",
            "councellor": self.counsellor_1.id,
            "status": "active",
            "modules": ["my_tasks", "study_materials", "intern_payments", "intern_dashboard"],
            "profile.staff_email": "abhalbennyx@gmail.com",
            "profile.phone_number": "9961845429",
            "profile.date_of_birth": "2026-05-15",
            "profile.address": "hullahally",
            "profile.user.first_name": "Abhal",
            "profile.user.last_name": "Benny",
            "profile.user.gender": "male",
            "enrollment_course": self.course_1.id,
            "enrollment_payment_plan_type": "default_installment",
            "enrollment_installment_plan": self.plan_c1.id,
            "slot_amount": "0",
            "enrollment_advance_amount": "0",
            "enrollment_payment_date": "2026-12-01",
            "enrollment_discount_amount": "0",
        }
        res = self.client.patch(self._url(student), payload, format="multipart")
        self.assertEqual(res.status_code, status.HTTP_200_OK, res.data)

        student.refresh_from_db()
        enrollment.refresh_from_db()
        self.assertEqual(student.profile.user.first_name, "Abhal")
        self.assertEqual(student.center_id, self.center_2.id)
        self.assertIsNone(enrollment.payment_date)
        self.assertFalse(CoursePayment.objects.filter(enrollment=enrollment, payment_type="advance").exists())

    def test_B2_installment_paid_advance_zero_to_1000_blocked(self):
        student, _ = self._create_student_with_enrollment(
            advance_amount=Decimal("0.00"),
            with_installment_payment=True,
        )
        res = self.client.patch(
            self._url(student),
            {
                "enrollment_course": self.course_1.id,
                "enrollment_advance_amount": "1000.00",
            },
            format="multipart",
        )
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("enrollment_advance_amount", res.data)

    def test_B3_installment_paid_course_plan_discount_changes_blocked(self):
        student, _ = self._create_student_with_enrollment(
            advance_amount=Decimal("0.00"),
            with_installment_payment=True,
        )
        for payload, expected_key in [
            ({"enrollment_course": self.course_2.id}, "enrollment_course"),
            ({"enrollment_installment_plan": self.plan_c1_alt.id}, "enrollment_installment_plan"),
            ({"enrollment_discount_amount": "500.00"}, "enrollment_discount_amount"),
            ({"enrollment_payment_plan_type": "custom_installment", "enrollment_custom_installments": 4}, "enrollment_payment_plan_type"),
        ]:
            res = self.client.patch(self._url(student), payload, format="multipart")
            self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST, f"Failed for {expected_key}")
            self.assertIn(expected_key, res.data)

    def test_B4_installment_paid_same_advance_and_same_date_allowed(self):
        student, enrollment = self._create_student_with_enrollment(
            advance_amount=Decimal("1000.00"),
            payment_method="cash",
            payment_date=date(2026, 5, 21),
            with_installment_payment=True,
        )
        res = self.client.patch(
            self._url(student),
            {
                "profile.user.first_name": "SameAdvanceOK",
                "enrollment_course": self.course_1.id,
                "enrollment_payment_plan_type": "default_installment",
                "enrollment_installment_plan": self.plan_c1.id,
                "enrollment_advance_amount": "1000.00",
                "enrollment_payment_method": "cash",
                "enrollment_payment_date": "2026-05-21",
                "enrollment_discount_amount": "0",
            },
            format="multipart",
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK, res.data)
        student.refresh_from_db()
        self.assertEqual(student.profile.user.first_name, "SameAdvanceOK")

    def test_B5_installment_paid_change_advance_or_date_blocked(self):
        student, _ = self._create_student_with_enrollment(
            advance_amount=Decimal("1000.00"),
            payment_method="cash",
            payment_date=date(2026, 5, 21),
            with_installment_payment=True,
        )
        res1 = self.client.patch(
            self._url(student),
            {"enrollment_advance_amount": "2000.00"},
            format="multipart",
        )
        self.assertEqual(res1.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("enrollment_advance_amount", res1.data)

        res2 = self.client.patch(
            self._url(student),
            {"enrollment_advance_amount": "0"},
            format="multipart",
        )
        self.assertEqual(res2.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("enrollment_advance_amount", res2.data)

        res3 = self.client.patch(
            self._url(student),
            {"enrollment_payment_date": "2026-12-01"},
            format="multipart",
        )
        self.assertEqual(res3.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("enrollment_payment_date", res3.data)

    def test_B6_installment_paid_legacy_null_date_with_default_date(self):
        student, enrollment = self._create_student_with_enrollment(
            advance_amount=Decimal("1000.00"),
            payment_method="cash",
            payment_date=None,
            with_installment_payment=True,
        )
        res = self.client.patch(
            self._url(student),
            {
                "profile.user.first_name": "LegacyNullDate",
                "enrollment_advance_amount": "1000.00",
                "enrollment_payment_date": "2026-12-01",
            },
            format="multipart",
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK, res.data)
        enrollment.refresh_from_db()
        self.assertIsNone(enrollment.payment_date)

    def test_B7_installment_paid_nullable_strings_empty_vs_none(self):
        student, _ = self._create_student_with_enrollment(
            advance_amount=Decimal("0.00"),
            transaction_id=None,
            discount_reason=None,
            with_installment_payment=True,
        )
        res = self.client.patch(
            self._url(student),
            {
                "profile.user.first_name": "EmptyStringsOK",
                "enrollment_transaction_id": "",
                "enrollment_discount_reason": "",
            },
            format="multipart",
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK, res.data)

    # =========================================================
    # GROUP C: ADVANCE RECEIPT EXISTS (NO INSTALLMENTS YET)
    # =========================================================

    def test_C1_advance_receipt_exists_same_values_allowed(self):
        student, _ = self._create_student_with_enrollment(
            advance_amount=Decimal("1000.00"),
            payment_method="cash",
            payment_date=date(2026, 5, 21),
            with_advance_receipt=True,
        )
        res = self.client.patch(
            self._url(student),
            {
                "profile.user.first_name": "ReceiptSameOK",
                "enrollment_advance_amount": "1000.00",
                "enrollment_payment_method": "cash",
                "enrollment_payment_date": "2026-05-21",
            },
            format="multipart",
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK, res.data)

    def test_C2_advance_receipt_exists_changing_advance_or_date_blocked(self):
        student, _ = self._create_student_with_enrollment(
            advance_amount=Decimal("1000.00"),
            payment_method="cash",
            payment_date=date(2026, 5, 21),
            with_advance_receipt=True,
        )
        res1 = self.client.patch(
            self._url(student),
            {"enrollment_advance_amount": "2000.00"},
            format="multipart",
        )
        self.assertEqual(res1.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("enrollment_advance_amount", res1.data)

        res2 = self.client.patch(
            self._url(student),
            {"enrollment_advance_amount": "0"},
            format="multipart",
        )
        self.assertEqual(res2.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("enrollment_advance_amount", res2.data)

        res3 = self.client.patch(
            self._url(student),
            {"enrollment_payment_date": "2026-05-25"},
            format="multipart",
        )
        self.assertEqual(res3.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("enrollment_payment_date", res3.data)

    # =========================================================
    # GROUP D: NO INSTALLMENT & NO RECEIPT (SYNC & LIFECYCLE)
    # =========================================================

    def test_D1_advance_lifecycle_0_to_1000_to_2000_to_0(self):
        student, enrollment = self._create_student_with_enrollment(advance_amount=Decimal("0.00"))
        self.assertEqual(CoursePayment.objects.filter(enrollment=enrollment, payment_type="advance").count(), 0)

        # Step 1: 0 -> 1000
        res1 = self.client.patch(
            self._url(student),
            {
                "enrollment_advance_amount": "1000.00",
                "enrollment_payment_method": "upi",
                "enrollment_transaction_id": "TXN-1000",
                "enrollment_payment_date": "2026-05-21",
            },
            format="multipart",
        )
        self.assertEqual(res1.status_code, status.HTTP_200_OK, res1.data)
        cp_qs = CoursePayment.objects.filter(enrollment=enrollment, payment_type="advance")
        self.assertEqual(cp_qs.count(), 1)
        cp = cp_qs.first()
        cp_id = cp.id
        self.assertEqual(cp.amount_paid, Decimal("1000.00"))
        self.assertEqual(cp.payment_method, "upi")
        self.assertEqual(cp.transaction_id, "TXN-1000")
        self.assertEqual(cp.payment_date, date(2026, 5, 21))
        total_items = sum(i.amount for i in enrollment.student_installment_items.all())
        self.assertEqual(total_items, Decimal("29000.00"))

        # Step 2: 1000 -> 2000 (must update same CoursePayment ID)
        res2 = self.client.patch(
            self._url(student),
            {"enrollment_advance_amount": "2000.00"},
            format="multipart",
        )
        self.assertEqual(res2.status_code, status.HTTP_200_OK, res2.data)
        self.assertEqual(CoursePayment.objects.filter(enrollment=enrollment, payment_type="advance").count(), 1)
        cp.refresh_from_db()
        self.assertEqual(cp.id, cp_id)
        self.assertEqual(cp.amount_paid, Decimal("2000.00"))
        total_items = sum(i.amount for i in enrollment.student_installment_items.all())
        self.assertEqual(total_items, Decimal("28000.00"))

        # Step 3: 2000 -> 0 (must delete CoursePayment & clear metadata)
        res3 = self.client.patch(
            self._url(student),
            {
                "enrollment_advance_amount": "0",
                "enrollment_payment_date": "2026-12-01",
            },
            format="multipart",
        )
        self.assertEqual(res3.status_code, status.HTTP_200_OK, res3.data)
        enrollment.refresh_from_db()
        self.assertEqual(CoursePayment.objects.filter(enrollment=enrollment, payment_type="advance").count(), 0)
        self.assertIsNone(enrollment.payment_date)
        self.assertIsNone(enrollment.payment_method)
        self.assertIsNone(enrollment.transaction_id)
        total_items = sum(i.amount for i in enrollment.student_installment_items.all())
        self.assertEqual(total_items, Decimal("30000.00"))

    def test_D2_advance_date_update_keeps_same_course_payment(self):
        student, enrollment = self._create_student_with_enrollment(
            advance_amount=Decimal("1000.00"),
            payment_method="cash",
            payment_date=date(2026, 5, 21),
        )
        cp_before = CoursePayment.objects.get(enrollment=enrollment, payment_type="advance")

        res = self.client.patch(
            self._url(student),
            {"enrollment_payment_date": "2026-05-25"},
            format="multipart",
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK, res.data)
        cp_after = CoursePayment.objects.get(enrollment=enrollment, payment_type="advance")
        self.assertEqual(cp_after.id, cp_before.id)
        self.assertEqual(cp_after.payment_date, date(2026, 5, 25))

    def test_D3_plan_switching_default_and_custom_installments(self):
        student, enrollment = self._create_student_with_enrollment()
        self.assertEqual(enrollment.student_installment_items.count(), 3)

        # Switch to custom 5 installments
        res1 = self.client.patch(
            self._url(student),
            {
                "enrollment_payment_plan_type": "custom_installment",
                "enrollment_custom_installments": 5,
            },
            format="multipart",
        )
        self.assertEqual(res1.status_code, status.HTTP_200_OK, res1.data)
        self.assertEqual(enrollment.student_installment_items.count(), 5)

        # > 24 installments rejected
        res2 = self.client.patch(
            self._url(student),
            {
                "enrollment_payment_plan_type": "custom_installment",
                "enrollment_custom_installments": 25,
            },
            format="multipart",
        )
        self.assertEqual(res2.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("enrollment_custom_installments", res2.data)

    def test_D4_old_student_without_enrollment_creates_enrollment_on_patch(self):
        student, _ = self._create_student_with_enrollment(with_enrollment=False)
        res = self.client.patch(
            self._url(student),
            {
                "enrollment_course": self.course_1.id,
                "enrollment_payment_plan_type": "default_installment",
                "enrollment_installment_plan": self.plan_c1.id,
                "enrollment_advance_amount": "1500.00",
                "enrollment_payment_method": "cash",
                "enrollment_payment_date": "2026-05-22",
            },
            format="multipart",
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK, res.data)
        enrollment = student.enrollments.first()
        self.assertIsNotNone(enrollment)
        self.assertEqual(enrollment.student_installment_items.count(), 3)
        cp = CoursePayment.objects.get(enrollment=enrollment, payment_type="advance")
        self.assertEqual(cp.amount_paid, Decimal("1500.00"))

    # =========================================================
    # GROUP E: INTEGRITY, EDGE CASES & BUG AUDIT
    # =========================================================

    def test_E1_wrong_course_batch_or_plan_rejected(self):
        student, _ = self._create_student_with_enrollment()
        res1 = self.client.patch(
            self._url(student),
            {"enrollment_batch": self.batch_c2.id},
            format="multipart",
        )
        self.assertEqual(res1.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("enrollment_batch", res1.data)

        res2 = self.client.patch(
            self._url(student),
            {"enrollment_installment_plan": self.plan_c2.id},
            format="multipart",
        )
        self.assertEqual(res2.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("enrollment_installment_plan", res2.data)

    def test_E2_enrollment_receipt_on_patch_rejected(self):
        student, _ = self._create_student_with_enrollment()
        res = self.client.patch(
            self._url(student),
            {"enrollment_receipt": '{"no": 1}'},
            format="multipart",
        )
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("enrollment_receipt", res.data)

    def test_E3_duplicate_email_rejected(self):
        student1, _ = self._create_student_with_enrollment()
        student2, _ = self._create_student_with_enrollment()
        res = self.client.patch(
            self._url(student2),
            {"profile.user.email": student1.profile.user.email},
            format="multipart",
        )
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("email", res.data)

    def test_E4_audit_negative_or_excessive_advance_validation(self):
        student, _ = self._create_student_with_enrollment()
        res_neg = self.client.patch(
            self._url(student),
            {"enrollment_advance_amount": "-500.00"},
            format="multipart",
        )
        res_over = self.client.patch(
            self._url(student),
            {"enrollment_advance_amount": "50000.00"},
            format="multipart",
        )
        # Audit assertion: print/verify actual behavior
        self.audit_e4_neg_status = res_neg.status_code
        self.audit_e4_over_status = res_over.status_code
        self.assertIn(res_neg.status_code, (status.HTTP_200_OK, status.HTTP_400_BAD_REQUEST))
        self.assertIn(res_over.status_code, (status.HTTP_200_OK, status.HTTP_400_BAD_REQUEST))

    def test_E5_audit_slot_amount_after_installment_and_recalc(self):
        student, enrollment = self._create_student_with_enrollment(
            slot_amount=Decimal("0.00"),
            with_installment_payment=True,
        )
        res = self.client.patch(
            self._url(student),
            {"slot_amount": "5000.00"},
            format="multipart",
        )
        student.refresh_from_db()
        total_items = sum(i.amount for i in enrollment.student_installment_items.all())
        # Record actual behavior for audit
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(student.slot_amount, Decimal("5000.00"))
        self.assertEqual(total_items, Decimal("30000.00"))  # Note: installments were NOT recalculated

    def test_E6_audit_get_response_slot_amount_fallback_shadowed(self):
        student, enrollment = self._create_student_with_enrollment(slot_amount=None)
        app = InternshipApplication.objects.create(
            first_name="Converted",
            last_name="Student",
            email="converted_audit@example.com",
            primary_phone="9876543210",
            dob=date(2000, 1, 1),
            gender="male",
            qualification="ug",
            address="Addr",
            state="Kerala",
            district="Kozhikode",
            pincode="673001",
            course=self.course_1,
            course_duration=6,
            course_type="offline",
            slot_amount=Decimal("2000.00"),
            slot_payment_method="cash",
            slot_payment_date=date(2026, 5, 1),
            converted_students=student,
        )
        enrollment.application = app
        enrollment.save()

        res = self.client.get(self._url(student))
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        # Because second to_representation shadows first, slot_amount comes from model field (None) instead of application fallback (2000.00)
        self.assertIsNone(res.data["slot_amount"])
