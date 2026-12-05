from rest_framework import serializers
from django.contrib.auth import authenticate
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
from internship.models import StudentCourseEnrollment
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from django.utils import timezone
from datetime import datetime
from attendance.models import DailyAttendance, AttendanceSession

from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from django.utils import timezone
from datetime import datetime, time as dt_time
from attendance.models import DailyAttendance, AttendanceSession
from django.db.models import Sum,Avg
from django.db.models.functions import Coalesce
from decimal import Decimal
from finance.utils import round_decimal
from .serializers import *
from .user import *

# Invoice Report
class InvoiceReportSerializer(serializers.ModelSerializer):

    client_name = serializers.SerializerMethodField()
    intern_name = serializers.SerializerMethodField()
    pending_amount = serializers.SerializerMethodField()
    effective_tax_rate = serializers.SerializerMethodField()
    tax_rate = serializers.SerializerMethodField()
    tax_amount = serializers.SerializerMethodField()
    total_amount_without_tax = serializers.SerializerMethodField()
    center_name = serializers.SerializerMethodField()

    class Meta:
        model = InvoiceModel
        fields = [
            "id",
            "invoice_type",
            "invoice_number",
            "invoice_date",
            "invoice_grand_total",
            "client_name",
            "intern_name",
            "center_name",
            "pending_amount",
            "effective_tax_rate",
            "tax_rate",
            "tax_amount",
            "total_amount_without_tax",
            "created_at",
        ]

    def get_client_name(self, obj):
        if obj.client:
            return f"{obj.client.first_name} {obj.client.last_name}"
        return None

    def get_intern_name(self, obj):
        if obj.intern:
            return f"{obj.intern.user.first_name} {obj.intern.user.last_name}"
        return None

    def get_center_name(self, obj):
        center = get_intern_student_center(obj)
        return center.name if center else None

    def get_pending_amount(self, obj):
        receipt = ReceiptModel.objects.filter(invoice=obj).aggregate(
            total=Coalesce(Sum("cheque_amount"), Decimal("0.00"))
        )
        total_received = receipt["total"]
        return round_decimal(obj.invoice_grand_total - total_received)

    def get_tax_amount(self, obj):
        return round_decimal(obj.total_tax)

    def get_total_amount_without_tax(self, obj):
        return round_decimal(obj.total_without_tax)

    def get_tax_rate(self, obj):
        if obj.total_without_tax > 0:
            return round_decimal(
                (obj.total_tax / obj.total_without_tax) * Decimal("100")
            )
        return Decimal("0.00")

    def get_effective_tax_rate(self, obj):
        if obj.total_without_tax > 0:
            return round_decimal(
                (obj.total_tax / obj.total_without_tax) * Decimal("100")
            )
        return Decimal("0.00")
    
# Purchase Order Report
class PurchaseOrderReportSerializer(serializers.ModelSerializer):
    supplier_name = serializers.SerializerMethodField()
    terms_and_conditions_id = serializers.IntegerField(source='terms_and_conditions.id', read_only=True)
    terms_and_conditions_title = serializers.CharField(source='terms_and_conditions.title', read_only=True)
    termsandconditions = serializers.SerializerMethodField()

    class Meta:
        model = PurchaseOrder
        fields = [
            "id",
            "supplier_name",
            "supplier",
            "purchase_order_number",
            "purchase_order_date",
            "expected_delivery_date",
            "status",
            "contact_person_name",
            "contact_person_number",
            "quotation_number",
            "grand_total",
            "remark",
            "terms_and_conditions_id",
            "terms_and_conditions_title",
            "termsandconditions"
        ]

    def get_supplier_name(self, obj):
        if not obj.supplier:
            return None
        if obj.supplier.supplier_type == "Business" and (obj.supplier.company_name or "").strip():
            return obj.supplier.company_name.strip()
        full_name = f"{obj.supplier.first_name or ''} {obj.supplier.last_name or ''}".strip()
        return full_name or (obj.supplier.company_name or "").strip() or obj.supplier.supplier_number
    
    def get_termsandconditions(self, obj):
        if obj.terms_and_conditions:
            points = obj.terms_and_conditions.termsandconditionspoint_set.all()  # Assuming the related_name is 'points'
            return TermsAndConditionsPointSerializer(points, many=True).data
        return []
    
    
