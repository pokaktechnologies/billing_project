from rest_framework import serializers
from django.contrib.auth import authenticate
from ..models import *
from project_management.models import ProjectManagement, Task
from ..permissions import PARENT_MODULE_MAP


class DepartmentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Department
        fields = ['id', 'name']

class ProfileSerializer(serializers.ModelSerializer):
    is_admin = serializers.BooleanField(source="is_superuser", read_only=True)
    class Meta:
        model = CustomUser
        fields = ['id', 'first_name', 'last_name', 'email', 'is_admin']


class AssignPermissionSerializer(serializers.Serializer):
    user_id = serializers.IntegerField()
    modules = serializers.ListField(child=serializers.ChoiceField(choices=ModulePermission.MODULE_CHOICES))

    def validate_user_id(self, value):
        if not CustomUser.objects.filter(id=value).exists():
            raise serializers.ValidationError("Invalid user ID.")
        return value

    def create(self, validated_data):
        user = CustomUser.objects.get(id=validated_data['user_id'])
        modules = validated_data['modules']

        # Clear old permissions
        ModulePermission.objects.filter(user=user).delete()

        # Assign new permissions
        ModulePermission.objects.bulk_create([
            ModulePermission(user=user, module_name=module) for module in modules
        ])
        return validated_data
    


class CreateUserWithPermissionsSerializer(serializers.Serializer):
    email = serializers.EmailField()
    first_name = serializers.CharField()
    last_name = serializers.CharField()
    password = serializers.CharField(write_only=True)
    modules = serializers.ListField(
        child=serializers.ChoiceField(choices=ModulePermission.MODULE_CHOICES),
        allow_empty=False
    )
    gender = serializers.ChoiceField(choices=[('male', 'Male'), ('female', 'Female'), ('other', 'Other')])
    emergency_contact = serializers.CharField(max_length=15, required=False, allow_blank=True)
    country = serializers.CharField(max_length=100, required=False, allow_blank=True)

    def create(self, validated_data):
        email = validated_data["email"]
        first_name = validated_data.get("first_name")
        last_name = validated_data.get("last_name")
        gender = validated_data.get("gender")
        emergency_contact = validated_data.get("emergency_contact")
        country = validated_data.get("country")
        password = validated_data["password"]
        modules = validated_data["modules"]

        # Create user
        user = CustomUser.objects.create_user(
            email=email,
            password=password,
            first_name=first_name,
            last_name=last_name,
            gender=gender,
            emergency_contact=emergency_contact,
            country=country
        )
        user.is_staff = True  # Mark as staff if needed
        user.save()

        # Remove existing permissions
        ModulePermission.objects.filter(user=user).delete()

        # Assign new permissions
        ModulePermission.objects.bulk_create([
            ModulePermission(user=user, module_name=module) for module in modules
        ])

        return user

    def validate_email(self, value):
        if CustomUser.objects.filter(email=value).exists():
            raise serializers.ValidationError("A user with this email already exists.")
        return value
    


#  for get
from rest_framework import serializers

class StaffDocumentSerializer(serializers.ModelSerializer):
    class Meta:
        model = StaffDocument
        fields = ['id', 'doc_type', 'file']
class StaffEarningSerializer(serializers.ModelSerializer):
    class Meta:
        model = StaffEarning
        fields = [
            "id",
            "earning_type",
            "amount",
            "is_active",
        ]
        extra_kwargs = {
            "id": {"required": False}
        }


class StaffDeductionSerializer(serializers.ModelSerializer):
    class Meta:
        model = StaffDeduction
        fields = [
            "id",
            "deduction_type",
            "amount",
            "is_active",
        ]
        extra_kwargs = {
            "id": {"required": False}
        }
class JobDetailSerializer(serializers.ModelSerializer):
    department = serializers.CharField(source='department.name', default=None)
    earnings = StaffEarningSerializer(
        many=True,
        read_only=True
    )

    deductions = StaffDeductionSerializer(
        many=True,
        read_only=True
    )

    class Meta:
        model = JobDetail
        fields = ['id','employee_id', 'department', 'job_type','signature_image', 'role', 'salary', 'start_date', 'status', 'earnings',
            'deductions',]

