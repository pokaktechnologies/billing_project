from rest_framework import serializers
from django.contrib.auth import authenticate

from ..services.turnstile import verify_turnstile
from ..models import *
import random
from django.db import transaction
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from rest_framework import serializers
from django.utils import timezone
from attendance.models import DailyAttendance, AttendanceSession
from accounts.models import CustomUser
from datetime import datetime
from django.utils import timezone

from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from django.utils import timezone
from datetime import datetime
from attendance.models import DailyAttendance, AttendanceSession

from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from django.utils import timezone
from datetime import datetime, time as dt_time
from attendance.models import DailyAttendance, AttendanceSession
from django.db.models import Sum, F, DecimalField, ExpressionWrapper
from django.db.models.functions import Coalesce
from decimal import Decimal
from finance.utils import round_decimal

class CustomTokenObtainPairSerializer(TokenObtainPairSerializer):
    def validate(self, attrs):

        request = self.context.get("request")

        if request:
            turnstile_token = request.data.get("turnstile_token")
            remote_ip = request.META.get("REMOTE_ADDR")

            is_valid, error = verify_turnstile(
                token=turnstile_token,
                remote_ip=remote_ip
            )

            if not is_valid:
                raise serializers.ValidationError({
                    "detail": error
                })

        data = super().validate(attrs)

        user = self.user

        # prevent students from satfff login
        if hasattr(user, "staff_profile"):
            if hasattr(user.staff_profile, "student_profile"):
                raise serializers.ValidationError({
                    "detail": "please login using the student login"
                })

        # Prevent superusers from obtaining tokens via this endpoint
        if getattr(user, 'is_superuser', False):
            raise serializers.ValidationError({
                "detail": "Superuser login via this token endpoint is not allowed."
            })
        
        # ---------------------------
        # 2. Block staff with invalid job status
        # ---------------------------
        if hasattr(user, "staff_profile"):
            job = getattr(user.staff_profile, "job_detail", None)
            if job and job.status in ["terminated", "inactive", "resigned"]:
                raise serializers.ValidationError({
                    "detail": f"Login denied. Staff status is '{job.status}'."
                })
        now = timezone.localtime()
        current_time = now.time()

        # Define sessions with thresholds
        sessions = {
            "session1": {"start": dt_time(9, 0), "end": dt_time(12, 0), "late_threshold": dt_time(9, 15)},
            "session2": {"start": dt_time(12, 0), "end": dt_time(15, 0), "late_threshold": dt_time(12, 15)},
            "session3": {"start": dt_time(15, 0), "end": dt_time(18, 0), "late_threshold": dt_time(15, 15)},
        }

        session_name = None
        login_time = None
        session_status = None

        if hasattr(user, "staff_profile"):
            # --- Morning session special rules ---
            if current_time < dt_time(8, 0):
                # Before 8:00 AM → just allow login, no attendance recorded
                print(f"{user.email} logged in before 8:00 AM. No attendance recorded yet.")
                return data
            elif dt_time(8, 0) <= current_time < dt_time(9, 0):
                # Clamp to 9:00 AM
                session_name = "session1"
                login_time = timezone.make_aware(datetime.combine(now.date(), dt_time(9, 0)))
                session_status = "present"
            elif dt_time(9, 0) <= current_time < dt_time(12, 0):
                # After 9:00 AM → normal late calculation
                session_name = "session1"
                login_time = timezone.make_aware(datetime.combine(now.date(), current_time))
                session_status = "present" if current_time <= sessions["session1"]["late_threshold"] else "late"
            # --- Afternoon & Evening sessions ---
            elif dt_time(12, 0) <= current_time < dt_time(15, 0):
                session_name = "session2"
                login_time = timezone.make_aware(datetime.combine(now.date(), current_time))
                session_status = "present" if current_time <= sessions["session2"]["late_threshold"] else "late"
            elif dt_time(15, 0) <= current_time < dt_time(18, 0):
                session_name = "session3"
                login_time = timezone.make_aware(datetime.combine(now.date(), current_time))
                session_status = "present" if current_time <= sessions["session3"]["late_threshold"] else "late"

            # Update attendance
            if session_name:
                try:
                    daily_attendance = DailyAttendance.objects.get(
                        staff=user.staff_profile,
                        date=now.date()
                    )
                    attendance_session, created = AttendanceSession.objects.get_or_create(
                        daily_attendance=daily_attendance,
                        session=session_name,
                        defaults={"login_time": login_time, "status": session_status}
                    )
                    if not created and not attendance_session.login_time:
                        attendance_session.login_time = login_time
                        attendance_session.status = session_status
                        attendance_session.save()
                    print(f"{user.email} | {session_name} login at {login_time}, status: {session_status}")
                except DailyAttendance.DoesNotExist:
                    print(f"No daily attendance for {user.email} today")
        else:
            print(f"Skipping attendance update for {user.email} (not staff)")

        return data
    
class StudentTokenObtainPairSerializer(TokenObtainPairSerializer):
    def validate(self, attrs):

        # request = self.context.get("request")

        # if request:
        #     turnstile_token = request.data.get("turnstile_token")
        #     remote_ip = request.META.get("REMOTE_ADDR")

        #     is_valid, error = verify_turnstile(
        #         token=turnstile_token,
        #         remote_ip=remote_ip
        #     )

        #     if not is_valid:
        #         raise serializers.ValidationError({
        #             "detail": error
        #         })

        data = super().validate(attrs)

        user = self.user

        # User must have a staff profile
        if not hasattr(user, "staff_profile"):
            raise serializers.ValidationError({
                "detail": "Invalid student account."
            })
        
        if not hasattr(user.staff_profile, "student_profile"):
            raise serializers.ValidationError({
                "detail": "Please login using the Staff Login."
            })

        # Prevent superusers from obtaining tokens via this endpoint
        if getattr(user, 'is_superuser', False):
            raise serializers.ValidationError({
                "detail": "Superuser login via this token endpoint is not allowed."
            })
        
        # ---------------------------
        # 2. Block staff with invalid job status
        # ---------------------------
        # if hasattr(user, "staff_profile"):
        #     job = getattr(user.staff_profile, "job_detail", None)
        #     if job and job.status in ["terminated", "inactive", "resigned"]:
        #         raise serializers.ValidationError({
        #             "detail": f"Login denied. Staff status is '{job.status}'."
        #         })
        # now = timezone.localtime()
        # current_time = now.time()

        # # Define sessions with thresholds
        # sessions = {
        #     "session1": {"start": dt_time(9, 0), "end": dt_time(12, 0), "late_threshold": dt_time(9, 15)},
        #     "session2": {"start": dt_time(12, 0), "end": dt_time(15, 0), "late_threshold": dt_time(12, 15)},
        #     "session3": {"start": dt_time(15, 0), "end": dt_time(18, 0), "late_threshold": dt_time(15, 15)},
        # }

        # session_name = None
        # login_time = None
        # session_status = None

        # if hasattr(user, "staff_profile"):
        #     # --- Morning session special rules ---
        #     if current_time < dt_time(8, 0):
        #         # Before 8:00 AM → just allow login, no attendance recorded
        #         print(f"{user.email} logged in before 8:00 AM. No attendance recorded yet.")
        #         return data
        #     elif dt_time(8, 0) <= current_time < dt_time(9, 0):
        #         # Clamp to 9:00 AM
        #         session_name = "session1"
        #         login_time = timezone.make_aware(datetime.combine(now.date(), dt_time(9, 0)))
        #         session_status = "present"
        #     elif dt_time(9, 0) <= current_time < dt_time(12, 0):
        #         # After 9:00 AM → normal late calculation
        #         session_name = "session1"
        #         login_time = timezone.make_aware(datetime.combine(now.date(), current_time))
        #         session_status = "present" if current_time <= sessions["session1"]["late_threshold"] else "late"
        #     # --- Afternoon & Evening sessions ---
        #     elif dt_time(12, 0) <= current_time < dt_time(15, 0):
        #         session_name = "session2"
        #         login_time = timezone.make_aware(datetime.combine(now.date(), current_time))
        #         session_status = "present" if current_time <= sessions["session2"]["late_threshold"] else "late"
        #     elif dt_time(15, 0) <= current_time < dt_time(18, 0):
        #         session_name = "session3"
        #         login_time = timezone.make_aware(datetime.combine(now.date(), current_time))
        #         session_status = "present" if current_time <= sessions["session3"]["late_threshold"] else "late"

        #     # Update attendance
        #     if session_name:
        #         try:
        #             daily_attendance = DailyAttendance.objects.get(
        #                 staff=user.staff_profile,
        #                 date=now.date()
        #             )
        #             attendance_session, created = AttendanceSession.objects.get_or_create(
        #                 daily_attendance=daily_attendance,
        #                 session=session_name,
        #                 defaults={"login_time": login_time, "status": session_status}
        #             )
        #             if not created and not attendance_session.login_time:
        #                 attendance_session.login_time = login_time
        #                 attendance_session.status = session_status
        #                 attendance_session.save()
        #             print(f"{user.email} | {session_name} login at {login_time}, status: {session_status}")
        #         except DailyAttendance.DoesNotExist:
        #             print(f"No daily attendance for {user.email} today")
        # else:
        #     print(f"Skipping attendance update for {user.email} (not staff)")

        return data

class CustomClientTokenObtainPairSerializer(TokenObtainPairSerializer):

    def validate(self, attrs):
        data = super().validate(attrs)
        user = self.user

        # Block superuser
        if user.is_superuser:
            raise serializers.ValidationError({
                "detail": "Admin login not allowed here."
            })

        # Allowed modules
        allowed_modules = ["client", "sales_person", "marketing"]

        has_permission = ModulePermission.objects.filter(
            user=user,
            module_name__in=allowed_modules
        ).exists()

        # Block only if NONE of the allowed permissions exist
        if not has_permission:
            raise serializers.ValidationError({
                "detail": "You do not have client access permission."
            })

        return data



