import json
from datetime import datetime, timedelta

from django.utils import timezone
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from django_countries import countries
from accounts.serializers.user import *
from accounts.permissions import HasModulePermission, PARENT_MODULE_MAP
from accounts.models import CustomUser, ModulePermission, Department, StaffProfile, JobDetail, StaffDocument, \
    SalesPerson
from rest_framework.views import APIView
from activity_logs.base_view import BaseAPIView, BaseGenericAPIView
from rest_framework.response import Response
from rest_framework import status, status as drf_status
from rest_framework.permissions import AllowAny
from django.shortcuts import get_object_or_404
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
from django.db import transaction
from rest_framework import generics
from django.core.mail import send_mail
from django.core.paginator import EmptyPage, Paginator
import random
from django.conf import settings
from django.db.models import Count, Q, Value
from django.db.models.functions import Concat
from hr_section.models import Enquiry
from hr_section.serializers import EnquirySerializer
from internship.models import Student
from internship.serializers.student import StudentProfileSerializer
from project_management.models import TaskAssign
from attendance.models import DailyAttendance
from attendance.serializers import DailyAttendanceSerializer, DailyAttendanceSessionDetailSerializer
from django.utils.dateparse import parse_date
from datetime import datetime,date

from project_management.models import ProjectManagement, Task
from project_management.serializers import ProjectManagerSerializer, AssignedTaskListSerializer
from finance.services.admin_finance_dashboard import build_admin_finance_dashboard
from payroll.models import PayrollPeriod

class DepartmentView(BaseAPIView):
    permission_classes = [IsAuthenticated]
    

    def get(self, request):
        """List all departments"""
        departments = Department.objects.all().order_by('-id')
        serializer = DepartmentSerializer(departments, many=True)
        return Response(
            {"status": "1", "message": "success", "data": serializer.data},
            status=status.HTTP_200_OK
        )

    def post(self, request):
        """Create a new department"""
        serializer = DepartmentSerializer(data=request.data)
        if serializer.is_valid():
            serializer.save()
            return Response(
                {"status": "1", "message": "Department created successfully", "data": serializer.data},
                status=status.HTTP_201_CREATED
            )
        return Response(
            {"status": "0", "message": "Validation error", "errors": serializer.errors},
            status=status.HTTP_400_BAD_REQUEST
        )

    def patch(self, request, department_id=None):
        """Partially update an existing department"""
        department = get_object_or_404(Department, id=department_id)
        serializer = DepartmentSerializer(department, data=request.data, partial=True)
        if serializer.is_valid():
            serializer.save()
            return Response(
                {"status": "1", "message": "Department updated successfully", "data": serializer.data},
                status=status.HTTP_200_OK
            )
        return Response(
            {"status": "0", "message": "Validation error", "errors": serializer.errors},
            status=status.HTTP_400_BAD_REQUEST
        )

    def delete(self, request, department_id=None):
        """Delete a department"""
        department = get_object_or_404(Department, id=department_id)
        department.delete()
        return Response(
            {"status": "1", "message": "Department deleted successfully"},
            status=status.HTTP_204_NO_CONTENT
        )


class ProfileAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user
        serializer = ProfileSerializer(user)
        return Response({"status": "1", "message": "success", "data": [serializer.data]})


class AssignPermissionView(APIView):
    permission_classes = [IsAuthenticated]  # Only admin can assign

    def post(self, request):
        serializer = AssignPermissionSerializer(data=request.data)
        if serializer.is_valid():
            serializer.save()
            return Response({"message": "Permissions assigned successfully."})
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


from django.db import transaction, IntegrityError
import traceback


def _parse_date(date_str):
    return timezone.make_aware(datetime.strptime(date_str, "%Y-%m-%d"))


def _apply_date_filters(queryset, query_params, field_name='date_joined', param_prefix=''):
    """Filter a queryset's date/datetime field by exact date, start_date, and/or end_date (YYYY-MM-DD)."""
    exact_date = query_params.get(f'{param_prefix}date')
    start_date = query_params.get(f'{param_prefix}start_date')
    end_date = query_params.get(f'{param_prefix}end_date')

    try:
        if exact_date:
            day_start = _parse_date(exact_date)
            queryset = queryset.filter(**{
                f"{field_name}__gte": day_start,
                f"{field_name}__lt": day_start + timedelta(days=1),
            })
        if start_date:
            queryset = queryset.filter(**{
                f"{field_name}__gte": _parse_date(start_date),
            })
        if end_date:
            queryset = queryset.filter(**{
                f"{field_name}__lt": _parse_date(end_date) + timedelta(days=1),
            })
    except ValueError:
        return None, Response(
            {'error': 'Invalid date format. Use YYYY-MM-DD.'},
            status=drf_status.HTTP_400_BAD_REQUEST,
        )

    return queryset, None