class StaffProfileSerializer(serializers.ModelSerializer):
    job_detail = JobDetailSerializer(read_only=True)
    documents = StaffDocumentSerializer(many=True, read_only=True)
    assigned_assets = serializers.SerializerMethodField()
    # Backwards-compatible response alias for the existing frontend.
    qulification = serializers.CharField(source="qualification", read_only=True)

    class Meta:
        model = StaffProfile
        fields = ['id','phone_number', 'qualification', 'qulification', 'staff_email', 'profile_image', 'date_of_birth', 'address', 'job_detail', 'documents', 'assigned_assets']

    def get_assigned_assets(self, obj):
        from hr_section.serializers.asset_management import AssetAssignmentSerializer

        assignments = obj.asset_assignments.filter(
            status='assigned'
        ).select_related(
            'asset', 'staff__user', 'staff__job_detail', 'assigned_by'
        )
        return AssetAssignmentSerializer(assignments, many=True).data

class StaffUserSerializer(serializers.ModelSerializer):
    profile = StaffProfileSerializer(source='staff_profile', read_only=True)
    staff_profile_id = serializers.IntegerField(source='staff_profile.id', read_only=True)
    modules = serializers.SerializerMethodField()
    country = serializers.CharField(source='country.name', read_only=True)
    is_salesperson = serializers.SerializerMethodField()
    salesperson_id = serializers.SerializerMethodField()

    class Meta:
        model = CustomUser
        fields = [
            'id',
            'staff_profile_id',
            'email',
            'first_name',
            'last_name',
            'gender',
            'emergency_contact',
            'country',
            'state',
            'state_province',
            'is_salesperson',
            'salesperson_id',
            'modules',
            'profile',
        ]

    def get_salesperson_id(self, obj):
        staff_profile = getattr(obj, 'staff_profile', None)
        if not staff_profile:
            return None
        sp = getattr(staff_profile, 'salespersons', None)
        return sp.id if sp else None

    def get_is_salesperson(self, obj):
        return self.get_salesperson_id(obj) is not None

    def get_modules(self, obj):

        user_permissions = set(
            obj.module_permissions.values_list("module_name", flat=True)
        )

        response_modules = []

        for module in PARENT_MODULE_MAP:

            if "submodules" not in module:
                continue

            allowed_submodules = [
                sub for sub in module["submodules"]
                if sub in user_permissions
            ]

            if allowed_submodules:
                response_modules.append({
                    "name": module["name"],
                    "submodules": allowed_submodules
                })

        return response_modules



#  update  

class StaffProfileUpdateSerializer(serializers.ModelSerializer):
    profile_image = serializers.ImageField(required=False, allow_null=True)

    class Meta:
        model = StaffProfile
        fields = ["phone_number", "qualification", "staff_email", "profile_image", "date_of_birth", "address"]

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if instance.profile_image:
            request = self.context.get("request")
            data["profile_image"] = request.build_absolute_uri(instance.profile_image.url) if request else instance.profile_image.url
        return data



class StaffUserUpdateSerializer(serializers.ModelSerializer):
    staff_profile = StaffProfileUpdateSerializer()

    def to_internal_value(self, data):
        """Accept profile fields either nested or at the top level."""
        # Convert multipart QueryDict data to a normal dictionary before
        # constructing the nested staff_profile object. QueryDict assignment
        # can otherwise turn nested values into string/list values.
        data = {key: data.get(key) for key in data.keys()}
        profile_data = data.get("staff_profile")
        if not isinstance(profile_data, dict):
            profile_data = {}
        else:
            profile_data = profile_data.copy()

        # Multipart FormData commonly arrives as keys such as
        # ``staff_profile.email`` rather than a nested object.
        for key in list(data.keys()):
            if key.startswith("staff_profile."):
                profile_data[key.split(".", 1)[1]] = data.get(key)
                data.pop(key)

        # Some frontend forms submit account fields inside staff_profile.
        # Normalize them to the CustomUser payload expected by this serializer.
        for field in ("email", "gender"):
            if field in profile_data and field not in data:
                data[field] = profile_data.pop(field)

        # The staff form uses staff_profile.staff_email for the displayed
        # login email. Keep CustomUser.email and StaffProfile.staff_email in sync.
        if "staff_email" in profile_data and "email" not in data:
            data["email"] = profile_data["staff_email"]

        for field in ("phone_number", "qualification", "staff_email", "date_of_birth", "address"):
            if field in data:
                profile_data[field] = data.pop(field)
        if profile_data:
            data["staff_profile"] = profile_data
        return super().to_internal_value(data)

    class Meta:
        model = CustomUser
        fields = ["email", "first_name", "last_name", "gender", "staff_profile"]

    def update(self, instance, validated_data):
        # Update CustomUser fields
        instance.email = validated_data.get("email", instance.email)
        instance.first_name = validated_data.get("first_name", instance.first_name)
        instance.last_name = validated_data.get("last_name", instance.last_name)
        instance.gender = validated_data.get("gender", instance.gender)
        instance.save()

        # Update StaffProfile
        staff_profile_data = validated_data.pop("staff_profile", None)
        if staff_profile_data:
            staff_profile = instance.staff_profile
            for attr, value in staff_profile_data.items():
                setattr(staff_profile, attr, value)
            staff_profile.save()

        return instance

    def validate_email(self, value):
        user_id = self.instance.id if self.instance else None
        if CustomUser.objects.exclude(id=user_id).filter(email=value).exists():
            raise serializers.ValidationError("A user with this email already exists.")
        return value