# Custom serializer for superuser token obtain (allows only superusers)
class CustomSuperuserTokenObtainPairSerializer(TokenObtainPairSerializer):
    def validate(self, attrs):
        data = super().validate(attrs)
        user = self.user
        # Allow only superusers to obtain tokens via this endpoint
        if not getattr(user, 'is_superuser', False):
            raise serializers.ValidationError({
                "detail": "Only superuser may obtain token from this endpoint."
            })

        # Add extra fields to response
        data["user_id"] = user.id
        data["email"] = user.email
        data["is_superuser"] = user.is_superuser

        return data

# Serializer for user registration
class CustomUserCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = CustomUser
        fields = ('first_name', 'last_name', 'email', 'password')
        extra_kwargs = {'password': {'write_only': True}}

    def create(self, validated_data):
        user = CustomUser.objects.create_user(
            first_name=validated_data['first_name'],
            last_name=validated_data['last_name'],
            email=validated_data['email'],
            password=validated_data['password']
        )
        return user

# Serializer for OTP verification
class OTPSerializer(serializers.Serializer):
    email = serializers.EmailField()
    otp = serializers.CharField(max_length=6)



class GettingStartedSerializer(serializers.ModelSerializer):
    class Meta:
        model = CustomUser
        fields = ['email','organization_name', 'business_location', 'state_province']    
        read_only_fields = ['email']
        
class QuotationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Quotation
        fields = '__all__'
        


class FeatureSerializer(serializers.ModelSerializer):
    class Meta:
        model = Feature
        fields = '__all__'
        

class HelpLinkSerializer(serializers.ModelSerializer):
    class Meta:
        model = HelpLink
        fields = '__all__'

class NotificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Notification
        fields = '__all__'

class UserSettingSerializer(serializers.ModelSerializer):
    class Meta:
        model = UserSetting
        fields = '__all__'

class FeedbackSerializer(serializers.ModelSerializer):
    class Meta:
        model = Feedback
        fields = '__all__'        
        

class PrintTermsAndConditionsSerializer(serializers.ModelSerializer):
    termsandconditions = serializers.CharField(source='terms_and_conditions.title', read_only=True)

    class Meta:
        model = TermsAndConditionsPoint
        fields = '__all__'

    



            
class DeliveryOrderSerializer(serializers.ModelSerializer):
    class Meta:
        model = DeliveryOrder
        fields = [
            'id',
            'customer_name',
            'delivery_number',
            'delivery_date',
            'delivery_amount',
            'delivery_location',
            'received_location',
            'salesperson',
            'terms',
            'due_date',
            'subject',
            'attachments',
            'quantity'
        ]
        read_only_fields = ['delivery_number']        
        
# class SupplierPurchaseSerializer(serializers.ModelSerializer):
#     class Meta:
#         model = SupplierPurchase
#         fields = [
#                 'id', 'supplier_name', 'purchase_number', 'date', 'amount', 'terms', 
#                 'due_date', 'purchase_person', 'subject', 'add_stock', 'attachments','quantity'
#             ]
#         read_only_fields = ['supplier_number']        
        

class SupplierSerializer(serializers.ModelSerializer):
    class Meta:
        model = Supplier
        fields = '__all__'

class SupplierDetailSerializer(serializers.ModelSerializer):
    termsandconditions_title = serializers.CharField(source='payment_terms.title', read_only=True)
    termsandconditions = serializers.SerializerMethodField()
    class Meta:
        model = Supplier
        fields = '__all__' 

    def get_termsandconditions(self, obj):
        # Get related TermsAndConditions
        terms = obj.payment_terms
        # Get points related to this TermsAndConditions
        points = TermsAndConditionsPoint.objects.filter(terms_and_conditions=terms)
        return PrintTermsAndConditionsSerializer(points, many=True).data  

        
class DeliveryChallanSerializer(serializers.ModelSerializer):
    class Meta:
        model = DeliveryChallan
        fields = '__all__'
        
# class ProductSerializer(serializers.ModelSerializer):
#     unit = serializers.CharField()  #
#     category=serializers.CharField()
#     salesperson = SalesPersonSerializer(read_only=True)

    
    
#     class Meta:
#         model = Product
#         fields = ['id','name', 'product_description', 'unit', 'unit_price', 'category','sgst','cgst','SalesPerson',]
        

#     def validate_unit(self, value):
#         """Fetch and return the Unit instance based on its name."""
#         try:
#             return Unit.objects.get(name=value)
#         except Unit.DoesNotExist:
#             raise serializers.ValidationError(f"Unit '{value}' does not exist.")

#     def validate_category(self, value):
#         """Fetch and return the Category instance based on its name or ID."""
#         try:
#             # You can modify this logic based on your input (name or ID)
#             if value.isdigit():  # Check if it's an ID
#                 return Category.objects.get(id=value)
#             else:  # Otherwise, assume it's a category name
#                 return Category.objects.get(name=value)
#         except Category.DoesNotExist:
#             raise serializers.ValidationError(f"Category '{value}' does not exist.")

#     def create(self, validated_data):
#         """Override create method to handle unit and category assignment."""
#         unit_instance = validated_data.pop('unit')  # `unit` is already validated as a Unit instance
#         category_instance = validated_data.pop('category')  # `category` is also validated as a Category instance

#         validated_data['unit'] = unit_instance
#         validated_data['category'] = category_instance

#         return Product.objects.create(**validated_data)

    # def update(self, instance, validated_data):
    #     """Override update method to handle unit and category assignment."""
    #     unit_instance = validated_data.pop('unit', None)
    #     category_instance = validated_data.pop('category', None)

    #     if unit_instance:
    #         instance.unit = unit_instance  # Assign Unit instance
    #     if category_instance:
    #         instance.category = category_instance  # Assign Category instance

    #     for attr, value in validated_data.items():
    #         setattr(instance, attr, value)
    #     instance.save()
    #     return instance
    
    
class CustomerSerializer(serializers.ModelSerializer):
    class Meta:
        model = Customer
        fields = '__all__'
        
 

def build_salesperson_defaults_from_staff(staff_profile):
    """Extract pre-filled SalesPerson field defaults from a StaffProfile and its user/job detail."""
    user = staff_profile.user
    job_detail = getattr(staff_profile, 'job_detail', None)
    phone_val = (staff_profile.phone_number or user.emergency_contact or '').strip()[:15] or None

    country_val = None
    if user.country:
        country_name = str(user.country.name or '').strip()
        country_val = country_name if len(country_name) <= 15 else (user.country.code or '')[:15]

    return {
        'assigned_staff': staff_profile.id,
        'first_name': (user.first_name or '').strip() or None,
        'last_name': (user.last_name or '').strip() or None,
        'designation': (job_detail.role or '').strip() or None if job_detail else None,
        'email': (staff_profile.staff_email or user.email or '').strip() or None,
        'phone': phone_val,
        'mobile': phone_val,
        'address': staff_profile.address or None,
        'country': country_val,
        'state': (user.state or user.state_province or '').strip() or None,
    }


class SalesPersonSerializer(serializers.ModelSerializer):
    assigned_staff_email = serializers.CharField(
        source='assigned_staff.staff_email',
        read_only=True,
        default=None,
    )
    assigned_staff_user_id = serializers.IntegerField(
        source='assigned_staff.user_id',
        read_only=True,
        default=None,
    )

    class Meta:
        model = SalesPerson
        fields = '__all__'
        read_only_fields = []
        extra_kwargs = {
            'first_name': {'required': False, 'allow_blank': True},
            'email': {'required': False, 'allow_blank': True},
            'phone': {'required': False, 'allow_blank': True},
            'mobile': {'required': False, 'allow_blank': True},
            'incentive': {'required': False, 'default': Decimal('0.00')},
        }

    def validate(self, attrs):
        attrs = super().validate(attrs)
        staff_profile = attrs.get(
            'assigned_staff',
            getattr(self.instance, 'assigned_staff', None),
        )

        # Treat blank strings on auto-fillable fields as omitted so staff defaults populate them cleanly
        for key in ['first_name', 'last_name', 'designation', 'email', 'phone', 'mobile', 'address', 'country', 'state']:
            if key in attrs and isinstance(attrs[key], str) and not attrs[key].strip():
                attrs[key] = None

        if staff_profile is not None:
            defaults = build_salesperson_defaults_from_staff(staff_profile)
            for field in ['first_name', 'last_name', 'designation', 'email', 'phone', 'mobile', 'address', 'country', 'state']:
                if not attrs.get(field) and not getattr(self.instance, field, None):
                    if defaults.get(field) is not None:
                        attrs[field] = defaults[field]

        if 'incentive' not in attrs and self.instance is None:
            attrs['incentive'] = Decimal('0.00')

        # Enforce required model fields after auto-fill
        missing_errors = {}
        for req_field, label in [
            ('first_name', 'First name'),
            ('email', 'Email'),
            ('phone', 'Phone'),
            ('mobile', 'Mobile'),
        ]:
            val = attrs.get(req_field) if req_field in attrs else getattr(self.instance, req_field, None)
            if not val:
                missing_errors[req_field] = [
                    f"{label} is required (enter manually or ensure the selected staff profile has it)."
                ]
        if missing_errors:
            raise serializers.ValidationError(missing_errors)

        # Check uniqueness on auto-filled fields (which bypass DRF field-level UniqueValidator when omitted)
        qs = SalesPerson.objects.all()
        if self.instance is not None:
            qs = qs.exclude(pk=self.instance.pk)

        unique_errors = {}
        email_val = attrs.get('email')
        if email_val and qs.filter(email__iexact=email_val).exists():
            unique_errors['email'] = ["Salesperson with this email already exists."]
        phone_val = attrs.get('phone')
        if phone_val and qs.filter(phone=phone_val).exists():
            unique_errors['phone'] = ["Salesperson with this phone already exists."]
        mobile_val = attrs.get('mobile')
        if mobile_val and qs.filter(mobile=mobile_val).exists():
            unique_errors['mobile'] = ["Salesperson with this mobile already exists."]
        if unique_errors:
            raise serializers.ValidationError(unique_errors)

        return attrs        

      
        