class CreateStaffWithPermissionsView(BaseAPIView):
    permission_classes = [IsAuthenticated]
    # 
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        """Create a new staff with user, profile, job, documents, and permissions"""

        # --- 1. Validate user serializer first ---
        user_serializer = CreateUserWithPermissionsSerializer(data=request.data)
        if not user_serializer.is_valid():
            return Response(user_serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        # --- 2. Pre-validate employee_id ---
        employee_id = request.data.get("employee_id")
        if employee_id and JobDetail.objects.filter(employee_id=employee_id).exists():
            return Response(
                {"status": "0", "message": f"Employee ID '{employee_id}' already exists. Please use a unique ID."},
                status=status.HTTP_400_BAD_REQUEST
            )

        # --- 3. Pre-validate department ---
        department_id = request.data.get("department")
        department = None
        if department_id:
            try:
                department = Department.objects.get(id=department_id)
            except Department.DoesNotExist:
                return Response(
                    {"status": "0", "message": "Invalid department ID. Please select a valid department."},
                    status=status.HTTP_400_BAD_REQUEST
                )

        # --- 4. Create objects inside a transaction ---
        try:
            with transaction.atomic():
                # Create user
                user = user_serializer.save()

                # Create staff profile
                staff_profile = StaffProfile.objects.create(
                    user=user,
                    phone_number=request.data.get("phone_number"),
                    qualification=request.data.get("qualification"),
                    staff_email=request.data.get("staff_email"),
                    profile_image=request.FILES.get("profile_image"),
                    date_of_birth=request.data.get("date_of_birth"),
                    address=request.data.get("address")
                )

                job_detail = None

                if employee_id:
                    job_detail = JobDetail.objects.create(
                        staff=staff_profile,
                        employee_id=employee_id,
                        department=department,
                        job_type=request.data.get("job_type"),
                        signature_image=request.FILES.get("signature_image"),
                        role=request.data.get("role"),
                        salary=request.data.get("salary"),
                        start_date=request.data.get("start_date"),
                        status=request.data.get("status", "active"),
                    )

                    # =========================
                    # ADDITIONAL EARNINGS
                    # =========================

                    earnings_data = request.data.get("earnings")

                    if earnings_data:
                        try:
                            earnings_data = json.loads(earnings_data)
                        except (json.JSONDecodeError, TypeError):
                            raise ValueError("Invalid earnings JSON format.")

                        if not isinstance(earnings_data, list):
                            raise ValueError("Earnings must be a list.")

                        for earning in earnings_data:

                            earning_type = earning.get("earning_type")
                            amount = earning.get("amount")

                            if not earning_type or amount is None:
                                raise ValueError(
                                    "Each earning must contain earning_type and amount."
                                )

                            StaffEarning.objects.create(
                                job_detail=job_detail,
                                earning_type=earning_type,
                                amount=amount,
                            )

                    # =========================
                    # ADDITIONAL DEDUCTIONS
                    # =========================

                    deductions_data = request.data.get("deductions")

                    if deductions_data:
                        try:
                            deductions_data = json.loads(deductions_data)
                        except (json.JSONDecodeError, TypeError):
                            raise ValueError("Invalid deductions JSON format.")

                        if not isinstance(deductions_data, list):
                            raise ValueError("Deductions must be a list.")

                        for deduction in deductions_data:

                            deduction_type = deduction.get("deduction_type")
                            amount = deduction.get("amount")

                            if not deduction_type or amount is None:
                                raise ValueError(
                                    "Each deduction must contain deduction_type and amount."
                                )

                            StaffDeduction.objects.create(
                                job_detail=job_detail,
                                deduction_type=deduction_type,
                                amount=amount,
                            )

                # Handle multiple documents
                i = 0
                while True:
                    doc_type = request.data.get(f"documents[{i}][doc_type]")
                    file = request.FILES.get(f"documents[{i}][file]")
                    if not (doc_type or file):
                        break
                    if file:
                        StaffDocument.objects.create(
                            staff=staff_profile,
                            doc_type=doc_type or "Other",
                            file=file
                        )
                    i += 1

        except IntegrityError as ie:
            # Handle database-level unique constraints safely
            return Response(
                {"status": "0", "message": f"Database error: {str(ie)}"},
                status=status.HTTP_400_BAD_REQUEST
            )

        except Exception as e:
            # Log full traceback for debugging
            traceback.print_exc()
            return Response(
                {"status": "0", "message": "Unexpected error occurred while creating staff."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

        # --- 5. Success response ---
        return Response(
            {
                "status": "1",
                "message": "Staff created successfully with all details.",
                "user_id": user.id,
                "email": user.email
            },
            status=status.HTTP_201_CREATED
        )

    def get(self, request, staff_id=None):
        department = request.query_params.get('department')
        status_filter = request.query_params.get('status')
        search = request.query_params.get('search')  # name/email/employee_id
        job_types = request.query_params.getlist('job_type')
        job_types = [
            value.strip().lower()
            for item in job_types
            for value in item.split(',')
            if value.strip()
        ]
        period_id = request.query_params.get('period_id')

        # ===========================
        #  SINGLE STAFF
        # ===========================
        if staff_id:
            try:
                staff_user = CustomUser.objects.select_related(
                    'staff_profile',
                    'staff_profile__job_detail',
                    'staff_profile__job_detail__department',
                    'staff_profile__salespersons',
                ).get(
                    id=staff_id,
                    is_staff=True,
                )
                serializer = StaffUserSerializer(staff_user)
                return Response({"status": "1", "message": "success", "data": serializer.data})
            except CustomUser.DoesNotExist:
                return Response({"status": "0", "message": "Staff user not found"},
                                status=status.HTTP_404_NOT_FOUND)

        # ===========================
        #  STAFF LIST + FILTERS
        # ===========================
        staff_users = CustomUser.objects.filter(
            is_staff=True,
        ).select_related(
            'staff_profile',
            'staff_profile__job_detail',
            'staff_profile__job_detail__department',
            'staff_profile__salespersons',
        ).prefetch_related(
            'module_permissions'
        ).annotate(
            full_name=Concat(
                'first_name',
                Value(' '),
                'last_name',
            )
        ).order_by('-id')
        if period_id:
            staff_users = staff_users.exclude(
                staff_profile__payrolls__period_id=period_id
            )
            try:
                payroll_period = PayrollPeriod.objects.only('month').get(id=period_id)
                period_year, period_month = map(int, payroll_period.month.split('-'))
                payroll_month_start = date(period_year, period_month, 1)
                # A staff member created during the payroll month becomes
                # eligible from the following month's payroll.
                staff_users = staff_users.filter(
                    Q(staff_profile__created_at__isnull=True)
                    | Q(staff_profile__created_at__lt=payroll_month_start)
                )
            except (PayrollPeriod.DoesNotExist, ValueError, TypeError):
                return Response(
                    {'status': '0', 'message': 'Invalid payroll period.'},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            
        # Filter: department
        if department:
            staff_users = staff_users.filter(
                staff_profile__job_detail__department__id=department
            )

        # Filter: status
        if status_filter:
            staff_users = staff_users.filter(
                staff_profile__job_detail__status=status_filter
            )

        # Filter: name/email/employee_id
        if search:
            search = " ".join(search.split())
            staff_users = staff_users.filter(
                Q(first_name__icontains=search) |
                Q(last_name__icontains=search) |
                Q(full_name__icontains=search) |
                Q(email__icontains=search) |
                Q(staff_profile__job_detail__employee_id__icontains=search)
            )

        # Filter: job_type
        if job_types:
            staff_users = staff_users.filter(
                staff_profile__job_detail__job_type__in=job_types
            )

        staff_users, error_response = _apply_date_filters(
            staff_users,
            request.query_params,
            field_name='staff_profile__job_detail__start_date',
        )
        if error_response is not None:
            return error_response

        # Filter by the StaffProfile record creation date. This is separate
        # from start_date/end_date, which remain the employee joining-date filter.
        staff_users, error_response = _apply_date_filters(
            staff_users,
            request.query_params,
            field_name='staff_profile__created_at',
            param_prefix='created_',
        )
        if error_response is not None:
            return error_response

        serializer = StaffUserSerializer(staff_users, many=True)

        return Response({"status": "1", "message": "success", "data": serializer.data})

    def delete(self, request, staff_id=None):
        if not staff_id:
            return Response({"status": "0", "message": "Staff ID is required for deletion."},
                            status=status.HTTP_400_BAD_REQUEST)

        try:
            staff_user = CustomUser.objects.get(id=staff_id, is_staff=True)
            staff_user.delete()
            return Response({"status": "1", "message": "Staff user deleted successfully."},
                            status=status.HTTP_204_NO_CONTENT)
        except CustomUser.DoesNotExist:
            return Response({"status": "0", "message": "Staff user not found."}, status=status.HTTP_200_OK)


#  update
class UpdateStaffUserView(BaseGenericAPIView, generics.UpdateAPIView):
    permission_classes = [IsAuthenticated]
    # 
    queryset = CustomUser.objects.filter(is_staff=True)
    serializer_class = StaffUserUpdateSerializer
    lookup_field = "id"
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def post(self, request, *args, **kwargs):
        """Support frontend edit forms that submit updates with POST."""
        return self.partial_update(request, *args, **kwargs)


class UpdateJobDetailView(BaseGenericAPIView, generics.UpdateAPIView):
    permission_classes = [IsAuthenticated]
    
    queryset = JobDetail.objects.all()
    serializer_class = JobDetailUpdateSerializer
    lookup_field = "id"


class StaffSalaryHistoryListView(BaseGenericAPIView, generics.ListAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = StaffSalaryHistorySerializer

    def get_queryset(self):
        staff_id = self.kwargs.get("staff_id")
        return StaffSalaryHistory.objects.filter(staff_id=staff_id).order_by("-effective_date", "-created_at")

# Add a new document


class StaffDocumentCreateView(BaseGenericAPIView, generics.CreateAPIView):
    permission_classes = [IsAuthenticated]
    
    serializer_class = StaffDocumentSerializer
    # permission_classes = [permissions.IsAuthenticated]


class StaffDocumentUpdateView(BaseGenericAPIView, generics.UpdateAPIView):
    permission_classes = [IsAuthenticated]
    
    queryset = StaffDocument.objects.all()
    serializer_class = StaffDocumentSerializer
    lookup_field = "id"


class StaffDocumentDeleteView(BaseGenericAPIView, generics.DestroyAPIView):
    permission_classes = [IsAuthenticated]
    
    serializer_class = StaffDocumentSerializer
    queryset = StaffDocument.objects.all()
    lookup_field = "id"


class UserModulePermissionUpdateView(BaseGenericAPIView, generics.GenericAPIView):
    serializer_class = ModulePermissionSerializer

    def patch(self, request, user_id):
        user = get_object_or_404(CustomUser, id=user_id)
        modules = request.data.get("modules", [])
        # Ensure modules is a list
        if not isinstance(modules, list):
            return Response(
                {"detail": "Modules must be a list."},
                status=status.HTTP_400_BAD_REQUEST
            )
        # Collect all valid submodules from MODULE_STRUCTURE
        valid_modules = set()
        for module in PARENT_MODULE_MAP:
            if "submodules" in module:
                valid_modules.update(module["submodules"])
        # Check invalid modules
        invalid_modules = [m for m in modules if m not in valid_modules]
        if invalid_modules:
            return Response(
                {
                    "detail": "Invalid modules provided.",
                    "invalid_modules": invalid_modules
                },
                status=status.HTTP_400_BAD_REQUEST
            )
        # Remove duplicates
        modules = list(set(modules))
        # Delete existing permissions
        ModulePermission.objects.filter(user=user).delete()
        # Create new permissions
        new_permissions = [
            ModulePermission(user=user, module_name=mod)
            for mod in modules
        ]
        ModulePermission.objects.bulk_create(new_permissions)
        return Response({"detail": "Permissions updated successfully."}, status=status.HTTP_200_OK)


class ChangePasswordView(BaseAPIView):
    # permission_classes = [IsAuthenticated]

    def patch(self, request):
        serializer = ChangePasswordSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)

        # Use the target_user set in the serializer
        user = serializer.context['target_user']
        user.set_password(serializer.validated_data['new_password'])
        user.save()

        return Response({"detail": f"Password updated successfully for {user.email}."}, status=200)


class AdminForgotPasswordRequestView(APIView):
    """Generate OTP and send to admin user's email"""

    def post(self, request):
        from accounts.serializers.user import AdminForgotPasswordRequestSerializer

        serializer = AdminForgotPasswordRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user = serializer.context['target_user']

        # generate otp
        otp = str(random.randint(10000, 99999))

        print(otp)

        user.otp = otp
        user.is_otp_verified = False
        user.save(update_fields=['otp', 'is_otp_verified'])

        # send email
        subject = "Password Reset OTP"
        message = f"Your OTP for admin password reset is {otp}."
        from_email = getattr(settings, 'DEFAULT_FROM_EMAIL', None)
        try:
            send_mail(subject, message, from_email, [user.email], fail_silently=False)
        except Exception:
            # If email sending fails, still return success with a message advising to check email backend
            return Response({"detail": "OTP generated and stored. Failed to send email; check email backend."},
                            status=status.HTTP_200_OK)

        return Response({"detail": "OTP sent to admin email."}, status=status.HTTP_200_OK)


class AdminForgotPasswordVerifyView(APIView):
    """Verify OTP for admin user"""

    def post(self, request):
        from accounts.serializers.user import AdminForgotPasswordVerifySerializer

        serializer = AdminForgotPasswordVerifySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user = serializer.context['target_user']
        # Mark as verified
        user.is_otp_verified = True
        user.save(update_fields=['is_otp_verified'])

        return Response({"detail": "OTP verified. You can now reset the password."}, status=status.HTTP_200_OK)


class AdminForgotPasswordResetView(APIView):
    """Reset password for admin after OTP verification"""

    def post(self, request):
        from accounts.serializers.user import AdminForgotPasswordResetSerializer

        serializer = AdminForgotPasswordResetSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user = serializer.context['target_user']

        new_password = serializer.validated_data['new_password']
        user.set_password(new_password)
        # clear otp flags
        user.otp = None
        user.is_otp_verified = False
        user.save(update_fields=['password', 'otp', 'is_otp_verified'])

        return Response({"detail": "Password reset successful."}, status=status.HTTP_200_OK)


class StaffModulesView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):

        # Admin gets everything
        if request.user.is_superuser:
            return Response({"modules": PARENT_MODULE_MAP})

        # Get user's allowed submodules
        user_permissions = set(
            ModulePermission.objects.filter(user=request.user)
            .values_list("module_name", flat=True)
        )
        response_modules = []
        for module in PARENT_MODULE_MAP:
            if "submodules" not in module:
                response_modules.append(module)
                continue
            allowed_submodules = [
                sub for sub in module["submodules"]
                if sub in user_permissions
            ]
            # Hide parent if no submodules allowed
            if allowed_submodules:
                response_modules.append({
                    "name": module["name"],
                    "submodules": allowed_submodules
                })
        return Response({"modules": response_modules})


class StaffModulesListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        # all_modules = [choice[0] for choice in ModulePermission.MODULE_CHOICES]
        # all_modules.append("users")
        return Response({"modules": PARENT_MODULE_MAP})


class ListStaffView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, staff_id=None):
        if staff_id:
            # If staff_id is provided, return details of that specific staff member
            try:
                staff_user = CustomUser.objects.get(id=staff_id, is_staff=True)
                data = {
                    "id": staff_user.id,
                    "email": staff_user.email,
                    "first_name": staff_user.first_name,
                    "last_name": staff_user.last_name,
                    "modules": [mp.module_name for mp in ModulePermission.objects.filter(user=staff_user)]
                }
                return Response({"status": "1", "message": "success", "data": data})
            except CustomUser.DoesNotExist:
                return Response({"status": "0", "message": "Staff user not found"}, status=status.HTTP_404_NOT_FOUND)
        staff_users = CustomUser.objects.filter(is_staff=True).values('id', 'email', 'first_name',
                                                                                          'last_name')
        return Response({"status": "1", "message": "success", "data": list(staff_users)})


class StaffCountView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        staff = StaffProfile.objects.filter(job_detail__isnull=False)
        employees = staff.exclude(job_detail__job_type="internship")
        interns = staff.filter(job_detail__job_type="internship")

        return Response({
            "status": "1",
            "message": "Staff counts fetched successfully",
            "data": {
                "total_staff": employees.count(),
                "active_staff": employees.filter(job_detail__status="active").count(),
                "total_interns": interns.count(),
                "active_interns": interns.filter(job_detail__status="active").count(),
            }
        }, status=status.HTTP_200_OK)


class StaffPersonalInfoView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user

        # Staff user
        if user.is_staff:
            serializer = StaffPersonalInfoSerializer(user)
            return Response({
                "status": "1",
                "message": "success",
                "data": serializer.data
            })

        # Student user
        try:
            student = user.staff_profile.student_profile
            serializer = StudentProfileSerializer(student)

            return Response({
                "status": "1",
                "message": "success",
                "data": serializer.data
            })

        except (StaffProfile.DoesNotExist, Student.DoesNotExist):
            return Response({
                "status": "0",
                "message": "Profile not found"
            }, status=status.HTTP_404_NOT_FOUND)

# staff n person infromations mathram edit cheyyaan
class StaffProfileUpdateAPIView(APIView):
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]

    def get(self, request):
        profile = get_object_or_404(StaffProfile, user=request.user)

        serializer = StaffProfileSerializer(profile)

        return Response({
            "status": "1",
            "message": "success",
            "data": serializer.data
        })

    def patch(self, request):
        profile = get_object_or_404(StaffProfile, user=request.user)

        serializer = StaffProfileSerializer(
            profile,
            data=request.data,
            partial=True
        )

        if serializer.is_valid():
            serializer.save()

            return Response({
                "status": "1",
                "message": "Profile updated successfully",
                "data": serializer.data
            })

        return Response({
            "status": "0",
            "message": "Validation error",
            "errors": serializer.errors
        }, status=status.HTTP_400_BAD_REQUEST)
    
class StaffPersonalAttendanceView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        start_date = request.query_params.get('start_date')
        end_date = request.query_params.get('end_date')

        user = request.user
        if user.is_staff:
            # validation check start_date <= end_date
            start = parse_date(start_date) if start_date else None
            end = parse_date(end_date) if end_date else None

            if start and end and start > end:
                return Response(
                    {"status": "0", "message": "Start date cannot be after end date."},
                    status=status.HTTP_400_BAD_REQUEST
                )

            queryset = DailyAttendance.objects.filter(staff__id=user.staff_profile.id).order_by('-date')

            if start:
                queryset = queryset.filter(date__gte=start)
            if end:
                queryset = queryset.filter(date__lte=end)
            # Get staff start date from JobDetail
            start_date_str = StaffPersonalInfoSerializer(user).data.get('profile', {}).get('job_detail', {}).get(
                'start_date')

            # Convert string to datetime object
            start_date = datetime.strptime(start_date_str, "%Y-%m-%d").date()
            today = datetime.today().date()

            # Calculate difference in days
            total_days = (today - start_date).days

            # 👇 status field in model is `leave`, `half_day`, `full_day`
            present_days = queryset.filter(status='full_day').count()
            absent_days = queryset.filter(status='leave').count()
            half_days = queryset.filter(status='half_day').count()

            days_count = {
                "total_days": total_days,
                "present_days": present_days,
                "half_days": half_days,
                "absent_days": absent_days,
            }

            serializer = DailyAttendanceSessionDetailSerializer(queryset, many=True)
            return Response({"days_count": days_count, "session_data": serializer.data}, status=200)
        return Response({"status": "0", "message": "Unauthorized"}, status=status.HTTP_403_FORBIDDEN)


# list all staff users that not assigned to salesperson
class UnassignedStaffListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        # 1️⃣ Get all staff IDs already assigned to a SalesPerson
        assigned_staff_ids = SalesPerson.objects.filter(
            assigned_staff__isnull=False
        ).values_list('assigned_staff_id', flat=True)

        # 2️⃣ Get all staff that are NOT assigned
        unassigned_staff = StaffProfile.objects.exclude(
            id__in=assigned_staff_ids
        )

        # 3️⃣ Convert staff → CustomUser for serializer (your serializer expects user)
        users = CustomUser.objects.filter(
            staff_profile__in=unassigned_staff
        ).select_related(
            'staff_profile',
            'staff_profile__job_detail',
            'staff_profile__job_detail__department',
            'staff_profile__salespersons',
        ).prefetch_related('module_permissions')

        serializer = StaffUserSerializer(users, many=True)
        return Response({
            "status": "1",
            "message": "success",
            "data": serializer.data
        })


## DASHBOARD ---------##

class DeveloperDashboardView(APIView):
    permission_classes = [IsAuthenticated]


    def get(self, request):
        user = request.user
        staff_profile = getattr(user, 'staff_profile', None)

        if not staff_profile:
            return Response(
                {"status": "0", "message": "No staff profile found"},
                status=status.HTTP_403_FORBIDDEN
            )

        job_detail = getattr(staff_profile, 'job_detail', None)
        if not job_detail:
            return Response(
                {"status": "0", "message": "No job detail found"},
                status=status.HTTP_403_FORBIDDEN
            )

        department = job_detail.department
        # if not department or department.name != "Development":
        #     return Response(
        #         {
        #             "status": "0",
        #             "message": "Access restricted to Development department only"
        #         },
        #         status=status.HTTP_403_FORBIDDEN
        #     )

        ## Projects Detail
        projects = ProjectManagement.objects.filter(
            projectmember__member__user=user
        ).distinct()[:2]

        # Task Summary
        tasks = Task.objects.filter(
            assignments__assigned_to__member__user=user
        )

        total_tasks = tasks.count()
        not_started = tasks.filter(status='not_started').count()
        in_progress = tasks.filter(status='in_progress').count()
        completed = tasks.filter(status='completed').count()
        on_hold = tasks.filter(status='on_hold').count()
        cancelled = tasks.filter(status='cancelled').count()
        task_summary = {
            "total_tasks": total_tasks,
            "not_started": not_started,
            "in_progress": in_progress,
            "completed": completed,
            "on_hold": on_hold,
            "cancelled": cancelled,
        }

        ## task list by status

        not_started_tasks = tasks.filter(status='not_started')[:3]
        in_progress_tasks = tasks.filter(status='in_progress')[:3]
        completed_tasks = tasks.filter(status='completed')[:3]
        on_hold_tasks = tasks.filter(status='on_hold')[:3]
        cancelled_tasks = tasks.filter(status='cancelled')[:3]
        not_started_tasks_data = TaskListSerializer(not_started_tasks, many=True).data
        in_progress_tasks_data = TaskListSerializer(in_progress_tasks, many=True).data
        completed_tasks_data = TaskListSerializer(completed_tasks, many=True).data
        on_hold_tasks_data = TaskListSerializer(on_hold_tasks, many=True).data
        cancelled_tasks_data = TaskListSerializer(cancelled_tasks, many=True).data

        serializers_projects = ProjectsDetailSerializer(projects, many=True)

        today = timezone.localdate()
        today_attendance = DailyAttendance.objects.filter(
            staff=staff_profile,
            date=today
        ).first()
        if today_attendance:
            attendance = DailyAttendanceSessionDetailSerializer(today_attendance).data
        else:
            attendance = None

        return Response({
            "status": "1",
            "message": "success",
            "data": {
                "user": {
                    "employee_id": job_detail.employee_id,
                    "job_type": job_detail.job_type,
                    "role": job_detail.role,
                    "email": user.email,
                    "name": f"{user.first_name} {user.last_name}",
                    "department": {
                        "id": department.id,
                        "name": department.name,
                    }
                },
                "projects": serializers_projects.data,
                "task_summary": task_summary,
                "not_started_tasks": not_started_tasks_data,
                "in_progress_tasks": in_progress_tasks_data,
                "completed_tasks": completed_tasks_data,
                "on_hold_tasks": on_hold_tasks_data,
                "cancelled_tasks": cancelled_tasks_data,
                "attendance": attendance,
            }
        })


class GraphicDesignerDashboardView(APIView):
    permission_classes = [IsAuthenticated]



    def get(self, request):
        user = request.user
        staff_profile = getattr(user, 'staff_profile', None)

        if not staff_profile:
            return Response(
                {"status": "0", "message": "No staff profile found"},
                status=status.HTTP_403_FORBIDDEN
            )

        job_detail = getattr(staff_profile, 'job_detail', None)
        if not job_detail:
            return Response(
                {"status": "0", "message": "No job detail found"},
                status=status.HTTP_403_FORBIDDEN
            )

        department = job_detail.department
        # if not department or department.name != "Design":
        #     return Response(
        #         {
        #             "status": "0",
        #             "message": "Access restricted to Design department only"
        #         },
        #         status=status.HTTP_403_FORBIDDEN
        #     )

        return Response({
            "status": "1",
            "message": "success",
            "data": {
                "user": {
                    "employee_id": job_detail.employee_id,
                    "job_type": job_detail.job_type,
                    "role": job_detail.role,
                    "email": user.email,
                    "name": f"{user.first_name} {user.last_name}",
                    "department": {
                        "id": department.id,
                        "name": department.name,
                    }
                },
            }
        })

class AdminDashboardView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user

        from_date_str = request.query_params.get("from_date")
        to_date_str = request.query_params.get("to_date")
        from_date = None
        to_date = None
        if from_date_str:
            from_date = parse_date(from_date_str)
            if not from_date:
                return Response(
                    {"status": "0", "message": "Invalid from_date format. Use YYYY-MM-DD."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        if to_date_str:
            to_date = parse_date(to_date_str)
            if not to_date:
                return Response(
                    {"status": "0", "message": "Invalid to_date format. Use YYYY-MM-DD."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        if from_date and to_date and from_date > to_date:
            return Response(
                {"status": "0", "message": "from_date cannot be after to_date."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        response_data = {
            "user": {
                "id": user.id,
                "name": user.get_full_name(),
                "email": user.email,
                "is_staff": user.is_staff,
            }
        }

        # hr dashboard datas
        enquiries = Enquiry.objects.all()
        staff = StaffProfile.objects.filter(job_detail__isnull=False)

        staff_on_leave = StaffProfile.objects.filter(
            daily_attendance__status="leave",
            daily_attendance__date=timezone.localdate()
        ).distinct()

        hr_data = {
            "enquiries": {
                "total_enquiries": enquiries.count(),
                "total_new_enquiries": enquiries.filter(status='new').count(),
                "total_reviewed_enquiries": enquiries.filter(status='reviewed').count(),
                "total_responded_enquiries": enquiries.filter(status='responded').count(),
                "recent_enquiries": EnquirySerializer(enquiries[:3], many=True).data,
            },
            "staff": {
                "total_staff": staff.count(),
                "active_staff": staff.filter(job_detail__status='active').count(),
                "on_leave": staff_on_leave.count(),
                "staff_on_leave_list": StaffProfileSerializer(staff_on_leave[:3], many=True).data,
            },
            "attendance": {
                "present_staff": staff.count() - staff_on_leave.count(),
                "absent_staff": staff_on_leave.count(),
                "late_staff": DailyAttendance.objects.filter(
                    sessions__status='late',
                    date=timezone.localdate()
                ).distinct().count(),
            }
        }

        # project manager dashborad datas
        total_projects = ProjectManagement.objects.all().order_by("-created_at")

        assigned_tasks = TaskAssign.objects.select_related(
            "task", "assigned_to__member", "assigned_to__project"
        ).all().order_by("-assigned_at")

        pm_data = {
            "stats": {
                "total_projects": total_projects.filter(
                    status__in=["not_started", "in_progress", "on_hold"]
                ).count(),
                "completed_tasks": assigned_tasks.filter(task__status="completed").count(),
                "pending_tasks": assigned_tasks.filter(
                    task__status__in=["not_started", "in_progress", "on_hold"]
                ).count(),
                "overdue_tasks": assigned_tasks.filter(
                    task__end_date__lt=date.today(),
                    task__status__in=["not_started", "in_progress", "on_hold"]
                ).count(),
            },
            "projects": ProjectManagerSerializer(total_projects[:3], many=True).data,
            "assigned_tasks": AssignedTaskListSerializer(assigned_tasks[:3], many=True).data,
            "submitted_tasks": AssignedTaskListSerializer(
                assigned_tasks.filter(task__status="completed")[:3], many=True
            ).data,
        }

        finance_data = build_admin_finance_dashboard(from_date=from_date, to_date=to_date)

        return Response({
            "status": "1",
            "message": "Admin dashboard fetched successfully",
            "data": {
                "user": {
                    "id": user.id,
                    "name": user.get_full_name(),
                    "email": user.email,
                },
                "hr_dashboard": hr_data,
                "project_dashboard": pm_data,
                "finance_dashboard": finance_data,
            }
        }, status=status.HTTP_200_OK)


class AdminProfileAPIView(APIView):
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]

    def get(self, request):

        if not request.user.is_superuser:
            return Response(
                {
                    "status": "0",
                    "message": "Permission denied."
                },
                status=status.HTTP_403_FORBIDDEN
            )

        profile, created = StaffProfile.objects.get_or_create(
            user=request.user,
            defaults={
                "staff_email": request.user.email
            }
        )

        serializer = AdminStaffProfileSerializer(profile)

        return Response({
            "status": "1",
            "message": "success",
            "data": serializer.data
        })

    def patch(self, request):

        if not request.user.is_superuser:
            return Response(
                {
                    "status": "0",
                    "message": "Permission denied."
                },
                status=status.HTTP_403_FORBIDDEN
            )

        profile, created = StaffProfile.objects.get_or_create(
            user=request.user,
            defaults={
                "staff_email": request.user.email
            }
        )

        serializer = AdminStaffProfileSerializer(
            profile,
            data=request.data,
            partial=True
        )

        if serializer.is_valid():
            serializer.save()

            return Response({
                "status": "1",
                "message": "Profile updated successfully.",
                "data": serializer.data
            })

        return Response(
            {
                "status": "0",
                "message": "Validation error.",
                "errors": serializer.errors
            },
            status=status.HTTP_400_BAD_REQUEST
        )
class EmployeeRegistrationCreateView(APIView):

    # permission_classes = [AllowAny]

    parser_classes = [MultiPartParser, FormParser]

    @transaction.atomic
    def post(self, request):

        data = request.data

        # Remove documents from serializer data.
        # Documents are handled separately because they contain files.
        documents = []

        index = 0

        while True:

            doc_type_key = f'documents[{index}][doc_type]'
            file_key = f'documents[{index}][file]'

            if doc_type_key not in request.data and file_key not in request.FILES:
                break

            doc_type = request.data.get(doc_type_key)
            document_file = request.FILES.get(file_key)

            if not doc_type:
                return Response(
                    {
                        "error": f"Document type is required for document {index + 1}."
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            if not document_file:
                return Response(
                    {
                        "error": f"Document file is required for document {index + 1}."
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            documents.append({
                'document_type': doc_type,
                'document_file': document_file
            })

            index += 1

        serializer = EmployeeRegistrationSerializer(data=data)

        if not serializer.is_valid():
            return Response(
                serializer.errors,
                status=status.HTTP_400_BAD_REQUEST
            )

        registration = serializer.save()

        # Save documents
        for document in documents:
            registration.documents.create(
                document_type=document['document_type'],
                document_file=document['document_file']
            )

        response_serializer = EmployeeRegistrationSerializer(
            registration,
            context={'request': request}
        )

        return Response(
            {
                "message": "Employee registration submitted successfully.",
                "data": response_serializer.data
            },
            status=status.HTTP_201_CREATED
        )

    def get(self, request):
        search = (request.query_params.get('search') or '').strip()
        gender = (request.query_params.get('gender') or '').strip()

        registrations_queryset = EmployeeRegistration.objects.annotate(
            full_name=Concat(
                'first_name',
                Value(' '),
                'last_name',
            )
        )

        # Summary counts for the Staff Registration page. These counts are
        # intentionally global so the cards show the overall registration
        # state, independent of the table's current filters.
        registration_counts = EmployeeRegistration.objects.aggregate(
            total_registrations=Count('id'),
            converted_registrations=Count('id', filter=Q(is_converted=True)),
            pending_registrations=Count('id', filter=Q(is_converted=False)),
        )

        if search:
            normalized_search = " ".join(search.split())
            # Support pasted full names and repeated spaces, e.g. 
            # "Salwin sibi K". Each term may match any searchable field.
            search_query = Q(full_name__icontains=normalized_search)
            term_query = Q()
            for term in normalized_search.split():
                term_query &= (
                    Q(first_name__icontains=term) |
                    Q(last_name__icontains=term) |
                    Q(email__icontains=term) |
                    Q(phone_number__icontains=term)
                )
            registrations_queryset = registrations_queryset.filter(search_query | term_query)

        if gender and gender.lower() not in {'all', 'all genders'}:
            registrations_queryset = registrations_queryset.filter(gender__iexact=gender)

        registrations, error_response = _apply_date_filters(
            registrations_queryset.order_by('-created_at'),
            request.query_params,
            field_name='created_at',
        )
        if error_response is not None:
            return error_response

        # Paginate only when the client requests it. Keep the existing
        # response shape so unpaginated consumers remain backwards compatible.
        pagination = None
        page_param = request.query_params.get('page')
        page_size_param = request.query_params.get('page_size')
        if page_param is not None or page_size_param is not None:
            try:
                page_size = int(page_size_param or 10)
                if page_size <= 0:
                    raise ValueError
                page_number = int(page_param or 1)
                if page_number <= 0:
                    raise ValueError
            except (TypeError, ValueError):
                return Response(
                    {'error': 'page and page_size must be positive integers.'},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            paginator = Paginator(registrations, page_size)
            try:
                registrations = paginator.page(page_number)
            except EmptyPage:
                registrations = []
            pagination = {
                'count': paginator.count,
                'page': page_number,
                'page_size': page_size,
                'total_pages': paginator.num_pages,
                'next': page_number + 1 if page_number < paginator.num_pages else None,
                'previous': page_number - 1 if page_number > 1 and paginator.num_pages else None,
            }

        serializer = EmployeeRegistrationSerializer(
            registrations,
            many=True,
            context={'request': request}
        )

        response_data = {
            "message": "Employee registrations fetched successfully.",
            "total_registrations": registration_counts["total_registrations"],
            "pending_registrations": registration_counts["pending_registrations"],
            "converted_registrations": registration_counts["converted_registrations"],
            "data": serializer.data,
        }
        if pagination is not None:
            response_data["pagination"] = pagination

        return Response(response_data, status=status.HTTP_200_OK)


class EmployeeRegistrationDetailView(APIView):

    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get(self, request, pk):
        try:
            registration = EmployeeRegistration.objects.get(pk=pk)
        except EmployeeRegistration.DoesNotExist:
            return Response(
                {"error": "Employee registration not found."},
                status=status.HTTP_404_NOT_FOUND
            )

        serializer = EmployeeRegistrationSerializer(
            registration,
            context={'request': request}
        )

        return Response(
            {
                "message": "Employee registration details fetched successfully.",
                "data": serializer.data
            },
            status=status.HTTP_200_OK
        )

    def patch(self, request, pk):
        registration = get_object_or_404(EmployeeRegistration, pk=pk)
        serializer = EmployeeRegistrationSerializer(
            registration,
            data=request.data,
            partial=True,
            context={'request': request},
        )
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        serializer.save()
        return Response(
            {
                "message": "Employee registration updated successfully.",
                "data": serializer.data,
            },
            status=status.HTTP_200_OK,
        )

    def put(self, request, pk):
        return self.patch(request, pk)

    def post(self, request, pk):
        """Support edit forms that submit multipart data with POST."""
        return self.patch(request, pk)


class ConvertEmployeeRegistrationToStaffAPIView(APIView):
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    @transaction.atomic
    def post(self, request, pk):
        registration = get_object_or_404(EmployeeRegistration, pk=pk)

        if registration.is_converted:
            return Response(
                {
                    "status": "0",
                    "message": "This employee registration has already been converted."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        serializer = ConvertEmployeeRegistrationToStaffSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        validated_data = serializer.validated_data
        
        # Determine login email (for CustomUser / auth) and staff_email (for StaffProfile)
        login_email = validated_data.get("email") or registration.email
        staff_contact_email = validated_data.get("staff_email") or registration.email

        if CustomUser.objects.filter(email=login_email).exists():
            return Response(
                {
                    "status": "0",
                    "message": f"A user with email '{login_email}' already exists."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        password = validated_data["password"]
        modules = validated_data["modules"]
        employee_id = validated_data["employee_id"]
        department = validated_data.get("department")
        job_type = validated_data.get("job_type")
        role = validated_data["role"]
        salary = validated_data["salary"]
        start_date = validated_data["start_date"]
        job_status = validated_data.get("status", "active")
        signature_image = request.FILES.get("signature_image")

        # 1. Create CustomUser
        country_code = registration.country
        if country_code:
            # CountryField expects 2-letter country code (e.g. 'IN')
            if len(country_code) != 2:
                matched_code = countries.by_name(country_code)
                country_code = matched_code if matched_code else ""

        user = CustomUser.objects.create_user(
            email=login_email,
            password=password,
            first_name=registration.first_name,
            last_name=registration.last_name,
            gender=registration.gender,
            emergency_contact=registration.emergency_contact,
            country=country_code,
        )
        user.is_staff = True
        user.save()

        # 2. Assign Module Permissions
        ModulePermission.objects.bulk_create([
            ModulePermission(user=user, module_name=module) for module in modules
        ])

        # 3. Create StaffProfile
        staff_profile = StaffProfile.objects.create(
            user=user,
            phone_number=registration.phone_number,
            qualification=registration.qualification,
            staff_email=staff_contact_email,
            profile_image=registration.profile_photo,
            date_of_birth=registration.date_of_birth,
            address=registration.address,
        )

        # 4. Create JobDetail
        job_detail = JobDetail.objects.create(
            staff=staff_profile,
            employee_id=employee_id,
            department=department,
            job_type=job_type,
            signature_image=signature_image,
            role=role,
            salary=salary,
            start_date=start_date,
            status=job_status,
        )

        # 5. Earnings
        earnings_data = validated_data.get("earnings")
        if earnings_data:
            if isinstance(earnings_data, str):
                try:
                    earnings_data = json.loads(earnings_data)
                except (json.JSONDecodeError, TypeError):
                    return Response(
                        {"status": "0", "message": "Invalid earnings JSON format."},
                        status=status.HTTP_400_BAD_REQUEST
                    )

            if isinstance(earnings_data, list):
                for earning in earnings_data:
                    earning_type = earning.get("earning_type")
                    amount = earning.get("amount")
                    if earning_type and amount is not None:
                        StaffEarning.objects.create(
                            job_detail=job_detail,
                            earning_type=earning_type,
                            amount=amount,
                        )

        # 6. Deductions
        deductions_data = validated_data.get("deductions")
        if deductions_data:
            if isinstance(deductions_data, str):
                try:
                    deductions_data = json.loads(deductions_data)
                except (json.JSONDecodeError, TypeError):
                    return Response(
                        {"status": "0", "message": "Invalid deductions JSON format."},
                        status=status.HTTP_400_BAD_REQUEST
                    )

            if isinstance(deductions_data, list):
                for deduction in deductions_data:
                    deduction_type = deduction.get("deduction_type")
                    amount = deduction.get("amount")
                    if deduction_type and amount is not None:
                        StaffDeduction.objects.create(
                            job_detail=job_detail,
                            deduction_type=deduction_type,
                            amount=amount,
                        )

        # 7. Copy Documents to StaffDocument
        for doc in registration.documents.all():
            if doc.document_file:
                StaffDocument.objects.create(
                    staff=staff_profile,
                    doc_type=doc.document_type or "Other",
                    file=doc.document_file
                )

        # 8. Update EmployeeRegistration
        registration.is_converted = True
        registration.converted_staff = staff_profile
        registration.status = "converted"
        registration.save(update_fields=["is_converted", "converted_staff", "status", "updated_at"])

        return Response(
            {
                "status": "1",
                "message": "Employee registration converted to staff successfully.",
                "user_id": user.id,
                "staff_profile_id": staff_profile.id,
                "employee_id": job_detail.employee_id,
            },
            status=status.HTTP_201_CREATED
        )