class JobDetailUpdateSerializer(serializers.ModelSerializer):

    earnings = StaffEarningSerializer(
        many=True,
        required=False
    )

    deductions = StaffDeductionSerializer(
        many=True,
        required=False
    )

    effective_date = serializers.DateField(required=False, write_only=True)
    remarks = serializers.CharField(required=False, allow_blank=True, write_only=True)

    class Meta:
        model = JobDetail
        fields = [
            "employee_id",
            "department",
            "job_type",
            "signature_image",
            "role",
            "salary",
            "start_date",
            "status",
            "earnings",
            "deductions",
            "effective_date",
            "remarks",
        ]

    def update(self, instance, validated_data):
        from decimal import Decimal
        from django.utils import timezone

        effective_date = validated_data.pop("effective_date", timezone.now().date())
        remarks = validated_data.pop("remarks", None)

        earnings_data = validated_data.pop("earnings", None)
        deductions_data = validated_data.pop("deductions", None)

        # 1. Capture previous snapshot
        old_salary = instance.salary
        old_earnings_snapshot = [
            {"earning_type": e.earning_type, "amount": str(e.amount)}
            for e in instance.earnings.filter(is_active=True).order_by("id")
        ]
        old_deductions_snapshot = [
            {"deduction_type": d.deduction_type, "amount": str(d.amount)}
            for d in instance.deductions.filter(is_active=True).order_by("id")
        ]

        # --------------------------------
        # Update normal JobDetail fields
        # --------------------------------

        for attr, value in validated_data.items():
            setattr(instance, attr, value)

        instance.save()

        # --------------------------------
        # Update Earnings
        # --------------------------------

        if earnings_data is not None:

            existing_earning_ids = []

            for earning_data in earnings_data:

                earning_id = earning_data.pop("id", None)

                if earning_id:
                    earning = StaffEarning.objects.get(
                        id=earning_id,
                        job_detail=instance
                    )

                    for attr, value in earning_data.items():
                        setattr(earning, attr, value)

                    earning.save()

                    existing_earning_ids.append(earning.id)

                else:
                    earning = StaffEarning.objects.create(
                        job_detail=instance,
                        **earning_data
                    )

                    existing_earning_ids.append(earning.id)

            # Delete removed earnings
            StaffEarning.objects.filter(
                job_detail=instance
            ).exclude(
                id__in=existing_earning_ids
            ).delete()

        # --------------------------------
        # Update Deductions
        # --------------------------------

        if deductions_data is not None:

            existing_deduction_ids = []

            for deduction_data in deductions_data:

                deduction_id = deduction_data.pop("id", None)

                if deduction_id:
                    deduction = StaffDeduction.objects.get(
                        id=deduction_id,
                        job_detail=instance
                    )

                    for attr, value in deduction_data.items():
                        setattr(deduction, attr, value)

                    deduction.save()

                    existing_deduction_ids.append(deduction.id)

                else:
                    deduction = StaffDeduction.objects.create(
                        job_detail=instance,
                        **deduction_data
                    )

                    existing_deduction_ids.append(deduction.id)

            # Delete removed deductions
            StaffDeduction.objects.filter(
                job_detail=instance
            ).exclude(
                id__in=existing_deduction_ids
            ).delete()

        # 2. Capture new snapshot
        new_salary = instance.salary
        new_earnings_snapshot = [
            {"earning_type": e.earning_type, "amount": str(e.amount)}
            for e in instance.earnings.filter(is_active=True).order_by("id")
        ]
        new_deductions_snapshot = [
            {"deduction_type": d.deduction_type, "amount": str(d.amount)}
            for d in instance.deductions.filter(is_active=True).order_by("id")
        ]

        # 3. Detect if salary, earnings, or deductions changed
        salary_changed = (old_salary != new_salary)
        earnings_changed = (old_earnings_snapshot != new_earnings_snapshot)
        deductions_changed = (old_deductions_snapshot != new_deductions_snapshot)

        if salary_changed or earnings_changed or deductions_changed:
            request = self.context.get("request") if hasattr(self, "context") else None
            changed_by = request.user if request and request.user and request.user.is_authenticated else None
            increment_amount = (Decimal(str(new_salary)) - Decimal(str(old_salary)))

            StaffSalaryHistory.objects.create(
                staff=instance.staff,
                job_detail=instance,
                previous_salary=old_salary,
                new_salary=new_salary,
                increment_amount=increment_amount,
                previous_earnings=old_earnings_snapshot,
                new_earnings=new_earnings_snapshot,
                previous_deductions=old_deductions_snapshot,
                new_deductions=new_deductions_snapshot,
                effective_date=effective_date,
                remarks=remarks,
                changed_by=changed_by,
            )

        return instance