class QuotationOrderSerializer(serializers.ModelSerializer):
    quotation_date_display = serializers.SerializerMethodField()
    client_firstname = serializers.CharField(source='client.first_name', read_only=True)
    client_lastname = serializers.CharField(source='client.last_name', read_only=True)
    client_number = serializers.CharField(source='client.customer_number', read_only=True)
    lead_number = serializers.CharField(source='lead.lead_number', read_only=True)
    lead_date = serializers.DateTimeField(source='lead.created_at', read_only=True)
    salesperson_first_name = serializers.CharField(source='client.salesperson.first_name', read_only=True, default=None)
    salesperson_last_name = serializers.CharField(source='client.salesperson.last_name', read_only=True, default=None)
    

    class Meta:
        model = QuotationOrderModel
        exclude = ['contract']

    def get_quotation_date_display(self, obj):
        if obj.quotation_date:
            return obj.quotation_date.strftime('%d-%m-%Y')
        return None


class QuotationItemSerializer(serializers.ModelSerializer):
    unit_price = serializers.SerializerMethodField()
    total = serializers.SerializerMethodField()
    sub_total = serializers.SerializerMethodField()
    product_name = serializers.CharField(source='product.name', read_only=True)
    product_description = serializers.CharField(source='product.product_description', read_only=True)
    quantity = serializers.SerializerMethodField()
    code = serializers.CharField(source='product.code', read_only=True)
    
    class Meta:
        model = QuotationItem
        fields = "__all__"   

    def format_currency(self, value):
        # Format float or Decimal with commas and 2 decimal places
        return "{:,.2f}".format(value)

    def get_unit_price(self, obj):
        return self.format_currency(obj.unit_price)

    def get_total(self, obj):
        return self.format_currency(obj.total)

    def get_sgst(self, obj):
        return self.format_currency(obj.sgst)

    def get_cgst(self, obj):
        return self.format_currency(obj.cgst)

    def get_sub_total(self, obj):
        return self.format_currency(obj.sub_total)

    def get_quantity(self, obj):
        q = obj.quantity
        return int(q) if q == int(q) else float(q)
 
        
class NewQuotationOrderSerializer(serializers.ModelSerializer):
    class Meta:
        model = QuotationOrderModel
        fields = '__all__'


class NewQuotationItemSerializer(serializers.ModelSerializer):
    quotation = NewQuotationOrderSerializer()

    class Meta:
        model = QuotationItem
        fields = ['quotation', 'product', 'quantity'] 

 

class PrintQuotationOrderSerializer(serializers.ModelSerializer):
    items = QuotationItemSerializer(many=True)
    client = CustomerSerializer()
    salesperson = serializers.SerializerMethodField()
    termsandconditions_title = serializers.CharField(source='termsandconditions.title', read_only=True)
    termsandconditions = serializers.SerializerMethodField()
    subtotal = serializers.SerializerMethodField()
    total = serializers.SerializerMethodField()
    contract_title = serializers.CharField(source='contract.title', read_only=True)
    contract = serializers.SerializerMethodField()
    lead_number = serializers.CharField(source='lead.lead_number', read_only=True)
    lead_date = serializers.DateTimeField(source='lead.created_at', read_only=True)
    lead_name = serializers.CharField(source='lead.name', read_only=True)
    grand_total = serializers.SerializerMethodField()

    class Meta:
        model = QuotationOrderModel
        fields = '__all__'
    
    def format_price(self, price):
        try:
            return "{:,.2f}".format(float(price))
        except (ValueError, TypeError):
            return price
    
    def get_salesperson(self, obj):
        if obj.client and obj.client.salesperson:
            return SalesPersonSerializer(obj.client.salesperson).data
        return None
    
    def get_grand_total(self, obj):
        return self.format_price(obj.grand_total)
    
    def get_termsandconditions(self, obj):
        terms = obj.termsandconditions
        points = TermsAndConditionsPoint.objects.filter(terms_and_conditions=terms)
        return PrintTermsAndConditionsSerializer(points, many=True).data
    
    def get_subtotal(self, obj):
        subtotal = sum(item.sub_total for item in obj.items.all())
        return "{:,.2f}".format(subtotal)

    def get_total(self, obj):
        # If total includes taxes outside the sub_total, sum accordingly
        # But usually sub_total includes taxes, so sum sub_total is enough
        total = sum(item.total for item in obj.items.all())
        return "{:,.2f}".format(total)
    
    def get_contract(self, obj):
        contract = obj.contract
        if not contract:
            return None

        contract_data = {
            "id": contract.id,
            "title": contract.title,
            "sections": []
        }

        for section in contract.sections.all():

            section_data = {
                "id": section.id,
                "title": section.title,
                "subtitles": []
            }

            for subtitle in section.subtitles.all():

                subtitle_data = {
                    "id": subtitle.id,
                    "title": subtitle.title,
                    "points": list(
                        subtitle.points.values(
                            "id",
                            "points"
                        )
                    )
                }

                section_data["subtitles"].append(subtitle_data)

            contract_data["sections"].append(section_data)

        return contract_data




        
class NewsalesOrderSerializer(serializers.ModelSerializer):
    client_firstname = serializers.CharField(source='customer.first_name', read_only=True)
    client_lastname = serializers.CharField(source='customer.last_name', read_only=True)
    mobile_number = serializers.CharField(source='customer.mobile', read_only=True)
    bank_name = serializers.CharField(source='bank_account.bank_name', read_only=True)
    bank_account_number = serializers.CharField(source='bank_account.account_number', read_only=True)
    termsandconditions_title = serializers.CharField(source='termsandconditions.title', read_only=True)
    salesperson_name = serializers.CharField(source='customer.salesperson.first_name', read_only=True)
    class Meta:
        model = SalesOrderModel
        fields = '__all__'
        read_only_fields = (
            'sales_order_number', 
            'grand_total', 
            'client_name',
             'mobile_number', 
             'bank_name', 
             'bank_account_number', 
             'termsandconditions_title', 
             'is_delivered',
             'salesperson_name',
             )

# class SalesOrderItemSerializer(serializers.ModelSerializer):
#     product_name = serializers.CharField(source='product.name', read_only=True)
#     product_description = serializers.CharField(source='product.product_description', read_only=True)
#     quantity = serializers.SerializerMethodField()
#     pending_quantity = serializers.SerializerMethodField()
    
#     class Meta:
#         model = SalesOrderItem
#         fields = '__all__'
    
#     def get_quantity(self, obj):
#         q = obj.quantity
#         return int(q) if q == int(q) else float(q)
    
#     def get_pending_quantity(self, obj):
#         q = obj.pending_quantity
#         return int(q) if q == int(q) else float(q)
    

class SalesOrderItemSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(source='product.name', read_only=True)
    product_description = serializers.CharField(source='product.product_description', read_only=True)
    quantity = serializers.SerializerMethodField()
    pending_quantity = serializers.SerializerMethodField()
    unit_price = serializers.SerializerMethodField()
    total = serializers.SerializerMethodField()
    sgst = serializers.SerializerMethodField()
    cgst = serializers.SerializerMethodField()
    sub_total = serializers.SerializerMethodField()

    class Meta:
        model = SalesOrderItem
        fields = '__all__'

    def get_quantity(self, obj):
        q = obj.quantity
        return int(q) if q == int(q) else float(q)

    def get_pending_quantity(self, obj):
        q = obj.pending_quantity
        return int(q) if q == int(q) else float(q)

    def format_currency(self, value):
        # Format float or Decimal with commas and 2 decimal places
        return "{:,.2f}".format(value)

    def get_unit_price(self, obj):
        return self.format_currency(obj.unit_price)

    def get_total(self, obj):
        return self.format_currency(obj.total)

    def get_sgst(self, obj):
        return self.format_currency(obj.sgst)

    def get_cgst(self, obj):
        return self.format_currency(obj.cgst)

    def get_sub_total(self, obj):
        return self.format_currency(obj.sub_total)


class SalesOrderItemOnlySerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(source='product.name', read_only=True)
    product_description = serializers.CharField(source='product.product_description', read_only=True)
    
    class Meta:
        model = SalesOrderItem
        fields = '__all__'

class PrintSalesOrderSerializer(serializers.ModelSerializer):
    bank = serializers.SerializerMethodField()
    items = SalesOrderItemSerializer(many=True, read_only=True)
    customer = CustomerSerializer(read_only=True)
    salesperson = serializers.SerializerMethodField()
    subtotal = serializers.SerializerMethodField()
    total = serializers.SerializerMethodField()
    termsandconditions = serializers.SerializerMethodField()
    termsandconditions_title = serializers.CharField(source='termsandconditions.title', read_only=True)

    class Meta:
        model = SalesOrderModel
        fields = '__all__'
        read_only_fields = (
            'sales_order_number', 
            'termsandconditions_title', 
            'grand_total',
            'customer', 
            'bank', 
            'items', 
            'salesperson', 
            'subtotal', 
            'total'
        )

    def get_bank(self, obj):
        bank = obj.bank_account
        return BankAccountSerializer(bank).data if bank else None

    def get_salesperson(self, obj):
        # Get salesperson via customer relation
        if obj.customer and obj.customer.salesperson:
            return SalesPersonSerializer(obj.customer.salesperson).data
        return None

    
    def get_subtotal(self, obj):
        subtotal = sum(item.sub_total for item in obj.items.all())
        return "{:,.2f}".format(subtotal)

    def get_total(self, obj):
        # If total includes taxes outside the sub_total, sum accordingly
        # But usually sub_total includes taxes, so sum sub_total is enough
        total = sum(item.total for item in obj.items.all())
        return "{:,.2f}".format(total)
    
    def get_termsandconditions(self, obj):
        terms = obj.termsandconditions
        points = TermsAndConditionsPoint.objects.filter(terms_and_conditions=terms)
        return PrintTermsAndConditionsSerializer(points, many=True).data


