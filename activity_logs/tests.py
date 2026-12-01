from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.test import TestCase
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.test import APIRequestFactory, force_authenticate

from .base_view import BaseAPIView
from .models import ActivityLog
from .utils import create_log, get_current_user, set_current_user


class _DummySuccessView(BaseAPIView):
    def get(self, request):
        return Response({"user_set": get_current_user() == request.user})


class _DummyErrorView(BaseAPIView):
    def get(self, request):
        raise RuntimeError("boom")


class ActivityLogsRegressionTests(TestCase):
    def setUp(self):
        set_current_user(None)
        User = get_user_model()
        self.user = User.objects.create_user(
            first_name="Test",
            last_name="User",
            email="activity-test@example.com",
            password="password123",
            is_staff=True,
            is_superuser=True,
        )
        self.factory = APIRequestFactory()

    def tearDown(self):
        set_current_user(None)
        super().tearDown()

    def test_current_user_cleared_after_base_api_view_success_and_error(self):
        request = self.factory.get("/dummy-success/")
        force_authenticate(request, user=self.user)
        response = _DummySuccessView.as_view()(request)

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data["user_set"])
        self.assertIsNone(get_current_user())

        err_request = self.factory.get("/dummy-error/")
        force_authenticate(err_request, user=self.user)
        with self.assertRaises(RuntimeError):
            _DummyErrorView.as_view()(err_request)

        self.assertIsNone(get_current_user())

    def test_admin_login_succeeds_after_authenticated_api_request(self):
        api_request = self.factory.get("/dummy-success/")
        force_authenticate(api_request, user=self.user)
        _DummySuccessView.as_view()(api_request)

        response = self.client.post(
            "/admin/login/?next=/admin/",
            {"username": self.user.email, "password": "password123"},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, "/admin/")

    def test_saving_session_while_current_user_set_does_not_crash_or_log(self):
        set_current_user(self.user)
        Session.objects.create(
            session_key="testsessionkey1234567890",
            session_data="{}",
            expire_date=timezone.now() + timedelta(hours=1),
        )
        self.assertEqual(ActivityLog.objects.filter(model_name="Session").count(), 0)

    def test_create_log_handles_non_integer_pk_without_id_attribute(self):
        class _FakeStringPKModel:
            pk = "str-pk-42"

        create_log(self.user, "CREATE", _FakeStringPKModel())
        log = ActivityLog.objects.get(model_name="_FakeStringPKModel")
        self.assertIsNone(log.object_id)
        self.assertIn("(str-pk-42)", log.description)