class StaffSalaryHistorySerializer(serializers.ModelSerializer):
    changed_by_email = serializers.SerializerMethodField()
    changed_by_name = serializers.SerializerMethodField()

    class Meta:
        model = StaffSalaryHistory
        fields = [
            "id",
            "staff",
            "job_detail",
            "previous_salary",
            "new_salary",
            "increment_amount",
            "previous_earnings",
            "new_earnings",
            "previous_deductions",
            "new_deductions",
            "effective_date",
            "remarks",
            "changed_by",
            "changed_by_email",
            "changed_by_name",
            "created_at",
        ]

    def get_changed_by_email(self, obj):
        return obj.changed_by.email if obj.changed_by else None

    def get_changed_by_name(self, obj):
        return obj.changed_by.get_full_name() if obj.changed_by else None

class StaffDocumentSerializer(serializers.ModelSerializer):
    class Meta:
        model = StaffDocument
        fields = "__all__"
        read_only_fields = ["uploaded_at"]


class ModulePermissionSerializer(serializers.ModelSerializer):
    class Meta:
        model = ModulePermission
        fields = ['module_name']



class ChangePasswordSerializer(serializers.Serializer):
    email = serializers.EmailField(required=True)
    new_password = serializers.CharField(required=True, write_only=True, min_length=8)

    def validate_email(self, value):
        try:
            user = CustomUser.objects.get(email=value)
        except CustomUser.DoesNotExist:
            raise serializers.ValidationError("User with this email does not exist.")
        self.context['target_user'] = user
        return value


class AdminForgotPasswordRequestSerializer(serializers.Serializer):
    email = serializers.EmailField(required=True)

    def validate_email(self, value):
        try:
            user = CustomUser.objects.get(email=value)
        except CustomUser.DoesNotExist:
            raise serializers.ValidationError("User with this email does not exist.")
        # Ensure this is an admin/is_superuser 
        if not user.is_superuser:
            raise serializers.ValidationError("Password reset via this endpoint is allowed for admin/is_superuser users only.")
        self.context['target_user'] = user
        return value


class AdminForgotPasswordVerifySerializer(serializers.Serializer):
    email = serializers.EmailField(required=True)
    otp = serializers.CharField(max_length=6, required=True)

    def validate(self, attrs):
        email = attrs.get('email')
        otp = attrs.get('otp')
        try:
            user = CustomUser.objects.get(email=email)
        except CustomUser.DoesNotExist:
            raise serializers.ValidationError({"email": "User with this email does not exist."})
        if not user.is_superuser:
            raise serializers.ValidationError({"email": "This action is allowed for admin/is_superuser users only."})
        # Basic OTP match (no expiry enforcement here to match existing project patterns)
        if not user.otp or user.otp != otp:
            raise serializers.ValidationError({"otp": "Invalid OTP."})
        self.context['target_user'] = user
        return attrs


class AdminForgotPasswordResetSerializer(serializers.Serializer):
    email = serializers.EmailField(required=True)
    otp = serializers.CharField(max_length=6, required=True)
    new_password = serializers.CharField(required=True, write_only=True, min_length=8)

    def validate(self, attrs):
        email = attrs.get('email')
        otp = attrs.get('otp')
        try:
            user = CustomUser.objects.get(email=email)
        except CustomUser.DoesNotExist:
            raise serializers.ValidationError({"email": "User with this email does not exist."})
        if not user.is_superuser:
            raise serializers.ValidationError({"email": "This action is allowed for admin/is_superuser users only."})
        if not user.otp or user.otp != otp:
            raise serializers.ValidationError({"otp": "Invalid OTP."})
        if not user.is_otp_verified:
            raise serializers.ValidationError({"otp": "OTP not verified. Please verify OTP before resetting password."})
        self.context['target_user'] = user
        return attrs
    