class NewDeliverySerializer(serializers.ModelSerializer):
    client_firstname = serializers.CharField(source='customer.first_name', read_only=True)
    client_lastname = serializers.CharField(source='customer.last_name', read_only=True)
    sales_order_number = serializers.CharField(source='sales_order.sales_order_number', read_only=True)
    termsandconditions_title = serializers.CharField(source='termsandconditions.title', read_only=True)
    class Meta:
        model = DeliveryFormModel
        fields = '__all__'

class DeliveryItemsSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(source='product.name', read_only=True)
    product_description = serializers.CharField(source='product.product_description', read_only=True)
    delivered_quantity = serializers.SerializerMethodField()
    class Meta:
        model = DeliveryItem
        fields = '__all__' 
    
    def get_delivered_quantity(self, obj):
        q = obj.delivered_quantity
        return int(q) if q == int(q) else float(q)


class PrintDeliveryItemsSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(source='product.name', read_only=True)
    product_description = serializers.CharField(source='product.product_description', read_only=True)
    delivered_quantity = serializers.SerializerMethodField()
    unit_price = serializers.SerializerMethodField()
    total = serializers.SerializerMethodField()
    sgst = serializers.SerializerMethodField()
    cgst = serializers.SerializerMethodField()
    sub_total = serializers.SerializerMethodField()
    class Meta:
        model = DeliveryItem
        fields = '__all__' 
    
    def get_delivered_quantity(self, obj):
        q = obj.delivered_quantity
        return int(q) if q == int(q) else float(q)

    def format_currency(self, value):
        # Format float or Decimal with commas and 2 decimal places
        return "{:,.2f}".format(value)

    def get_unit_price(self, obj):
        return self.format_currency(obj.unit_price)

    def get_total(self, obj):
        return self.format_currency(obj.total)

    def get_sgst(self, obj):
        return self.format_currency(obj.sgst)

    def get_cgst(self, obj):
        return self.format_currency(obj.cgst)

    def get_sub_total(self, obj):
        return self.format_currency(obj.sub_total)


class PrintDeliverySerializer(serializers.ModelSerializer):
    items = PrintDeliveryItemsSerializer(many=True, read_only=True)
    customer = CustomerSerializer(read_only=True)
    termsandconditions = serializers.SerializerMethodField()
    sales_order_number = serializers.CharField(source='sales_order.sales_order_number', read_only=True)
    subtotal = serializers.SerializerMethodField()
    total = serializers.SerializerMethodField()
    grand_total = serializers.SerializerMethodField()
    salesperson = serializers.SerializerMethodField()

    class Meta:
        model = DeliveryFormModel
        fields = '__all__'

    def get_subtotal(self, obj):
        subtotal = sum(item.sub_total for item in obj.items.all())
        return "{:,.2f}".format(subtotal)

    def get_total(self, obj):
        # If total includes taxes outside the sub_total, sum accordingly
        # But usually sub_total includes taxes, so sum sub_total is enough
        total = sum(item.total for item in obj.items.all())
        return "{:,.2f}".format(total)
    
    def get_salesperson(self, obj):
        # Get salesperson via customer relation
        if obj.customer and obj.customer.salesperson:
            return SalesPersonSerializer(obj.customer.salesperson).data
        return None
    
    def get_grand_total(self, obj):
        return "{:,.2f}".format(obj.grand_total)

    def get_termsandconditions(self, obj):
        # Get related TermsAndConditions
        terms = obj.termsandconditions
        # Get points related to this TermsAndConditions
        points = TermsAndConditionsPoint.objects.filter(terms_and_conditions=terms)
        return PrintTermsAndConditionsSerializer(points, many=True).data


def get_intern_student_center(obj):
    """Resolve the internship Center linked to an intern receipt or invoice."""
    if not getattr(obj, "intern_id", None) or not obj.intern:
        return None
    student_profile = getattr(obj.intern, "student_profile", None)
    return getattr(student_profile, "center", None) if student_profile else None


class ReceiptSerializer(serializers.ModelSerializer):
    # termsandconditions_title = serializers.CharField(source='termsandconditions.title', read_only=True)
    client_firstname = serializers.CharField(source='client.first_name', read_only=True)
    client_lastname = serializers.CharField(source='client.last_name', read_only=True)
    client_number = serializers.CharField(source='client.customer_number', read_only=True)
    invoice_number = serializers.SerializerMethodField()
    tax_amount = serializers.SerializerMethodField()
    total_amount_without_tax = serializers.SerializerMethodField()
    intern_name = serializers.SerializerMethodField()
    course_name = serializers.SerializerMethodField()
    gst_number = serializers.SerializerMethodField()
    center = serializers.SerializerMethodField()
    center_name = serializers.SerializerMethodField()

    class Meta:
        model = ReceiptModel
        fields = '__all__'

    def get_invoice_number(self, obj):
        return obj.invoice.invoice_number if obj.invoice else None
    
    def get_tax_amount(self, obj):
        rate = obj.tax_rate or Decimal("0.00")
        amount = obj.cheque_amount or Decimal("0.00")

        if rate <= 0:
            return Decimal("0.00")

        tax_amount = (amount * rate) / (Decimal("100.00") + rate)
        return format(tax_amount, '.2f')
    
    def get_total_amount_without_tax(self, obj):
        rate = obj.tax_rate or Decimal("0.00")
        amount = obj.cheque_amount or Decimal("0.00")

        if rate <= 0:
            return amount

        tax_amount = (amount * rate) / (Decimal("100.00") + rate)
        total_amount_without_tax = amount - tax_amount
        return format(total_amount_without_tax, '.2f')
    
    def get_intern_name(self, obj):
        if obj.intern:
            return f"{obj.intern.user.first_name} {obj.intern.user.last_name}".strip()
        return None

    def get_course_name(self, obj):
        return obj.course.title if obj.course else None
    
    def get_gst_number(self, obj):
        return obj.client.gst_number if obj.client else None

    def get_center(self, obj):
        center = get_intern_student_center(obj)
        return center.id if center else None

    def get_center_name(self, obj):
        center = get_intern_student_center(obj)
        return center.name if center else None
    
    def to_representation(self, instance):
        ret = super().to_representation(instance)
        if 'tax_rate' in ret and ret['tax_rate'] is not None:
            # Remove trailing zeros from tax_rate
            try:
                rate = Decimal(str(ret['tax_rate']))
                normalized = rate.normalize()
                # Ensure we don't use scientific notation and return as string/float as per serializer field type
                ret['tax_rate'] = format(normalized, 'f')
            except Exception:
                pass
        return ret
    

    
class ReceiptForInvoiceSerializer(serializers.ModelSerializer):
    invoice_number = serializers.SerializerMethodField()

    class Meta:
        model = ReceiptModel
        fields = '__all__'

    def get_invoice_number(self, obj):
        return obj.invoice.invoice_number if obj.invoice else None

    def to_representation(self, instance):
        ret = super().to_representation(instance)
        if 'tax_rate' in ret and ret['tax_rate'] is not None:
            try:
                rate = Decimal(str(ret['tax_rate']))
                ret['tax_rate'] = format(rate.normalize(), 'f')
            except Exception:
                pass
        return ret

class PrintReceiptSerializer(serializers.ModelSerializer):
    # termsandconditions = serializers.SerializerMethodField()
    # termsandconditions_title = serializers.CharField(source='termsandconditions.title', read_only=True)
    salesperson = serializers.SerializerMethodField()
    client = CustomerSerializer(read_only=True)
    invoice_number = serializers.SerializerMethodField()
    invoice_grand_total = serializers.SerializerMethodField()

    class Meta:
        model = ReceiptModel
        fields = '__all__'

    def get_invoice_grand_total(self, obj):
        if obj.invoice and obj.invoice.invoice_grand_total is not None:
            return "{:,.2f}".format(obj.invoice.invoice_grand_total)
        return None  # or return None, depending on your use case
    def get_invoice_number(self, obj):
        return obj.invoice.invoice_number if obj.invoice else None
        
    # def get_termsandconditions(self, obj):
    #     # Get related TermsAndConditions
    #     terms = obj.termsandconditions
    #     # Get points related to this TermsAndConditions
    #     points = TermsAndConditionsPoint.objects.filter(terms_and_conditions=terms)
    #     return PrintTermsAndConditionsSerializer(points, many=True).data
    
    def get_salesperson(self, obj):
        salesperson = obj.client.salesperson
        return SalesPersonSerializer(salesperson).data if salesperson else None

    def to_representation(self, instance):
        ret = super().to_representation(instance)
        if 'tax_rate' in ret and ret['tax_rate'] is not None:
            try:
                rate = Decimal(str(ret['tax_rate']))
                ret['tax_rate'] = format(rate.normalize(), 'f')
            except Exception:
                pass
        return ret




class SalesReturnItemSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(required=False)  # IMPORTANT

    invoice_item_id = serializers.PrimaryKeyRelatedField(
        queryset=InvoiceItem.objects.all(),
        source='invoice_item',
        write_only=True
    )

    product_name = serializers.CharField(
        source='invoice_item.product.name',
        read_only=True
    )

    class Meta:
        model = SalesReturnItem
        fields = [
            'id', 'invoice_item_id', 'quantity',
            'unit_price', 'sgst_percentage', 'cgst_percentage',
            'total', 'sgst', 'cgst', 'sub_total',
            'product_name'
        ]
        read_only_fields = [
            'unit_price', 'sgst_percentage', 'cgst_percentage',
            'total', 'sgst', 'cgst', 'sub_total'
        ]

    def validate(self, data):
        invoice_item = data.get('invoice_item') or getattr(self.instance, "invoice_item", None)
        quantity = data.get('quantity', getattr(self.instance, "quantity", None))

        if not invoice_item:
            raise serializers.ValidationError("Invoice item is required")
        if quantity is None:
            raise serializers.ValidationError("Quantity is required")

        if quantity <= 0:
            raise serializers.ValidationError("Quantity must be greater than zero")

        #  HANDLE UPDATE CASE
        old_quantity = 0
        if self.instance and self.instance.invoice_item_id == invoice_item.id:
            old_quantity = self.instance.quantity

        available = invoice_item.available_quantity + old_quantity

        if quantity > available:
            raise serializers.ValidationError(
                f"Only {available} available for return"
            )

        return data

class SalesReturnSerializer(serializers.ModelSerializer):
    items = SalesReturnItemSerializer(many=True)
    client_name = serializers.CharField(source='client.first_name', read_only=True)

    class Meta:
        model = SalesReturnModel
        fields = [
            'id', 'sales_return_number', 'return_date',
            'client', 'client_name',
            'invoice',
            'reason', 'grand_total', 'status',
            'created_at', 'items', 'termsandconditions'
        ]
        read_only_fields = ['grand_total', 'created_at']

    #  validate items exist
    def validate_items(self, value):
        if not value:
            raise serializers.ValidationError("At least one return item is required")
        return value

    #  MAIN VALIDATION
    def validate(self, data):
        invoice = data.get('invoice') or getattr(self.instance, 'invoice', None)
        client = data.get('client') or getattr(self.instance, 'client', None)
        items_data = self.initial_data.get('items', [])

        #  invoice required
        if not invoice:
            raise serializers.ValidationError("Invoice is required")

        #  client vs invoice check
        if client and invoice.client != client:
            raise serializers.ValidationError(
                "Invoice does not belong to this client"
            )

        #  duplicate check (new/explicit targets only)
        invoice_item_ids = [
            item.get('invoice_item_id')
            for item in items_data
            if item.get('invoice_item_id') is not None
        ]
        if len(invoice_item_ids) != len(set(invoice_item_ids)):
            raise serializers.ValidationError("Duplicate invoice items not allowed")

        existing_item_map = {}
        if self.instance:
            existing_item_map = dict(
                self.instance.items.values_list('id', 'invoice_item_id')
            )

        #  validate each item belongs to invoice
        for item in items_data:
            invoice_item_id = item.get('invoice_item_id')
            raw_item_id = item.get('id')
            item_id = None

            if raw_item_id is not None:
                try:
                    item_id = int(raw_item_id)
                except (TypeError, ValueError):
                    raise serializers.ValidationError(f"Invalid item id: {raw_item_id}")

            if invoice_item_id is None and item_id in existing_item_map:
                invoice_item_id = existing_item_map[item_id]

            if invoice_item_id is None:
                raise serializers.ValidationError("invoice_item_id is required for new items")

            try:
                invoice_item = InvoiceItem.objects.get(id=invoice_item_id)
            except InvoiceItem.DoesNotExist:
                raise serializers.ValidationError(
                    f"Invoice item {invoice_item_id} not found"
                )

            if invoice_item.invoice.id != invoice.id:
                raise serializers.ValidationError(
                    f"Invoice item {invoice_item_id} does not belong to selected invoice"
                )

        return data

    # ✅ CREATE
    def create(self, validated_data):
        items_data = validated_data.pop('items')

        with transaction.atomic():
            sales_return = SalesReturnModel.objects.create(**validated_data)

            for item_data in items_data:
                item_data.pop('id', None)
                SalesReturnItem.objects.create(
                    sales_return=sales_return,
                    **item_data
                )

        return sales_return

    # ✅ UPDATE (FIXED PATCH LOGIC)
    def update(self, instance, validated_data):
        items_data = validated_data.pop('items', None)

        with transaction.atomic():

            #  If invoice changed → delete old items
            if 'invoice' in validated_data and validated_data['invoice'] != instance.invoice:
                for existing_item in list(instance.items.all()):
                    existing_item.delete()

            #  update header fields
            for attr, value in validated_data.items():
                setattr(instance, attr, value)
            instance.save()

            if items_data is not None:
                existing_items = {item.id: item for item in instance.items.all()}

                for item_data in items_data:
                    item_id = item_data.get('id', None)

                    if item_id and item_id in existing_items:
                        item = existing_items.pop(item_id)

                        #  safe update only allowed fields
                        if 'invoice_item' in item_data:
                            item.invoice_item = item_data['invoice_item']
                        if 'quantity' in item_data:
                            item.quantity = item_data['quantity']

                        item.save()

                    else:
                        item_data.pop('id', None)
                        SalesReturnItem.objects.create(
                            sales_return=instance,
                            **item_data
                        )

                #  delete removed items
                for remaining_item in existing_items.values():
                    remaining_item.delete()

        return instance

class SalesReturnListSerializer(serializers.ModelSerializer):
    client_firstname = serializers.CharField(source='client.first_name', read_only=True)
    client_lastname = serializers.CharField(source='client.last_name', read_only=True)
    invoice_number = serializers.CharField(source='invoice.invoice_number', read_only=True)
    total_items = serializers.SerializerMethodField()

    class Meta:
        model = SalesReturnModel
        fields = [
            'id', 'sales_return_number', 'return_date', 'client_firstname', 
            'client_lastname', 'invoice_number',
            'reason', 'grand_total', 'status', 'created_at', 'total_items'
        ]
    
    def get_total_items(self, obj):
        return obj.items.count() if obj.items else 0
    
class SalesReturnItemDisplaySerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(
        source='invoice_item.product.name',
        read_only=True
    )

    class Meta:
        model = SalesReturnItem
        fields = [
            'id',
            'invoice_item',
            'product_name',
            'quantity',
            'unit_price',
            'sgst_percentage',
            'cgst_percentage',
            'total',
            'sgst',
            'cgst',
            'sub_total'
        ]

class SalesReturnDetailDisplaySerializer(serializers.ModelSerializer):
    items = SalesReturnItemDisplaySerializer(many=True, read_only=True)
    client_firstname = serializers.CharField(source='client.first_name', read_only=True)
    client_lastname = serializers.CharField(source='client.last_name', read_only=True)
    invoice_number = serializers.CharField(source='invoice.invoice_number', read_only=True)

    termsandconditions_title = serializers.CharField(source='termsandconditions.title', read_only=True)
    termsandconditions_points = serializers.SerializerMethodField()

    class Meta:
        model = SalesReturnModel
        fields = '__all__'

    def get_termsandconditions_points(self, obj):
        terms = getattr(obj, 'termsandconditions', None)
        if terms:
            points = TermsAndConditionsPoint.objects.filter(
                terms_and_conditions=terms
            )
            return [
                {"id": p.id, "point": p.point}
                for p in points
            ]
        return []

class SalesReturnPrintSerializer(serializers.ModelSerializer):
    items = SalesReturnItemDisplaySerializer(many=True, read_only=True)
    client = CustomerSerializer(read_only=True)

    invoice_number = serializers.CharField(
        source='invoice.invoice_number',
        read_only=True
    )

    termsandconditions_title = serializers.CharField(
        source='termsandconditions.title',
        read_only=True
    )
    termsandconditions_points = serializers.SerializerMethodField()

    subtotal = serializers.SerializerMethodField()
    total = serializers.SerializerMethodField()
    grand_total_display = serializers.SerializerMethodField()
    salesperson = serializers.SerializerMethodField()

    class Meta:
        model = SalesReturnModel
        fields = [
            'id', 'sales_return_number', 'return_date',
            'client', 'invoice', 'invoice_number',
            'reason', 'grand_total', 'grand_total_display',
            'subtotal', 'total',
            'items',
            'termsandconditions', 'termsandconditions_title', 'termsandconditions_points',
            'salesperson',
            'created_at'
        ]

    def _get_items(self, obj):
        return obj.items.all()

    def get_subtotal(self, obj):
        subtotal = sum(item.sub_total for item in self._get_items(obj))
        return "{:,.2f}".format(subtotal)

    def get_total(self, obj):
        total = sum(item.total for item in self._get_items(obj))
        return "{:,.2f}".format(total)

    def get_grand_total_display(self, obj):
        return "{:,.2f}".format(obj.grand_total)

    def get_salesperson(self, obj):
        if obj.client and obj.client.salesperson:
            return SalesPersonSerializer(obj.client.salesperson).data
        return None

    def get_termsandconditions_points(self, obj):
        terms = getattr(obj, 'termsandconditions', None)
        if terms:
            points = TermsAndConditionsPoint.objects.filter(
                terms_and_conditions=terms
            )
            return PrintTermsAndConditionsSerializer(points, many=True).data
        return []
    
        
class CountrySerializer(serializers.ModelSerializer):
    class Meta:
        model = Country
        fields = ['name', 'flag']
        
class StateSerializer(serializers.ModelSerializer):
    country = serializers.CharField(source='country.name')
    class Meta:
        model = Country
        fields = ['name', 'country']
        
                