# Material Receive Report

class MaterialReceiveReportSerializer(serializers.ModelSerializer):
    supplier_name = serializers.SerializerMethodField()
    purchase_order_number = serializers.CharField(
        source='purchase_order.purchase_order_number',
        read_only=True
    )
    items = MaterialReceiveItemSerializer(many=True, read_only=True)

    class Meta:
        model = MaterialReceive
        fields = [
            'id',
            'material_receive_number',
            'received_date',
            'status',
            'supplier',
            'supplier_name',
            'purchase_order',
            'purchase_order_number',
            'grand_total',
            'remark',
            'items'
        ]

    def get_supplier_name(self, obj):
        if not obj.supplier:
            return None
        if obj.supplier.supplier_type == "Business" and (obj.supplier.company_name or "").strip():
            return obj.supplier.company_name.strip()
        full_name = f"{obj.supplier.first_name or ''} {obj.supplier.last_name or ''}".strip()
        return full_name or (obj.supplier.company_name or "").strip() or obj.supplier.supplier_number

class PurchaseSummaryReportSerializer(serializers.Serializer):
    month = serializers.CharField()
    total_orders = serializers.IntegerField()
    total_suppliers = serializers.IntegerField()
    total_amount = serializers.DecimalField(max_digits=12, decimal_places=2)
    avg_order_value = serializers.DecimalField(max_digits=12, decimal_places=2)

class SalesSummaryReportSerializer(serializers.Serializer):
    period = serializers.CharField()
    total_sales = serializers.DecimalField(max_digits=12, decimal_places=2)
    total_orders = serializers.IntegerField()
    avg_order_value = serializers.DecimalField(max_digits=12, decimal_places=2)
    total_returns = serializers.DecimalField(max_digits=12, decimal_places=2)
    net_sales = serializers.DecimalField(max_digits=12, decimal_places=2)


class SalesSummaryYtdSerializer(serializers.Serializer):
    total_sales_ytd = serializers.DecimalField(max_digits=12, decimal_places=2)
    total_returns_ytd = serializers.DecimalField(max_digits=12, decimal_places=2)
    net_sales_ytd = serializers.DecimalField(max_digits=12, decimal_places=2)


class EmployeeReportSerializer(serializers.ModelSerializer):
    job_detail = JobDetailSerializer(read_only=True)
    # documents = StaffDocumentSerializer(many=True, read_only=True)
    name = serializers.SerializerMethodField()
    gender  = serializers.CharField(source='user.gender', read_only=True)
    


    class Meta:
        model = StaffProfile
        fields =[
            'id',
            'name',
            'phone_number',
            'qualification',
            'staff_email',
            'profile_image',
            'gender',
            'date_of_birth',
            'address',
            'job_detail',
            # 'documents'
        ]

    def get_name(self, obj):
        return f"{obj.user.first_name} {obj.user.last_name}"
    

class DepartmentReportSerializer(serializers.ModelSerializer):
    employee_count = serializers.IntegerField(read_only=True)
    full_day = serializers.IntegerField(read_only=True)
    part_time = serializers.IntegerField(read_only=True)
    contract = serializers.IntegerField(read_only=True)
    internship = serializers.IntegerField(read_only=True)
    avg_salary = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)

    class Meta:
        model = Department
        fields = [
            'id',
            'name',
            'employee_count',
            'full_day',
            'part_time',
            'contract',
            'internship',
            'avg_salary',
        ]