class StaffPersonalInfoSerializer(serializers.ModelSerializer):
    profile = StaffProfileSerializer(source='staff_profile', read_only=True)
    class Meta:
        model = CustomUser
        fields = ['id', 'email', 'first_name', 'last_name', 'profile']




## DASHBOARD ---------##

class ProjectsDetailSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProjectManagement
        fields = ['id', 'project_name', 'status', 'start_date', 'end_date']

class TaskListSerializer(serializers.ModelSerializer):
    class Meta:
        model = Task
        fields = [
            "id",
            "task_name",
            "status",
            "end_date",
        ]

class AdminStaffProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = StaffProfile
        fields = [
            "id",
            "phone_number",
            "qualification",
            "staff_email",
            "profile_image",
            "date_of_birth",
            "address",
        ]


# staff reg
class EmployeeRegistrationDocumentSerializer(serializers.ModelSerializer):

    class Meta:
        model = EmployeeRegistrationDocument
        fields = [
            'id',
            'document_type',
            'document_file',
            'created_at',
        ]
        read_only_fields = ['id', 'created_at']


class EmployeeRegistrationSerializer(serializers.ModelSerializer):

    documents = EmployeeRegistrationDocumentSerializer(
        many=True,
        read_only=True
    )
    converted_staff_id = serializers.SerializerMethodField()

    class Meta:
        model = EmployeeRegistration
        fields = [
            'id',
            'first_name',
            'last_name',
            'email',
            'phone_number',
            'qualification',
            'gender',
            'emergency_contact',
            'country',
            'district',
            'state',
            'pincode',
            'date_of_birth',
            'address',
            'profile_photo',
            'status',
            'experience_years',
            'applied_position',
            'is_converted',
            'converted_staff_id',
            'documents',
            'created_at',
            'updated_at',
        ]

        read_only_fields = [
            'id',
            'status',
            'is_converted',
            'converted_staff_id',
            'documents',
            'created_at',
            'updated_at',
        ]

    def get_converted_staff_id(self, obj):
        return obj.converted_staff.id if obj.converted_staff else None


class ConvertEmployeeRegistrationToStaffSerializer(serializers.Serializer):
    email = serializers.EmailField(
        required=False,
        allow_blank=True,
        help_text="Login email for authentication (CustomUser). Defaults to registration.email if not provided."
    )
    staff_email = serializers.EmailField(
        required=False,
        allow_blank=True,
        help_text="Personal/contact email for StaffProfile. Defaults to registration.email if not provided."
    )
    employee_id = serializers.CharField(max_length=50)
    password = serializers.CharField(write_only=True, min_length=6)
    confirm_password = serializers.CharField(write_only=True)
    modules = serializers.ListField(
        child=serializers.ChoiceField(choices=ModulePermission.MODULE_CHOICES),
        allow_empty=False
    )
    role = serializers.CharField(max_length=100)
    salary = serializers.DecimalField(max_digits=10, decimal_places=2)
    start_date = serializers.DateField()
    department = serializers.PrimaryKeyRelatedField(
        queryset=Department.objects.all(),
        required=False,
        allow_null=True
    )
    job_type = serializers.ChoiceField(
        choices=[
            ("full_day", "Full Day"),
            ("part_time", "Part Time"),
            ("internship", "Internship"),
            ("contract", "Contract")
        ],
        required=False,
        allow_null=True
    )
    status = serializers.ChoiceField(
        choices=[
            ("active", "Active"),
            ("probation", "Probation"),
            ("resigned", "Resigned"),
            ("terminated", "Terminated"),
            ("inactive", "Inactive"),
        ],
        default="active"
    )
    signature_image = serializers.ImageField(required=False, allow_null=True)
    earnings = serializers.JSONField(required=False, allow_null=True)
    deductions = serializers.JSONField(required=False, allow_null=True)

    def validate_employee_id(self, value):
        if JobDetail.objects.filter(employee_id=value).exists():
            raise serializers.ValidationError(
                f"Employee ID '{value}' already exists. Please use a unique ID."
            )
        return value

    def validate(self, attrs):
        if attrs.get("password") != attrs.get("confirm_password"):
            raise serializers.ValidationError({
                "confirm_password": "Passwords do not match."
            })
        return attrs