class CustomerSerializer(serializers.ModelSerializer):
    salesperson_id = serializers.PrimaryKeyRelatedField(
        queryset=SalesPerson.objects.all(),
        source='salesperson'
    )
    salesperson_name = serializers.SerializerMethodField()
    class Meta:
        model = Customer
        fields = [
            'id', 'customer_type', 'module_type', 'lead',  'first_name', 'last_name',
            'salesperson_id', 'salesperson_name',
            'country', 'state', 'company_name', 'address',
            'email', 'gst_number', 'phone', 'mobile',"customer_number"
        ]
    def get_salesperson_name(self, obj):
        if obj.salesperson:
            return f"{obj.salesperson.first_name} {obj.salesperson.last_name}".strip()
        return None    

class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = ['id', 'name', 'description']

class UnitSerializer(serializers.ModelSerializer):
    class Meta:
        model = Unit
        fields = '__all__'  # Include all fields in the serializer  


class BankAccountSerializer(serializers.ModelSerializer):
    class Meta:
        model = BankAccount
        fields = '__all__'                      
        
class QuotationItemUpdateSerializer(serializers.ModelSerializer):
    """
    Serializer for updating only quantity and unit_price of a QuotationItem
    """
    class Meta:
        model = QuotationItem
        fields = ['quantity', 'unit_price', 'sgst_percentage', 'cgst_percentage']
        
    def validate(self, data):
        """
        Validate that quantity is greater than zero if provided
        """
        if 'quantity' in data and data['quantity'] <= 0:
            raise serializers.ValidationError("Quantity must be greater than zero")
        
        if 'unit_price' in data and data['unit_price'] < 0:
            raise serializers.ValidationError("Unit price cannot be negative")
            
        return data        
    
class ProductSerializer(serializers.ModelSerializer):
    # Input fields
    unit = serializers.CharField(write_only=True)
    category = serializers.CharField(write_only=True)
    
    # Output fields
    unit_id = serializers.IntegerField(source='unit.id', read_only=True)
    unit_name = serializers.CharField(source='unit.name', read_only=True)

    category_id = serializers.IntegerField(source='category.id', read_only=True)
    category_name = serializers.CharField(source='category.name', read_only=True)

    sgst = serializers.SerializerMethodField()
    cgst = serializers.SerializerMethodField()
    total_tax_percentage = serializers.IntegerField(source='tax_setting.rate', read_only=True)

    code = serializers.CharField(required=True)
    is_active = serializers.BooleanField(required=True)

    class Meta:
        model = Product
        fields = "__all__"
        read_only_fields = ['sgst', 'cgst', 'unit_id', 'unit_name', 'category_id', 'category_name', 'total_tax_percentage']


    def get_sgst(self, obj):
        if not obj.tax_setting:
            return 0
        return obj.tax_setting.rate / 2

    def get_cgst(self, obj):
        if not obj.tax_setting:
            return 0
        return obj.tax_setting.rate / 2

    def validate_unit(self, value):
        try:
            if str(value).isdigit():
                return Unit.objects.get(id=value)
            return Unit.objects.get(name=value)
        except Unit.DoesNotExist:
            raise serializers.ValidationError(f"Unit '{value}' does not exist.")

    def validate_code(self, value):
        qs = Product.objects.filter(code=value)
        if self.instance is not None:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError(f"Product code '{value}' already exists.")
        return value
    def validate_category(self, value):
        try:
            if value.isdigit():
                return Category.objects.get(id=value)
            else:
                return Category.objects.get(name=value)
        except Category.DoesNotExist:
            raise serializers.ValidationError(f"Category '{value}' does not exist.")

    def create(self, validated_data):
        unit_instance = validated_data.pop('unit')
        category_instance = validated_data.pop('category')

        validated_data['unit'] = unit_instance
        validated_data['category'] = category_instance

        return Product.objects.create(**validated_data)

class TermsAndConditionsSerializer(serializers.ModelSerializer):
    class Meta:
        model = TermsAndConditions
        fields = ['id', 'title', 'created_at']

class TermsAndConditionsPointSerializer(serializers.ModelSerializer):
    terms_and_conditions_title = serializers.CharField(source='terms_and_conditions.title', read_only=True)
    class Meta:
        model = TermsAndConditionsPoint
        fields = ['id', 'terms_and_conditions', 'terms_and_conditions_title', 'point', 'created_at']




# class PurchaseOrderSerializer(serializers.ModelSerializer):
#     class Meta:
#         model = PurchaseOrder
#         fields = ['id', 'supplier', 'purchase_order_number', 'purchase_order_date', 'contact_person_name', 'contact_person_number', 'quotation_number', 'remark', 'terms_and_conditions']



# class PurchaseOrderItemSerializer(serializers.ModelSerializer):
#     class Meta:
#         model = PurchaseOrderItem
#         fields = ['id', 'purchase_order', 'product', 'quantity', 'unit_price', 'total', 'sgst_percentage', 'cgst_percentage', 'sub_total']




def _supplier_display_name(supplier):
    if not supplier:
        return None
    if supplier.supplier_type == "Business" and (supplier.company_name or "").strip():
        return supplier.company_name.strip()
    full_name = f"{supplier.first_name or ''} {supplier.last_name or ''}".strip()
    return full_name or (supplier.company_name or "").strip() or supplier.supplier_number


def _prepare_purchase_item_data(item_data, existing_item=None):
    prepared = dict(item_data)
    qty_val = prepared.get("quantity", existing_item.quantity if existing_item else 0)
    unit_price_val = prepared.get("unit_price", existing_item.unit_price if existing_item else 0)
    sgst_val = prepared.get("sgst_percentage", existing_item.sgst_percentage if existing_item else 0)
    cgst_val = prepared.get("cgst_percentage", existing_item.cgst_percentage if existing_item else 0)

    qty = Decimal(str(qty_val or 0))
    unit_price = Decimal(str(unit_price_val or 0))
    sgst_pct = Decimal(str(sgst_val or 0))
    cgst_pct = Decimal(str(cgst_val or 0))

    raw_total = prepared.get("total")
    if raw_total is None or Decimal(str(raw_total)) == Decimal("0"):
        calc_total = (qty * unit_price).quantize(Decimal("0.01"))
        prepared["total"] = calc_total
    else:
        calc_total = Decimal(str(raw_total))

    raw_sub_total = prepared.get("sub_total")
    if raw_sub_total is None or Decimal(str(raw_sub_total)) == Decimal("0"):
        sgst_amt = calc_total * sgst_pct / Decimal("100")
        cgst_amt = calc_total * cgst_pct / Decimal("100")
        prepared["sub_total"] = (calc_total + sgst_amt + cgst_amt).quantize(Decimal("0.01"))

    return prepared


class PurchaseOrderListSerializer(serializers.ModelSerializer):
    supplier_name = serializers.SerializerMethodField()
    total_items = serializers.SerializerMethodField()

    class Meta:
        model = PurchaseOrder
        fields = [
            'id', 'purchase_order_date', 'expected_delivery_date', 'purchase_order_number',
            'supplier_name', 'status', 'total_items', 'contact_person_number', 'grand_total',
        ]

    def get_supplier_name(self, obj):
        return _supplier_display_name(obj.supplier)

    def get_total_items(self, obj):
        total_items = obj.items.count()
        return total_items if total_items else 0


class PurchaseOrderItemSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(required=False)
    product_name = serializers.CharField(source='product.name', read_only=True)
    product_description = serializers.CharField(source='product.product_description', read_only=True)

    class Meta:
        model = PurchaseOrderItem
        fields = [
            'id', 'product', 'product_name', 'product_description', 'quantity', 'unit_price', 'total',
            'sgst_percentage', 'cgst_percentage', 'sub_total'
        ]

    def validate(self, data):
        """
        Validate that unit_price and quantities are positive numbers
        """
        if 'unit_price' in data and data['unit_price'] < 0:
            raise serializers.ValidationError("Unit price cannot be negative")
        if 'quantity' in data and data['quantity'] <= 0:
            raise serializers.ValidationError("Quantity must be positive")
        return data