# product reports
class ProductReportSerializer(serializers.ModelSerializer):
    product_id = serializers.CharField(source="id")
    product_name = serializers.CharField(source="name")
    category = serializers.CharField(source="category.name")
    unit = serializers.CharField(source="unit.name")
    unit_price = serializers.DecimalField(max_digits=10, decimal_places=2)
    stock = serializers.IntegerField()
    reorder_level = serializers.IntegerField()
    status = serializers.SerializerMethodField()

    class Meta:
        model = Product
        fields = [
            "product_id",
            "product_name",
            "category",
            "unit",
            "unit_price",
            "stock",
            "reorder_level",
            "status",
        ]

    def get_status(self, obj):
        if obj.stock <= 0:
            return "Out of Stock"
        elif obj.stock <= obj.reorder_level:
            return "Low Stock"
        else:
            return "In Stock"


# product category reports
class ProductCategoryReportSerializer(serializers.ModelSerializer):
    category = serializers.CharField(source="name")
    total_products = serializers.SerializerMethodField()
    total_stock_value = serializers.SerializerMethodField()
    avg_price = serializers.SerializerMethodField()
    top_product = serializers.SerializerMethodField()

    class Meta:
        model = Category
        fields = [
            "category",
            "total_products",
            "total_stock_value",
            "avg_price",
            "top_product",
        ]

    def get_products(self, obj):
        return Product.objects.filter(category=obj)

    def get_total_products(self, obj):
        return self.get_products(obj).count()

    def get_total_stock_value(self, obj):

        total = self.get_products(obj).aggregate(
            total_value=Sum(
                ExpressionWrapper(
                    F("stock") * F("unit_price"),
                    output_field=DecimalField()
                )
            )
        )["total_value"]
        return total or 0

    def get_avg_price(self, obj):
        avg = self.get_products(obj).aggregate(
            avg_price=Avg("unit_price")
        )["avg_price"]
        return round(avg, 2) if avg else 0

    def get_top_product(self, obj):
        top = (
            InvoiceItem.objects
            .filter(product__category=obj)
            .values("product__name")
            .annotate(total_sold=Sum("quantity"))
            .order_by("-total_sold")
            .first()
        )
        if top:
            return top["product__name"]
        return "-"


# stock movements reports
class StockMovementReportSerializer(serializers.Serializer):
    date = serializers.DateField()
    product = serializers.CharField()
    transaction_type = serializers.CharField()
    quantity = serializers.IntegerField()
    unit_price = serializers.DecimalField(max_digits=10, decimal_places=2)
    total_value = serializers.DecimalField(max_digits=12, decimal_places=2)
    stock_before = serializers.IntegerField()
    stock_after = serializers.IntegerField()


class ClientStatementReportSerializer(serializers.ModelSerializer):
    receipt_total_amount = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)
    balance = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)
    client_name = serializers.SerializerMethodField()
    client_id = serializers.SerializerMethodField()
    customer_number = serializers.SerializerMethodField()
    salesperson_id = serializers.CharField(source='client.salesperson.id', read_only=True)
    salesperson = serializers.SerializerMethodField()

    class Meta:
        model = InvoiceModel
        fields = [
            'id',
            'customer_number',
            'client_name',
            'client_id',
            'invoice_date',
            'invoice_number',
            'description',
            'invoice_grand_total',
            'receipt_total_amount',
            'balance',
            'salesperson_id',
            'salesperson'
        ]

    def get_client_name(self, obj):
        if obj.client:
            return f"{obj.client.first_name} {obj.client.last_name}"
        return None

    
    def get_client_id(self, obj):
        if obj.client:
            return obj.client.id
        return None
    
    
    def get_customer_number(self, obj):
        if obj.client:
            return obj.client.customer_number
        return None
    
    def get_salesperson(self, obj):
        if obj.client and obj.client.salesperson:
            return f"{obj.client.salesperson.first_name} {obj.client.salesperson.last_name}"
        return None
    