class PurchaseOrderSerializer(serializers.ModelSerializer):
    supplier_id = serializers.IntegerField(source='supplier.id', read_only=True)
    supplier_name = serializers.SerializerMethodField()
    items = PurchaseOrderItemSerializer(many=True, required=False)
    supplier_details = SupplierSerializer(source='supplier', read_only=True)
    terms_and_conditions_id = serializers.IntegerField(source='terms_and_conditions.id', read_only=True)
    terms_and_conditions_title = serializers.CharField(source='terms_and_conditions.title', read_only=True)
    termsandconditions = serializers.SerializerMethodField()

    class Meta:
        model = PurchaseOrder
        fields = [
            'id', 'supplier', 'supplier_id', 'supplier_name', 'purchase_order_number',
            'purchase_order_date', 'expected_delivery_date', 'status',
            'contact_person_name', 'contact_person_number', 'quotation_number',
            'grand_total', 'remark', 'terms_and_conditions', 'terms_and_conditions_id',
            'terms_and_conditions_title', 'termsandconditions', 'items', 'supplier_details'
        ]
        read_only_fields = ['supplier_name', 'termsandconditions']
        extra_kwargs = {
            'supplier': {'write_only': True},
            'terms_and_conditions': {'write_only': True},
        }

    def get_supplier_name(self, obj):
        return _supplier_display_name(obj.supplier)

    def create(self, validated_data):
        with transaction.atomic():
            grand_total_explicit = (
                "grand_total" in validated_data
                and (validated_data.get("grand_total") or Decimal("0")) > 0
            )
            items_data = validated_data.pop('items', [])
            purchase_order = PurchaseOrder.objects.create(**validated_data)

            for item_data in items_data:
                clean_item = _prepare_purchase_item_data(item_data)
                clean_item.pop('id', None)
                PurchaseOrderItem.objects.create(purchase_order=purchase_order, **clean_item)

            if items_data and not grand_total_explicit:
                purchase_order.grand_total = sum(
                    (item.sub_total for item in purchase_order.items.all()),
                    Decimal("0.00"),
                )
                purchase_order.save(update_fields=["grand_total"])

            return purchase_order

    def update(self, instance, validated_data):
        with transaction.atomic():
            grand_total_explicit = "grand_total" in validated_data
            items_data = validated_data.pop('items', None)

            for attr, value in validated_data.items():
                setattr(instance, attr, value)
            instance.save()

            if items_data is not None:
                existing_items = {item.id: item for item in instance.items.all()}
                updated_item_ids = set()

                for item_data in items_data:
                    clean_item = dict(item_data)
                    item_id = clean_item.pop('id', None)
                    if item_id and item_id in existing_items:
                        item = existing_items[item_id]
                        prepared = _prepare_purchase_item_data(clean_item, existing_item=item)
                        for attr, value in prepared.items():
                            setattr(item, attr, value)
                        item.save()
                        updated_item_ids.add(item_id)
                    else:
                        prepared = _prepare_purchase_item_data(clean_item)
                        created = PurchaseOrderItem.objects.create(purchase_order=instance, **prepared)
                        updated_item_ids.add(created.id)

                items_to_delete = set(existing_items.keys()) - updated_item_ids
                if items_to_delete:
                    PurchaseOrderItem.objects.filter(id__in=items_to_delete).delete()

                if not grand_total_explicit or instance.grand_total == 0:
                    instance.grand_total = sum(
                        (item.sub_total for item in instance.items.all()),
                        Decimal("0.00"),
                    )
                    instance.save(update_fields=["grand_total"])

                instance.sync_receive_status()

            return instance

    def get_termsandconditions(self, obj):
        if obj.terms_and_conditions:
            points = obj.terms_and_conditions.termsandconditionspoint_set.all()  # Assuming the related_name is 'points'
            return TermsAndConditionsPointSerializer(points, many=True).data
        return []


class MaterialReceiveListSerializer(serializers.ModelSerializer):
    supplier_name = serializers.SerializerMethodField()
    purchase_order_number = serializers.CharField(
        source='purchase_order.purchase_order_number',
        read_only=True,
    )

    class Meta:
        model = MaterialReceive
        fields = [
            'id', 'received_date', 'material_receive_number', 'supplier_name',
            'purchase_order', 'purchase_order_number', 'grand_total', 'status',
        ]

    def get_supplier_name(self, obj):
        return _supplier_display_name(obj.supplier)


class MaterialReceiveItemSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(required=False)
    product_name = serializers.CharField(source='product.name', read_only=True)
    product_description = serializers.CharField(source='product.product_description', read_only=True)

    class Meta:
        model = MaterialReceiveItem
        fields = [
            'id', 'product', 'product_name', 'product_description', 'quantity', 'unit_price', 'total',
            'sgst_percentage', 'cgst_percentage', 'sub_total'
        ]

    def validate(self, data):
        if 'unit_price' in data and data['unit_price'] < 0:
            raise serializers.ValidationError("Unit price cannot be negative")
        if 'quantity' in data and data['quantity'] <= 0:
            raise serializers.ValidationError("Quantity must be positive")
        return data


class MaterialReceiveSerializer(serializers.ModelSerializer):
    supplier_name = serializers.SerializerMethodField()
    purchase_order_number = serializers.CharField(source='purchase_order.purchase_order_number', read_only=True)
    items = MaterialReceiveItemSerializer(many=True, required=False)

    class Meta:
        model = MaterialReceive
        fields = [
            'id', 'supplier', 'supplier_name', 'purchase_order', 'purchase_order_number',
            'material_receive_number', 'grand_total', 'received_date', 'remark', 'status', 'items'
        ]
        read_only_fields = ['supplier_name', 'purchase_order_number']

    def get_supplier_name(self, obj):
        return _supplier_display_name(obj.supplier)

    def create(self, validated_data):
        with transaction.atomic():
            grand_total_explicit = (
                "grand_total" in validated_data
                and (validated_data.get("grand_total") or Decimal("0")) > 0
            )
            items_data = validated_data.pop('items', [])
            material_receive = MaterialReceive.objects.create(**validated_data)

            qty_by_product = {}
            for item_data in items_data:
                clean_item = _prepare_purchase_item_data(item_data)
                clean_item.pop('id', None)
                item = MaterialReceiveItem.objects.create(
                    material_receive=material_receive, **clean_item
                )
                qty_by_product[item.product_id] = qty_by_product.get(item.product_id, 0) + item.quantity

            if items_data and not grand_total_explicit:
                material_receive.grand_total = sum(
                    (item.sub_total for item in material_receive.items.all()),
                    Decimal("0.00"),
                )
                material_receive.save(update_fields=["grand_total"])

            if material_receive.status != "rejected" and qty_by_product:
                products = {
                    p.id: p
                    for p in Product.objects.select_for_update().filter(id__in=qty_by_product.keys())
                }
                for pid, qty in sorted(qty_by_product.items()):
                    product = products.get(pid)
                    if product and qty:
                        product.stock += qty
                        product.save(update_fields=["stock"])

            material_receive.purchase_order.sync_receive_status()
            return material_receive

    def update(self, instance, validated_data):
        with transaction.atomic():
            grand_total_explicit = "grand_total" in validated_data
            items_data = validated_data.pop('items', None)

            old_status = instance.status
            old_po = instance.purchase_order
            old_qty_map = {}
            if old_status != "rejected":
                for existing_item in instance.items.all():
                    old_qty_map[existing_item.product_id] = (
                        old_qty_map.get(existing_item.product_id, 0) + existing_item.quantity
                    )

            for attr, value in validated_data.items():
                setattr(instance, attr, value)
            instance.save()

            if items_data is not None:
                existing_items = {item.id: item for item in instance.items.all()}
                kept_ids = set()

                for item_data in items_data:
                    clean_item = dict(item_data)
                    item_id = clean_item.pop('id', None)
                    if item_id and item_id in existing_items:
                        item = existing_items[item_id]
                        prepared = _prepare_purchase_item_data(clean_item, existing_item=item)
                        for attr, value in prepared.items():
                            setattr(item, attr, value)
                        item.save()
                        kept_ids.add(item_id)
                    else:
                        prepared = _prepare_purchase_item_data(clean_item)
                        created = MaterialReceiveItem.objects.create(
                            material_receive=instance, **prepared
                        )
                        kept_ids.add(created.id)

                delete_ids = set(existing_items.keys()) - kept_ids
                if delete_ids:
                    MaterialReceiveItem.objects.filter(id__in=delete_ids).delete()

                if not grand_total_explicit or instance.grand_total == 0:
                    instance.grand_total = sum(
                        (item.sub_total for item in instance.items.all()),
                        Decimal("0.00"),
                    )
                    instance.save(update_fields=["grand_total"])

            new_qty_map = {}
            if instance.status != "rejected":
                for current_item in instance.items.all():
                    new_qty_map[current_item.product_id] = (
                        new_qty_map.get(current_item.product_id, 0) + current_item.quantity
                    )

            all_pids = sorted(set(old_qty_map.keys()) | set(new_qty_map.keys()))
            if all_pids:
                products = {
                    p.id: p
                    for p in Product.objects.select_for_update().filter(id__in=all_pids)
                }
                deltas = {}
                for pid in all_pids:
                    delta = new_qty_map.get(pid, 0) - old_qty_map.get(pid, 0)
                    if delta == 0:
                        continue
                    product = products.get(pid)
                    if not product:
                        continue
                    if product.stock + delta < 0:
                        raise serializers.ValidationError({
                            "stock": f"Insufficient stock for '{product.name}' (available: {product.stock}, required reduction: {-delta})."
                        })
                    deltas[pid] = delta

                for pid, delta in deltas.items():
                    product = products[pid]
                    product.stock += delta
                    product.save(update_fields=["stock"])

            instance.purchase_order.sync_receive_status()
            if old_po.id != instance.purchase_order_id:
                old_po.sync_receive_status()

            return instance






class ContractPointSerializer(serializers.ModelSerializer):
    class Meta:
        model = ContractPoint
        fields = ['id', 'points', 'subtitle']


class ContractSectionSerializer(serializers.ModelSerializer):

    class Meta:
        model = ContractSection
        fields = ['id', 'title', 'contract']

class ContractSubtitleSerializer(serializers.ModelSerializer):
    class Meta:
        model = ContractSubtitle
        fields = ['id', 'title', 'section']

class ContractSerializer(serializers.ModelSerializer):

    class Meta:
        model = Contract
        fields = ['id', 'title', 'created_at']



class ContractSubtitleDetailSerializer(serializers.ModelSerializer):
    points = ContractPointSerializer(many=True, read_only=True)

    class Meta:
        model = ContractSubtitle
        fields = [
            'id',
            'title',
            'section',
            'points'
        ]
class ContractSectionDetailSerializer(serializers.ModelSerializer):
    subtitles = ContractSubtitleDetailSerializer(
        many=True,
        read_only=True
    )

    class Meta:
        model = ContractSection
        fields = [
            'id',
            'title',
            'contract',
            'subtitles'
        ]
class ContractDetailSerializer(serializers.ModelSerializer):
    sections = ContractSectionDetailSerializer(many=True, read_only=True)
    class Meta:
        model = Contract
        fields = ['id', 'title', 'created_at', 'sections']






# new invoice serializers