class InternStatementReportSerializer(serializers.ModelSerializer):
    # receipt_total_amount = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)
    # balance = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)
    receipt_total_amount = serializers.SerializerMethodField()
    balance = serializers.SerializerMethodField()
    intern_name = serializers.SerializerMethodField()
    intern_id = serializers.SerializerMethodField()
    student_id = serializers.SerializerMethodField()
    course_name = serializers.CharField(source='course.title', read_only=True)
    discount_amount = serializers.SerializerMethodField()
    discounted_fee = serializers.SerializerMethodField()
    pending_amount = serializers.SerializerMethodField()



    class Meta:
        model = InvoiceModel
        fields = [
            'id',
            'intern_name',
            'intern_id',
            'student_id',
            'invoice_date',
            'invoice_number',
            'description',
            'invoice_grand_total',
            'receipt_total_amount',
            'balance',
            'course_name',
            'discount_amount',
            'discounted_fee',
            'pending_amount'
        ]
    def get_enrollment(self, obj):
        intern = obj.intern

        if not intern or not hasattr(intern, "student_profile"):
            return None

        return StudentCourseEnrollment.objects.filter(
            student=intern.student_profile,
            course=obj.course
        ).first()
    

    def get_receipt_total_amount(self, obj):
        total = obj.receipt_total_amount or Decimal("0.00")
        return str(total.quantize(Decimal("0.00")))

    def get_balance(self, obj):

        enrollment = self.get_enrollment(obj)

        discounted_fee = Decimal(str(obj.invoice_grand_total))

        if enrollment:
            discounted_fee -= Decimal(str(enrollment.discount_amount or 0))

        paid = Decimal(str(obj.receipt_total_amount or 0))

        return str(
            (discounted_fee - paid).quantize(Decimal("0.00"))
        )
    def get_discount_amount(self, obj):
        enrollment = self.get_enrollment(obj)

        if not enrollment:
            return "0.00"

        return str(
            Decimal(str(enrollment.discount_amount)).quantize(
                Decimal("0.00")
            )
        )
    
    def get_discounted_fee(self, obj):
        enrollment = self.get_enrollment(obj)

        total = Decimal(str(obj.invoice_grand_total))

        if enrollment:
            total -= Decimal(str(enrollment.discount_amount or 0))

        return str(
            total.quantize(Decimal("0.00"))
        )
    
    def get_pending_amount(self, obj):
        enrollment = self.get_enrollment(obj)

        total = Decimal(str(obj.invoice_grand_total))

        if enrollment:
            total -= Decimal(str(enrollment.discount_amount or 0))

        paid = Decimal(str(obj.receipt_total_amount or 0))

        return str(
            (total - paid).quantize(Decimal("0.00"))
        )
    def get_intern_name(self, obj):
        intern = obj.intern
        if intern and intern.user:
            return f"{intern.user.first_name} {intern.user.last_name}"
        return None

    def get_intern_id(self, obj):
        return obj.intern.id if obj.intern else None

    def get_student_id(self, obj):
        intern = obj.intern
        if intern and hasattr(intern, 'student_profile'):
            return intern.student_profile.student_id
        return None


class ClientOutstandingSerializer(serializers.Serializer):

    client_id = serializers.IntegerField(source='client')
    client_name = serializers.SerializerMethodField()
    customer_number = serializers.CharField(source='client__customer_number', allow_null=True)

    salesperson = serializers.SerializerMethodField()
    salesperson_id = serializers.CharField(source='client__salesperson__id', allow_null=True)


    total_invoice_amount = serializers.DecimalField(source='total_invoice', max_digits=12, decimal_places=2)

    total_paid_amount = serializers.DecimalField(max_digits=12, decimal_places=2)
    total_return_amount = serializers.DecimalField(max_digits=12, decimal_places=2)
    total_pending_amount = serializers.DecimalField(max_digits=12, decimal_places=2)

    def get_client_name(self, obj):
        name = f"{obj.get('client__first_name') or ''} {obj.get('client__last_name') or ''}".strip()
        return name or obj.get('client__company_name')
    
    def get_salesperson(self, obj):
        name = f"{obj.get('client__salesperson__first_name') or ''} {obj.get('client__salesperson__last_name') or ''}".strip()
        return name or obj.get('client__salesperson__company_name')
    
    