class InvoiceItemCreateSerializer(serializers.Serializer):
    product = serializers.IntegerField(required=False)
    quantity = serializers.DecimalField(max_digits=10, decimal_places=2)
    unit_price = serializers.DecimalField(max_digits=10, decimal_places=5)
    sgst_percentage = serializers.DecimalField(
        max_digits=5, decimal_places=2, required=False, default=0
    )
    cgst_percentage = serializers.DecimalField(
        max_digits=5, decimal_places=2, required=False, default=0
    )


class InvoiceCreateSerializer(serializers.Serializer):
    invoice_type = serializers.ChoiceField(choices=["client", "intern"])
    invoice_number = serializers.CharField()
    invoice_date = serializers.DateField()

    client = serializers.IntegerField(required=False)
    intern = serializers.IntegerField(required=False)
    course = serializers.IntegerField(required=False)

    # Intern-only fields
    fee_amount = serializers.DecimalField(
        max_digits=12, decimal_places=5, required=False
    )
    sgst_percentage = serializers.DecimalField(
        max_digits=5, decimal_places=2, required=False
    )
    cgst_percentage = serializers.DecimalField(
        max_digits=5, decimal_places=2, required=False
    )

    termsandconditions = serializers.IntegerField()
    remark = serializers.CharField(required=False, allow_blank=True)
    description = serializers.CharField(required=False, allow_blank=True)

    items = InvoiceItemCreateSerializer(many=True, required=False)

    def validate_invoice_number(self, value):
        from accounts.models import InvoiceModel
        if InvoiceModel.objects.filter(invoice_number=value).exists():
            raise serializers.ValidationError("This invoice number already exists. Please use a unique number.")
        return value

    def validate(self, data):
        if data["invoice_type"] == "client":
            if not data.get("items"):
                raise serializers.ValidationError(
                    "Client invoice requires items"
                )

        if data["invoice_type"] == "intern":
            if not data.get("fee_amount"):
                raise serializers.ValidationError(
                    "Intern invoice requires fee_amount"
                )
            if not data.get("intern") or not data.get("course"):
                raise serializers.ValidationError(
                    "Intern invoice requires intern and course"
                )
        return data


class InvoiceItemSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(
        source='product.name',
        read_only=True
    )

    product_description = serializers.CharField(
        source='product.product_description',
        read_only=True
    )
    code = serializers.CharField(
        source='product.code',
        read_only=True
    )


    class Meta:
        model = InvoiceItem
        fields = "__all__"


class InvoiceSerializer(serializers.ModelSerializer):
    items = InvoiceItemSerializer(many=True, read_only=True)
    pending_amount = serializers.SerializerMethodField()
    prepared_by = serializers.SerializerMethodField()
    gst_number = serializers.SerializerMethodField()
    center = serializers.SerializerMethodField()
    center_name = serializers.SerializerMethodField()

    class Meta:
        model = InvoiceModel
        fields = "__all__"

    def get_pending_amount(self, obj):
        receipt = ReceiptModel.objects.filter(invoice=obj).aggregate(
            total=Sum('cheque_amount')
        )
        total_received = receipt['total'] or 0
        return obj.invoice_grand_total - total_received

    def get_prepared_by(self, obj):
        request = self.context.get("request")
        if not request or not request.user.is_authenticated:
            return None
        user = request.user
        return f"{user.first_name} {user.last_name}".strip()

    def get_gst_number(self, obj):
        return obj.client.gst_number if obj.client else None

    def get_center(self, obj):
        center = get_intern_student_center(obj)
        return center.id if center else None

    def get_center_name(self, obj):
        center = get_intern_student_center(obj)
        return center.name if center else None


    


class InvoiceListSerializer(serializers.ModelSerializer):
    client_name = serializers.SerializerMethodField()
    intern_name = serializers.SerializerMethodField()
    client_number = serializers.CharField(source='client.customer_number', read_only=True)
    center = serializers.SerializerMethodField()
    center_name = serializers.SerializerMethodField()
    pending_amount = serializers.SerializerMethodField()
    effective_tax_rate = serializers.SerializerMethodField()
    tax_rate = serializers.SerializerMethodField()
    gst_number = serializers.SerializerMethodField()
    tax_amount = serializers.SerializerMethodField()
    total_amount_without_tax = serializers.SerializerMethodField() # total without tax
    class Meta:
        model = InvoiceModel
        fields = [
            "id",
            "invoice_type",
            "invoice_number",
            "invoice_date",
            "invoice_grand_total",
            "client_name",
            "client_number",
            "intern_name",
            "center",
            "center_name",
            "invoice_grand_total",
            "pending_amount",
            "effective_tax_rate",
            "tax_rate",
            "gst_number",
            "tax_amount",
            "total_amount_without_tax",
            "created_at",
        ]

    def get_client_name(self, obj):
        return f"{obj.client.first_name} {obj.client.last_name}" if obj.client else None

    def get_intern_name(self, obj):
        return f"{obj.intern.user.first_name} {obj.intern.user.last_name}" if obj.intern else None

    def get_center(self, obj):
        center = get_intern_student_center(obj)
        return center.id if center else None

    def get_center_name(self, obj):
        center = get_intern_student_center(obj)
        return center.name if center else None

    def get_pending_amount(self, obj):
        receipt = ReceiptModel.objects.filter(invoice=obj).aggregate(
            total=Sum('cheque_amount')
        )
        total_received = receipt['total'] or 0
        return round_decimal(obj.invoice_grand_total - total_received)

    def get_effective_tax_rate(self, obj):
        totals = obj.items.aggregate(
            net=Coalesce(Sum('total'), Decimal("0.00")),
            tax=Coalesce(
                Sum(
                    ExpressionWrapper(
                        F('sgst') + F('cgst'),
                        output_field=DecimalField(max_digits=12, decimal_places=2)
                    )
                ),
                Decimal("0.00")
            )
        )

        if totals['net'] > 0:
            return round_decimal((totals['tax'] / totals['net']) * Decimal("100.00"))

        return Decimal("0.00")
    

    def get_tax_rate(self, obj):
        totals = obj.items.aggregate(
            base=Coalesce(Sum('total'), Decimal("0.00")),
            tax=Coalesce(
                Sum(
                    ExpressionWrapper(
                        F('sgst') + F('cgst'),
                        output_field=DecimalField(max_digits=12, decimal_places=2)
                    )
                ),
                Decimal("0.00")
            )
        )

        if totals["base"] > 0:
            return round_decimal((totals["tax"] / totals["base"]) * Decimal("100"))

        return Decimal("0.00")
    
    def get_gst_number(self, obj):
        return obj.client.gst_number if obj.client else None

        
    def get_tax_amount(self, obj):
        tax = obj.items.aggregate(
            tax=Coalesce(
                Sum(
                    ExpressionWrapper(
                        F('sgst') + F('cgst'),
                        output_field=DecimalField(max_digits=12, decimal_places=2)
                    )
                ),
                Decimal("0.00")
            )
        )["tax"]

        return round_decimal(tax)

    
    def get_total_amount_without_tax(self, obj):
        total = obj.items.aggregate(
            net=Coalesce(Sum('total'), Decimal("0.00"))
        )["net"]
        return round_decimal(total)
    
class InvoiceItemListSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(source='product.name', read_only=True)
    available_quantity = serializers.SerializerMethodField()

    class Meta:
        model = InvoiceItem
        fields = [
            'id',
            'product',
            'product_name',
            'quantity',
            'returned_quantity',
            'available_quantity',
            'unit_price',
            'sgst_percentage',
            'cgst_percentage',
            'total',
            'sub_total'
        ]

    def get_available_quantity(self, obj):
        return obj.available_quantity
    

class ReceiptCreateSerializer(serializers.Serializer):
    receipt_type = serializers.ChoiceField(choices=["client", "intern"])
    receipt_number = serializers.CharField()
    receipt_date = serializers.DateField()

    # Client specific
    client = serializers.IntegerField(required=False)
    
    # Intern specific
    intern = serializers.IntegerField(required=False)
    course = serializers.IntegerField(required=False)

    invoice = serializers.IntegerField(required=False)
    
    cheque_amount = serializers.DecimalField(max_digits=12, decimal_places=2, required=False)
    tax_rate = serializers.DecimalField(max_digits=10, decimal_places=6, required=False)
    
    remark = serializers.CharField(required=False, allow_blank=True)
    description = serializers.CharField(required=False, allow_blank=True)
    cheque_number = serializers.CharField(required=False, allow_blank=True)
    bank_name = serializers.CharField(required=False, allow_blank=True)
    prepared_by = serializers.CharField(required=False, allow_blank=True)
    recived_by = serializers.CharField(required=False, allow_blank=True)
    
    # Accounting
    debit_id = serializers.IntegerField(required=True)
    credit_id = serializers.IntegerField(required=True)

    def validate_receipt_number(self, value):
        if ReceiptModel.objects.filter(receipt_number=value).exists():
            raise serializers.ValidationError("This receipt number already exists. Please use a unique number.")
        return value

    def validate_tax_rate(self, value):
        if value is not None:
            # Round to 2 decimal places using ROUND_HALF_UP
            from decimal import ROUND_HALF_UP
            return value.quantize(Decimal("0.00"), rounding=ROUND_HALF_UP)
        return value

    def validate(self, data):
        data['cheque_amount'] = data.get('cheque_amount', 0) 
        # validate client vs intern
        if data["receipt_type"] == "client":
            if not data.get("client"):
                raise serializers.ValidationError("Client receipt requires client")
        
        if data["receipt_type"] == "intern":
            if not data.get("intern") or not data.get("course"):
                 raise serializers.ValidationError("Intern receipt requires intern and course")

        return data
    
