from rest_framework import viewsets,status, generics
from rest_framework.response import Response
from rest_framework.decorators import action
from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated
from accounts.services.pagination import paginate_response

from django.db.models import Q

from ..models import *
from ..serializers.ReportSerializer import *
from ..serializers.serializers import *
from accounts.permissions import HasModulePermission
from rest_framework.authtoken.models import Token 
from decimal import Decimal
from django.utils.dateparse import parse_date

from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from dateutil.relativedelta import relativedelta
from django.db.models import Sum, Count, Avg, OuterRef, Subquery, F, DecimalField, ExpressionWrapper
from django.db.models.functions import TruncMonth
from datetime import timedelta, datetime, date, time

from finance.models import *
from attendance.serializers import DailyAttendanceSerializer
from attendance.models import DailyAttendance



#------------
#  pagination class
#--------------
from rest_framework.pagination import PageNumberPagination
class Pagination(PageNumberPagination):
    page_size_query_param = 'page_size'

    def get_page_size(self, request):
        page_size = request.query_params.get('page_size')
        if page_size is None:
            return None 
        return int(page_size)
    

# Generate from_month, to_month_start, and to_month_end
def get_month_range(from_date, to_date):
    from_month = from_date.replace(day=1)

    to_month_start = to_date.replace(day=1)
    to_month_end = to_month_start + relativedelta(months=1) - timedelta(days=1)

    return from_month, to_month_start, to_month_end

# Generate a list of months between from_month and to_month
def generate_months(from_month, to_month_start):
    months = []
    current = to_month_start

    while current >= from_month:
        months.append(current)
        current -= relativedelta(months=1)

    return months



#sales report

class SalesReportSummaryView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):

        from_date = request.query_params.get('from_date')
        to_date = request.query_params.get('to_date')

        # DATE HANDLING
        try:
            if from_date and to_date:
                from_date_obj = datetime.strptime(from_date, "%Y-%m-%d").date()
                to_date_obj = datetime.strptime(to_date, "%Y-%m-%d").date()
            else:
                to_date_obj = date.today()
                from_date_obj = to_date_obj - timedelta(days=365)
        except ValueError:
            return Response({
                "Status": "0",
                "Message": "Invalid date format"
            }, status=status.HTTP_400_BAD_REQUEST)

        # MONTH RANGE
        from_month, to_month_start, to_month_end = get_month_range(from_date_obj, to_date_obj)

        # -------------------------
        # QUERYSETS
        # -------------------------
        invoice_qs = InvoiceModel.objects.filter(
            invoice_date__gte=from_month,
            invoice_date__lte=to_month_end
        )

        return_qs = SalesReturnModel.objects.filter(
            return_date__gte=from_month,
            return_date__lte=to_month_end
        )

        # -------------------------
        # GROUP BY MONTH
        # -------------------------
        sales_data = invoice_qs.annotate(
            month=TruncMonth('invoice_date')
        ).values('month').annotate(
            total_sales=Sum('invoice_grand_total'),
            total_orders=Count('id'),
            avg_order_value=Avg('invoice_grand_total')
        ).order_by('month')

        return_data = return_qs.annotate(
            month=TruncMonth('return_date')
        ).values('month').annotate(
            total_returns=Sum('grand_total')
        ).order_by('month')

        sales_dict = {
            item['month'].strftime("%Y-%m"): item
            for item in sales_data
        }

        return_dict = {
            item['month'].strftime("%Y-%m"): item['total_returns']
            for item in return_data
        }

        # -------------------------
        # MONTH LIST
        # -------------------------
        months_list = generate_months(from_month, to_month_start)

        # -------------------------
        # FINAL DATA
        # -------------------------
        final_data = []

        for month in months_list:
            key = month.strftime("%Y-%m")

            sales_info = sales_dict.get(key)

            total_sales = sales_info['total_sales'] if sales_info else 0
            total_orders = sales_info['total_orders'] if sales_info else 0
            avg_order_value = sales_info['avg_order_value'] if sales_info else 0
            total_returns = return_dict.get(key, 0)

            net_sales = (total_sales or 0) - (total_returns or 0)

            final_data.append({
                "period": month.strftime("%b %Y"),
                "total_sales": total_sales or Decimal("0.00"),
                "total_orders": total_orders or 0,
                "avg_order_value": round(avg_order_value or 0, 2),
                "total_returns": total_returns or 0,
                "net_sales": net_sales
            })

        # -------------------------
        # YTD SUMMARY (FIXED)
        # -------------------------
        year = to_date_obj.year

        start_of_year = date(year, 1, 1)
        today_date = date.today()

        total_sales_ytd = InvoiceModel.objects.filter(
            invoice_date__gte=start_of_year,
            invoice_date__lte=today_date
        ).aggregate(total=Sum('invoice_grand_total'))['total'] or 0

        total_returns_ytd = SalesReturnModel.objects.filter(
            return_date__gte=start_of_year,
            return_date__lte=today_date
        ).aggregate(total=Sum('grand_total'))['total'] or 0

        net_sales_ytd = total_sales_ytd - total_returns_ytd

        summary_data = {
                "total_sales_ytd": total_sales_ytd,
                "total_returns_ytd": total_returns_ytd,
                "net_sales_ytd": net_sales_ytd
            }

        monthly_serializer = SalesSummaryReportSerializer(final_data, many=True)
        summary_serializer = SalesSummaryYtdSerializer(summary_data)

        return Response({
            "Status": "1",
            "Message": "Success",
            "Data": monthly_serializer.data,
            "Summary": summary_serializer.data
        }, status=status.HTTP_200_OK)


class SalesReportByClientView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        client_id = request.GET.get('client', 'all')
        from_date_str = request.GET.get('from_date')
        to_date_str = request.GET.get('to_date')

        # DATE PARSE & VALIDATION
        from_date = parse_date(from_date_str) if from_date_str else None
        to_date = parse_date(to_date_str) if to_date_str else None

        if (from_date_str and not from_date) or (to_date_str and not to_date):
            return Response({
                'Status': '0',
                'Message': 'Invalid date format. Use YYYY-MM-DD.'
            }, status=status.HTTP_400_BAD_REQUEST)

        if from_date and to_date and from_date > to_date:
            return Response({
                'Status': '0',
                'Message': 'from_date must be before or equal to to_date.'
            }, status=status.HTTP_400_BAD_REQUEST)

        # CLIENT VALIDATION
        if client_id != 'all':
            try:
                client_id = int(client_id)
                if not Customer.objects.filter(id=client_id).exists():
                    raise ValueError
            except:
                return Response({
                    'Status': '0',
                    'Message': 'Invalid client ID.'
                }, status=status.HTTP_400_BAD_REQUEST)

        # BASE QUERY
        invoices = InvoiceModel.objects.filter(invoice_type='client')

        # OPTIONAL DATE FILTER
        if from_date:
            invoices = invoices.filter(invoice_date__gte=from_date)

        if to_date:
            invoices = invoices.filter(invoice_date__lte=to_date)

        # CLIENT FILTER
        if client_id != 'all':
            invoices = invoices.filter(client_id=client_id)

        # FETCH ITEMS
        invoice_items = InvoiceItem.objects.filter(
            invoice__in=invoices
        ).select_related(
            'invoice',
            'invoice__client',
            'invoice__sales_order',
            'product'
        )

        # RESPONSE DATA
        data = []

        for item in invoice_items:
            invoice = item.invoice
            client = invoice.client

            data.append({
                "invoice_id": invoice.id,
                "invoice_number": invoice.invoice_number,
                "invoice_date": invoice.invoice_date,
                "client_id": client.id if client else None,
                "client_name": f"{client.first_name} {client.last_name}" if client else None,
                "sales_order_id": invoice.sales_order.id if invoice.sales_order else None,
                "sales_order_number": invoice.sales_order.sales_order_number if invoice.sales_order else None,
                "product_id": item.product.id if item.product else None,
                "product_name": item.product.name if item.product else None,
                "quantity": item.quantity,
                "unit_price": item.unit_price,
                "sgst_percentage": item.sgst_percentage,
                "cgst_percentage": item.cgst_percentage,
                "sgst": item.sgst,
                "cgst": item.cgst,
                "sub_total": item.sub_total,
                "total": item.total,
            })

        # PAGINATION
        paginator = Pagination()
        result_page = paginator.paginate_queryset(data, request)

        if result_page is not None:
            return paginator.get_paginated_response(result_page)

        return Response({
            'Status': '1',
            'Message': 'Success',
            'Count': len(data),
            'Data': data
        }, status=status.HTTP_200_OK)

class SalesReportByItemsView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):

        from_date_str = request.GET.get('from_date')
        to_date_str = request.GET.get('to_date')
        item = request.GET.get('item', 'all')
        client = request.GET.get('client', 'all')

        # --------------------
        # DATE PARSE & VALIDATION (OPTIONAL)
        # --------------------
        from_date = parse_date(from_date_str) if from_date_str else None
        to_date = parse_date(to_date_str) if to_date_str else None

        if (from_date_str and not from_date) or (to_date_str and not to_date):
            return Response({
                'Status': '0',
                'Message': 'Invalid date format. Use YYYY-MM-DD.'
            }, status=400)

        if from_date and to_date and from_date > to_date:
            return Response({
                'Status': '0',
                'Message': 'Invalid date range.'
            }, status=400)

        # --------------------
        # CLIENT VALIDATION
        # --------------------
        if client not in ['all', None, '', 'null', 'undefined']:
            try:
                client = int(client)
                if not Customer.objects.filter(id=client).exists():
                    raise ValueError
            except:
                return Response({
                    'Status': '0',
                    'Message': 'Invalid client ID.'
                }, status=400)

        # --------------------
        # ITEM VALIDATION
        # --------------------
        if item not in ['all', None, '', 'null', 'undefined']:
            try:
                item = int(item)
                if not Product.objects.filter(id=item).exists():
                    raise ValueError
            except:
                return Response({
                    'Status': '0',
                    'Message': 'Invalid item ID.'
                }, status=400)

        # --------------------
        # BASE INVOICE QUERY
        # --------------------
        invoices = InvoiceModel.objects.filter(invoice_type='client')

        # --------------------
        # OPTIONAL DATE FILTER
        # --------------------
        if from_date:
            invoices = invoices.filter(invoice_date__gte=from_date)

        if to_date:
            invoices = invoices.filter(invoice_date__lte=to_date)

        # --------------------
        # CLIENT FILTER
        # --------------------
        if client != 'all':
            invoices = invoices.filter(client_id=client)

        # --------------------
        # FETCH ITEMS
        # --------------------
        invoice_items = InvoiceItem.objects.filter(
            invoice__in=invoices
        ).select_related(
            'invoice',
            'invoice__client',
            'invoice__sales_order',
            'product'
        )

        # --------------------
        # ITEM FILTER
        # --------------------
        if item != 'all':
            invoice_items = invoice_items.filter(product_id=item)

        # --------------------
        # RESPONSE DATA
        # --------------------
        data = []

        for i in invoice_items:
            inv = i.invoice
            c = inv.client
            p = i.product

            data.append({
                "invoice_number": inv.invoice_number,
                "invoice_date": inv.invoice_date,
                "client_name": f"{c.first_name} {c.last_name}" if c else None,
                "product_name": p.name if p else None,
                "quantity": i.quantity,
                "unit_price": i.unit_price,
                "sgst": i.sgst,
                "cgst": i.cgst,
                "sub_total": i.sub_total,
                "total": i.total,
            })

        # --------------------
        # PAGINATION
        # --------------------
        paginator = Pagination()
        result_page = paginator.paginate_queryset(data, request)

        if result_page is not None:
            return paginator.get_paginated_response(result_page)

        return Response({
            'Status': '1',
            'Message': 'Success',
            'Count': len(data),
            'Data': data
        })

class SalesReportBySalespersonView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):

        from_date_str = request.GET.get('from_date')
        to_date_str = request.GET.get('to_date')
        salesperson = request.GET.get('salesperson', 'all')
        item = request.GET.get('item', 'all')

        # --------------------
        # DATE PARSE & VALIDATION (OPTIONAL)
        # --------------------
        from_date = parse_date(from_date_str) if from_date_str else None
        to_date = parse_date(to_date_str) if to_date_str else None

        if (from_date_str and not from_date) or (to_date_str and not to_date):
            return Response({
                'Status': '0',
                'Message': 'Invalid date format. Use YYYY-MM-DD.'
            }, status=400)

        if from_date and to_date and from_date > to_date:
            return Response({
                'Status': '0',
                'Message': 'Invalid date range.'
            }, status=400)

        # --------------------
        # SALESPERSON VALIDATION
        # --------------------
        if salesperson not in ['all', None, '', 'null', 'undefined']:
            try:
                salesperson = int(salesperson)
                if not SalesPerson.objects.filter(id=salesperson).exists():
                    raise ValueError
            except:
                return Response({
                    'Status': '0',
                    'Message': 'Invalid salesperson ID.'
                }, status=400)

        # --------------------
        # ITEM VALIDATION
        # --------------------
        if item not in ['all', None, '', 'null', 'undefined']:
            try:
                item = int(item)
                if not Product.objects.filter(id=item).exists():
                    raise ValueError
            except:
                return Response({
                    'Status': '0',
                    'Message': 'Invalid item ID.'
                }, status=400)

        # --------------------
        # BASE QUERY
        # --------------------
        invoices = InvoiceModel.objects.filter(invoice_type='client')

        # --------------------
        # OPTIONAL DATE FILTER
        # --------------------
        if from_date:
            invoices = invoices.filter(invoice_date__gte=from_date)

        if to_date:
            invoices = invoices.filter(invoice_date__lte=to_date)

        # --------------------
        # SALESPERSON FILTER
        # --------------------
        if salesperson != 'all':
            invoices = invoices.filter(client__salesperson_id=salesperson)

        # --------------------
        # FETCH ITEMS
        # --------------------
        invoice_items = InvoiceItem.objects.filter(
            invoice__in=invoices
        ).select_related(
            'invoice',
            'invoice__client',
            'invoice__client__salesperson',
            'product'
        )

        # --------------------
        # ITEM FILTER
        # --------------------
        if item != 'all':
            invoice_items = invoice_items.filter(product_id=item)

        # --------------------
        # RESPONSE DATA
        # --------------------
        data = []

        for i in invoice_items:
            inv = i.invoice
            c = inv.client
            s = c.salesperson if c else None

            data.append({
                "invoice_number": inv.invoice_number,
                "invoice_date": inv.invoice_date,
                "client_name": f"{c.first_name} {c.last_name}" if c else None,
                "salesperson_name": f"{s.first_name} {s.last_name}" if s else None,
                "product_name": i.product.name if i.product else None,
                "quantity": i.quantity,
                "total": i.total,
            })

        # --------------------
        # PAGINATION
        # --------------------
        paginator = Pagination()
        result_page = paginator.paginate_queryset(data, request)

        if result_page is not None:
            return paginator.get_paginated_response(result_page)

        return Response({
            'Status': '1',
            'Message': 'Success',
            'Count': len(data),
            'Data': data
        })

class SalesReportByCategoryView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):

        from_date_str = request.GET.get('from_date')
        to_date_str = request.GET.get('to_date')
        category = request.GET.get('category', 'all')
        item = request.GET.get('item', 'all')

        # --------------------
        # DATE PARSE & VALIDATION (OPTIONAL)
        # --------------------
        from_date = parse_date(from_date_str) if from_date_str else None
        to_date = parse_date(to_date_str) if to_date_str else None

        if (from_date_str and not from_date) or (to_date_str and not to_date):
            return Response({
                'Status': '0',
                'Message': 'Invalid date format. Use YYYY-MM-DD.'
            }, status=400)

        if from_date and to_date and from_date > to_date:
            return Response({
                'Status': '0',
                'Message': 'Invalid date range.'
            }, status=400)

        # --------------------
        # ITEM VALIDATION
        # --------------------
        if item not in ['all', None, '', 'null', 'undefined']:
            try:
                item = int(item)
                if not Product.objects.filter(id=item).exists():
                    raise ValueError
            except:
                return Response({
                    'Status': '0',
                    'Message': 'Invalid item ID.'
                }, status=400)

        # --------------------
        # CATEGORY VALIDATION
        # --------------------
        if category not in ['all', None, '', 'null', 'undefined']:
            try:
                category = int(category)
                if not Category.objects.filter(id=category).exists():
                    raise ValueError
            except:
                return Response({
                    'Status': '0',
                    'Message': 'Invalid category ID.'
                }, status=400)

        # --------------------
        # BASE QUERY
        # --------------------
        invoices = InvoiceModel.objects.filter(invoice_type='client')

        # --------------------
        # OPTIONAL DATE FILTER
        # --------------------
        if from_date:
            invoices = invoices.filter(invoice_date__gte=from_date)

        if to_date:
            invoices = invoices.filter(invoice_date__lte=to_date)

        # --------------------
        # FETCH ITEMS
        # --------------------
        invoice_items = InvoiceItem.objects.filter(
            invoice__in=invoices
        ).select_related(
            'invoice',
            'invoice__client',
            'product',
            'product__category'
        )

        # --------------------
        # ITEM FILTER
        # --------------------
        if item != 'all':
            invoice_items = invoice_items.filter(product_id=item)

        # --------------------
        # CATEGORY FILTER
        # --------------------
        if category != 'all':
            invoice_items = invoice_items.filter(product__category_id=category)

        # --------------------
        # RESPONSE DATA
        # --------------------
        data = []

        for i in invoice_items:
            inv = i.invoice
            c = inv.client
            p = i.product
            cat = p.category if p else None

            data.append({
                "invoice_number": inv.invoice_number,
                "invoice_date": inv.invoice_date,
                "client_name": f"{c.first_name} {c.last_name}" if c else None,
                "product_name": p.name if p else None,
                "category_name": cat.name if cat else None,
                "quantity": i.quantity,
                "total": i.total,
            })

        # --------------------
        # PAGINATION
        # --------------------
        paginator = Pagination()
        result_page = paginator.paginate_queryset(data, request)

        if result_page is not None:
            return paginator.get_paginated_response(result_page)

        return Response({
            'Status': '1',
            'Message': 'Success',
            'Count': len(data),
            'Data': data
        })

# quotation report
class QuotationReportView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):

        start_date = request.query_params.get('start_date')
        end_date = request.query_params.get('end_date')
        client = request.query_params.get('client')
        search = request.query_params.get('search')
        salesperson = request.query_params.get('salesperson')

        quotations = QuotationOrderModel.objects.all().order_by('-id')

        if start_date and end_date:
            quotations = quotations.filter(
                quotation_date__range=[start_date, end_date]
            )

        if client:
            quotations = quotations.filter(client__id=client)

        if salesperson:
            quotations = quotations.filter(client__salesperson=salesperson)

        if search:
            quotations = quotations.filter(
                Q(client__first_name__icontains=search) |
                Q(client__last_name__icontains=search) |
                Q(project_name__icontains=search)
            )

        paginator = Pagination()
        paginated_quotations = paginator.paginate_queryset(quotations, request)
        if paginated_quotations is not None:
            serializer = QuotationOrderSerializer(paginated_quotations, many=True)
            return paginator.get_paginated_response(serializer.data)

        serializer = QuotationOrderSerializer(quotations, many=True)
        return Response({
            "Status": "1",
            "Message": "Success",
            "Count": quotations.count(),
            "Data": serializer.data
        })

#invoice report
class InvoiceReportView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):

        start_date = request.query_params.get('start_date')
        end_date = request.query_params.get('end_date')
        client = request.query_params.get('client')
        intern = request.query_params.get('intern_id') or request.query_params.get('intern')
        search = request.query_params.get('search')
        invoice_type = request.query_params.get('type') or request.query_params.get('invoice_type')
        center = request.query_params.get("center") or request.query_params.get("center_id")

        if center and center != "null":
            try:
                center = int(center)
            except (TypeError, ValueError):
                return Response(
                    {"detail": "center must be a valid integer ID."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        else:
            center = None

        invoices = InvoiceModel.objects.select_related(
            "client",
            "intern__user",
            "intern__student_profile__center",
        ).prefetch_related(
            "items"
        ).annotate(
            total_without_tax=Coalesce(
                Sum("items__total"),
                Decimal("0.00")
            ),
            total_tax=Coalesce(
                Sum(
                    ExpressionWrapper(
                        F("items__sgst") + F("items__cgst"),
                        output_field=DecimalField(max_digits=12, decimal_places=2)
                    )
                ),
                Decimal("0.00")
            )
        ).order_by("-id")

        if start_date and end_date:
            invoices = invoices.filter(
                invoice_date__range=[start_date, end_date]
            )

        if invoice_type and invoice_type != "null":
            invoices = invoices.filter(invoice_type=invoice_type)

        # if client and intern:
        #     return Response({
        #         "Status": "0",
        #         "Message": "You cannot filter by both client and intern at the same time."
        #     })

        if client and client != "null":
            invoices = invoices.filter(client_id=client)

        if intern and intern != "null":
            invoices = invoices.filter(intern_id=intern)

        if center is not None:
            invoices = invoices.filter(
                invoice_type="intern",
                intern__student_profile__center_id=center,
            )

        if search:
            invoices = invoices.filter(
                Q(client__first_name__icontains=search) |
                Q(client__last_name__icontains=search) |
                Q(intern__user__first_name__icontains=search) |
                Q(intern__user__last_name__icontains=search) |
                Q(invoice_number__icontains=search) 
            )
        paginator = Pagination()
        paginated_invoices = paginator.paginate_queryset(invoices, request)


        if paginated_invoices is not None:
            serializer = InvoiceReportSerializer(paginated_invoices, many=True)
            return paginator.get_paginated_response(serializer.data)

        serializer = InvoiceReportSerializer(invoices, many=True)
        return Response({
            "Status": "1",
            "Message": "Success",
            "Count": invoices.count(),
            "Data": serializer.data
        })

# Receipt  Report
class ReceiptReportView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):

        start_date = request.query_params.get('start_date')
        end_date = request.query_params.get('end_date')
        client = request.query_params.get('client')
        intern = request.query_params.get('intern_id') or request.query_params.get('intern')
        search = request.query_params.get('search')
        receipt_type = request.query_params.get('type') or request.query_params.get('receipt_type')
        course_id = request.query_params.get("course")
        center_id = request.query_params.get("center")

        if center_id and center_id != "null":
            try:
                center_id = int(center_id)
            except (TypeError, ValueError):
                return Response(
                    {"detail": "center must be a valid integer ID."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        else:
            center_id = None

        # Optimized queryset
        receipts = ReceiptModel.objects.select_related(
            "client", 
            "intern__user",
            "intern__student_profile__center",
            "invoice",
            "course"
        ).order_by("-id")

        # Date filter (Correct field name)
        if start_date and end_date:
            receipts = receipts.filter(
                receipt_date__range=[start_date, end_date]
            )

        # Receipt type filter
        if receipt_type and receipt_type != "null":
            receipts = receipts.filter(receipt_type=receipt_type)

        # Prevent wrong combo
        # if client and intern:
        #     return Response({
        #         "Status": "0",
        #         "Message": "You cannot filter by both client and intern at the same time."
        #     })

        # Client filter
        if client and client != "null":
            receipts = receipts.filter(
                receipt_type="client",
                client_id=client
            )

        # Intern filter
        if intern and intern != "null":
            receipts = receipts.filter(
                receipt_type="intern",
                intern_id=intern
            )

        if course_id and course_id != "null":
            receipts = receipts.filter(course_id=course_id)

        if center_id is not None:
            receipts = receipts.filter(
                receipt_type="intern",
                intern__student_profile__center_id=center_id,
            )

        if search:
            receipts = receipts.filter(
                Q(client__first_name__icontains=search) |
                Q(client__last_name__icontains=search) |
                Q(intern__user__first_name__icontains=search) |
                Q(intern__user__last_name__icontains=search) |
                Q(receipt_number__icontains=search)
            )

        paginator = Pagination()
        paginated_receipts = paginator.paginate_queryset(receipts, request)

        if paginated_receipts is not None:
            serializer = ReceiptSerializer(paginated_receipts, many=True)
            return paginator.get_paginated_response(serializer.data)

        serializer = ReceiptSerializer(receipts, many=True)

        return Response({
            "Status": "1",
            "Message": "Success",
            "Count": receipts.count(),
            "Data": serializer.data
        })

# Sales Return Report
class SalesReturnReportView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):

        start_date = request.query_params.get('start_date')
        end_date = request.query_params.get('end_date')
        client = request.query_params.get('client')
        search = request.query_params.get('search')

        sales_returns = SalesReturnModel.objects.select_related(
            "client",
            "invoice",
            "termsandconditions"
        ).prefetch_related(
            "items"
        ).order_by('-id')

        if start_date and end_date:
            sales_returns = sales_returns.filter(
                return_date__range=[start_date, end_date]
            )

        if client:
            sales_returns = sales_returns.filter(client_id=client)

        if search:
            sales_returns = sales_returns.filter(
                Q(client__first_name__icontains=search) |
                Q(client__last_name__icontains=search) |
                Q(sales_return_number__icontains=search) |
                Q(invoice__invoice_number__icontains=search)
            )

        paginator = Pagination()
        paginated_sales_returns = paginator.paginate_queryset(sales_returns, request)

        if paginated_sales_returns is not None:
            serializer = SalesReturnDetailDisplaySerializer(
                paginated_sales_returns,
                many=True
            )
            return paginator.get_paginated_response(serializer.data)

        serializer = SalesReturnDetailDisplaySerializer(
            sales_returns,
            many=True
        )

        return Response({
            "Status": "1",
            "Message": "Success",
            "Count": sales_returns.count(),
            "Data": serializer.data
        })

#---------------
# PurchaseReportView
# -----------------


# Purchase Order Report
class PurchaseOrderReportView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):

        start_date = request.query_params.get('start_date')
        end_date = request.query_params.get('end_date')
        supplier = request.query_params.get('supplier')
        po_status = request.query_params.get('status')
        search = request.query_params.get('search')

        purchases = PurchaseOrder.objects.select_related(
            "supplier",
            "terms_and_conditions"
        ).prefetch_related(
            "items"
        ).order_by('-id')

        if start_date and end_date:
            purchases = purchases.filter(
                purchase_order_date__range=[start_date, end_date]
            )

        if supplier:
            purchases = purchases.filter(supplier_id=supplier)

        if po_status:
            purchases = purchases.filter(status=po_status)

        if search:
            purchases = purchases.filter(
                Q(supplier__first_name__icontains=search) |
                Q(supplier__last_name__icontains=search) |
                Q(supplier__company_name__icontains=search) |
                Q(purchase_order_number__icontains=search)
            )

        paginator = Pagination()
        paginated_purchases = paginator.paginate_queryset(purchases, request)

        if paginated_purchases is not None:
            serializer = PurchaseOrderSerializer(
                paginated_purchases,
                many=True
            )
            return paginator.get_paginated_response(serializer.data)

        serializer = PurchaseOrderReportSerializer(
            purchases,
            many=True
        )

        return Response({
            "Status": "1",
            "Message": "Success",
            "Count": purchases.count(),
            "Data": serializer.data
        })


# Material Receive Report

class MaterialReceiveReportView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):

        start_date = request.query_params.get('start_date')
        end_date = request.query_params.get('end_date')
        supplier = request.query_params.get('supplier')
        mr_status = request.query_params.get('status')
        search = request.query_params.get('search')

        material_receives = MaterialReceive.objects.select_related(
            "supplier",
            "purchase_order"
        ).prefetch_related(
            "items__product"
        ).order_by('-id')

        if start_date and end_date:
            material_receives = material_receives.filter(
                received_date__range=[start_date, end_date]
            )

        if supplier:
            material_receives = material_receives.filter(supplier_id=supplier)

        if mr_status:
            material_receives = material_receives.filter(status=mr_status)

        if search:
            material_receives = material_receives.filter(
                Q(supplier__first_name__icontains=search) |
                Q(supplier__last_name__icontains=search) |
                Q(supplier__company_name__icontains=search) |
                Q(material_receive_number__icontains=search)
            )

        paginator = Pagination()
        paginated_queryset = paginator.paginate_queryset(material_receives, request)

        if paginated_queryset is not None:
            serializer = MaterialReceiveReportSerializer(paginated_queryset, many=True)
            return paginator.get_paginated_response(serializer.data)

        serializer = MaterialReceiveReportSerializer(material_receives, many=True)

        return Response({
            "Status": "1",
            "Message": "Success",
            "Count": material_receives.count(),
            "Data": serializer.data
        })

# Supplier Report
class SupplierReportView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):

        start_date = request.query_params.get('start_date')
        end_date = request.query_params.get('end_date')
        supplier_type = request.query_params.get('supplier_type')
        search = request.query_params.get('search')

        suppliers = Supplier.objects.order_by('-id')

        if start_date and end_date:
            suppliers = suppliers.filter(
                created_at__range=[start_date, end_date]
            )

        if supplier_type:
            suppliers = suppliers.filter(supplier_type=supplier_type)

        if search:
            suppliers = suppliers.filter(
                Q(first_name__icontains=search) |
                Q(last_name__icontains=search) |
                Q(email__icontains=search) |
                Q(phone__icontains=search) |
                Q(supplier_number__icontains=search)
            )

        paginator = Pagination()
        paginated_suppliers = paginator.paginate_queryset(suppliers, request)

        if paginated_suppliers is not None:
            serializer = SupplierDetailSerializer(paginated_suppliers, many=True)
            return paginator.get_paginated_response(serializer.data)

        serializer = SupplierDetailSerializer(suppliers, many=True)

        return Response({
            "Status": "1",
            "Message": "Success",
            "Count": suppliers.count(),
            "Data": serializer.data
        })
    
# Purchase Summary
class PurchaseSummaryReportView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):

        from_date = request.query_params.get('from_date')
        to_date = request.query_params.get('to_date')

        # -------------------------
        # DATE HANDLING
        # -------------------------
        try:
            if from_date and to_date:
                from_date_obj = datetime.strptime(from_date, "%Y-%m-%d").date()
                to_date_obj = datetime.strptime(to_date, "%Y-%m-%d").date()
            else:
                to_date_obj = date.today()
                from_date_obj = to_date_obj - timedelta(days=365)
        except ValueError:
            return Response({
                "Status": "0",
                "Message": "Invalid date format (YYYY-MM-DD)"
            }, status=status.HTTP_400_BAD_REQUEST)

        # -------------------------
        # MONTH RANGE
        # -------------------------
        from_month, to_month_start, to_month_end = get_month_range(from_date_obj, to_date_obj)

        # -------------------------
        # QUERYSET
        # -------------------------
        qs = PurchaseOrder.objects.filter(
            purchase_order_date__gte=from_month,
            purchase_order_date__lte=to_month_end
        )

        # -------------------------
        # GROUP BY MONTH
        # -------------------------
        data = qs.annotate(
            month=TruncMonth('purchase_order_date')
        ).values('month').annotate(
            total_orders=Count('id'),
            total_amount=Sum('grand_total'),
            avg_order_value=Avg('grand_total'),
            total_suppliers=Count('supplier', distinct=True)
        ).order_by('month')

        data_dict = {
            item['month'].strftime("%Y-%m"): item
            for item in data
        }

        # -------------------------
        # MONTH LIST
        # -------------------------
        months_list = generate_months(from_month, to_month_start)

        # -------------------------
        # FINAL DATA
        # -------------------------
        result = []

        for month in months_list:
            key = month.strftime("%Y-%m")
            item = data_dict.get(key)

            result.append({
                "month": month.strftime("%B %Y"),
                "total_orders": item['total_orders'] if item else 0,
                "total_suppliers": item['total_suppliers'] if item else 0,
                "total_amount": item['total_amount'] if item and item['total_amount'] else 0,
                "avg_order_value": round(item['avg_order_value'] or 0, 2) if item else 0
            })

        serializer = PurchaseSummaryReportSerializer(result, many=True)

        return Response({
            "Status": "1",
            "Message": "Success",
            "Data": serializer.data
        })

class EmployeeReportView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        search = request.query_params.get('search')
        gender = request.query_params.get('gender')
        department = request.query_params.get('department')
        job_type = request.query_params.get('job_type')
        date = request.query_params.get('date')
        date_from = request.query_params.get('date_from')
        date_to = request.query_params.get('date_to')

        employees = (
            StaffProfile.objects
            .select_related('job_detail', 'user')
            .filter(job_detail__isnull=False)
            .order_by('-id')
        )

        if search:
            employees = employees.filter(
                Q(user__first_name__icontains=search) |
                Q(user__last_name__icontains=search) |
                Q(staff_email__icontains=search) |
                Q(phone_number__icontains=search) |
                Q(job_detail__employee_id__icontains=search)
            )

        if gender:
            employees = employees.filter(user__gender__iexact=gender)

        if department:
            employees = employees.filter(job_detail__department_id=department)

        if job_type:
            employees = employees.filter(job_detail__job_type=job_type)

        if date:
            employees = employees.filter(job_detail__start_date=date)
        else:
            if date_from:
                employees = employees.filter(job_detail__start_date__gte=date_from)
            if date_to:
                employees = employees.filter(job_detail__start_date__lte=date_to)

        paginator = Pagination()
        paginated_employees = paginator.paginate_queryset(employees, request)

        if paginated_employees is not None:
            serializer = EmployeeReportSerializer(paginated_employees, many=True)
            return paginator.get_paginated_response(serializer.data)

        serializer = EmployeeReportSerializer(employees, many=True)

        return Response({
            "Status": "1",
            "Message": "Success",
            "Count": employees.count(),
            "Data": serializer.data
        })


# Department Report
class DepartmentReportView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        search = request.query_params.get('search')

        departments = Department.objects.all()

        if search:
            departments = departments.filter(name__icontains=search)

        departments = departments.annotate(
            employee_count=Count('jobdetail'),
            full_day=Count('jobdetail', filter=Q(jobdetail__job_type='full_day')),
            part_time=Count('jobdetail', filter=Q(jobdetail__job_type='part_time')),
            contract=Count('jobdetail', filter=Q(jobdetail__job_type='contract')),
            internship=Count('jobdetail', filter=Q(jobdetail__job_type='internship')),
            avg_salary=Avg('jobdetail__salary')
        ).order_by('-id')

        paginator = Pagination()
        paginated_departments = paginator.paginate_queryset(departments, request)

        if paginated_departments is not None:
            serializer = DepartmentReportSerializer(paginated_departments, many=True)
            return paginator.get_paginated_response(serializer.data)

        serializer = DepartmentReportSerializer(departments, many=True)

        return Response({
            "Status": "1",
            "Message": "Success",
            "Count": departments.count(),
            "Data": serializer.data
        })


# Attendance Report
class AttendanceReportView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        search = request.query_params.get('search')
        department = request.query_params.get('department')
        date = request.query_params.get('date')
        status = request.query_params.get('status')

        # The UI may send either the internal StaffProfile primary key
        # (for example, ``53``) or the visible employee ID
        # (for example, ``EMP100053``).  Resolve both to the same staff
        # profile before filtering attendance.
        staff_id = request.query_params.get('staff_id')


        attendances = (
            DailyAttendance.objects
            .select_related('staff__user', 'staff__job_detail__department')
            .prefetch_related('sessions')
            .filter(staff__job_detail__isnull=False)
            .order_by('-date', '-id')
        )

        if search:
            attendances = attendances.filter(
                Q(staff__user__first_name__icontains=search) |
                Q(staff__user__last_name__icontains=search) |
                Q(staff__job_detail__employee_id__icontains=search) |
                Q(staff__user__email__icontains=search)
            )

        if department and department.lower() != 'all':
            department_filter = Q(staff__job_detail__department__name__iexact=department)
            if department.isdigit():
                department_filter |= Q(staff__job_detail__department_id=int(department))
            attendances = attendances.filter(department_filter)

        if staff_id:
            staff_filter = Q(staff__job_detail__employee_id__iexact=staff_id)
            if staff_id.isdigit():
                numeric_staff_id = int(staff_id)
                # Some staff-list responses expose CustomUser.id rather than
                # StaffProfile.id. Support both while the UI is migrated.
                staff_filter |= Q(staff_id=numeric_staff_id)
                staff_filter |= Q(staff__user_id=numeric_staff_id)
            attendances = attendances.filter(staff_filter)

        # Apply the date independently of the staff filter. Previously the
        # presence of staff_id skipped the requested date and returned a
        # different report scope.
        if date:
            attendances = attendances.filter(date=date)
        elif not staff_id:
            today = timezone.localdate()
            attendances = attendances.filter(date=today)

        if status and status.lower() != 'all':
            # Accept UI labels such as "Half Day" as well as stored values
            # such as "half_day".
            normalized_status = status.strip().lower().replace(' ', '_')
            attendances = attendances.filter(status=normalized_status)

        paginator = Pagination()
        paginated_attendances = paginator.paginate_queryset(attendances, request)

        if paginated_attendances is not None:
            serializer = DailyAttendanceSerializer(paginated_attendances, many=True)
            return paginator.get_paginated_response(serializer.data)

        serializer = DailyAttendanceSerializer(attendances, many=True)

        return Response({
            "Status": "1",
            "Message": "Success",
            "Count": attendances.count(),
            "Data": serializer.data
        })


# product report view
class ProductReportAPIView(generics.ListAPIView):
    serializer_class = ProductReportSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        queryset = Product.objects.select_related(
            "category",
            "unit"
        ).all()
        category = self.request.query_params.get("category")
        if category and category.strip().lower() != "all":
            queryset = queryset.filter(
                category__name__icontains=category.strip()
            )
        status = self.request.query_params.get("status")
        if status and status.strip().lower() != "all":
            status_clean = status.strip().lower()
            if status_clean == "in stock":
                queryset = queryset.filter(stock__gt=F("reorder_level"))
            elif status_clean == "low stock":
                queryset = queryset.filter(
                    stock__gt=0,
                    stock__lte=F("reorder_level")
                )
            elif status_clean == "out of stock":
                queryset = queryset.filter(stock__lte=0)
        return queryset.order_by("name")


# producct category reports view
class ProductCategoryReportAPIView(generics.ListAPIView):
    serializer_class = ProductCategoryReportSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        queryset = Category.objects.all()
        # Category filter
        category = self.request.query_params.get("category")

        if category and category.strip().lower() != "all":
            queryset = queryset.filter(
                name__icontains=category.strip()
            )
        return queryset.order_by("name")


# stock movement reports view
class StockMovementReportAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        date_filter = request.query_params.get("date")
        transaction_type = request.query_params.get("transaction_type")
        movements = []
        purchases = MaterialReceiveItem.objects.select_related(
            "product",
            "material_receive"
        )
        if date_filter and date_filter.lower() != "all":
            purchases = purchases.filter(
                material_receive__received_date=date_filter
            )
        if not transaction_type or transaction_type.lower() in ["all", "purchase"]:
            for item in purchases:
                product = item.product
                # Skip if product is None
                if not product:
                    continue
                quantity = int(item.quantity)
                stock_after = product.stock
                stock_before = stock_after - quantity
                movements.append({
                    "date": item.material_receive.received_date,
                    "product": product.name,
                    "transaction_type": "Purchase",
                    "quantity": quantity,
                    "unit_price": item.unit_price,
                    "total_value": item.total,
                    "stock_before": stock_before,
                    "stock_after": stock_after,
                })
        sales = InvoiceItem.objects.select_related(
            "product",
            "invoice"
        )
        if date_filter and date_filter.lower() != "all":
            sales = sales.filter(
                invoice__invoice_date=date_filter
            )
        if not transaction_type or transaction_type.lower() in ["all", "sale"]:
            for item in sales:
                product = item.product
                # Skip if product is None
                if not product:
                    continue
                quantity = int(item.quantity)
                stock_after = product.stock
                stock_before = stock_after + quantity
                movements.append({
                    "date": item.invoice.invoice_date,
                    "product": product.name,
                    "transaction_type": "Sale",
                    "quantity": -quantity,
                    "unit_price": item.unit_price,
                    "total_value": item.sub_total,
                    "stock_before": stock_before,
                    "stock_after": stock_after,
                })
        movements.sort(
            key=lambda x: x["date"],
            reverse=True
        )
        serializer = StockMovementReportSerializer(
            movements,
            many=True
        )
        return Response(serializer.data)
    
class ClientStatementReportView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):

        client_id = request.query_params.get('client_id')
        date_from = request.query_params.get('date_from')
        date_to = request.query_params.get('date_to')


        invoices = InvoiceModel.objects.select_related('client').filter(
            invoice_type='client').annotate(
            receipt_total_amount=Coalesce(
                Sum('receipts__total_amount'),
                Value(0, output_field=DecimalField())
            ),
            balance=F('invoice_grand_total') - Coalesce(
                Sum('receipts__total_amount'),
                Value(0, output_field=DecimalField())
            )
            ).order_by('-invoice_date')

        if date_from and date_to:
            invoices = invoices.filter(invoice_date__range=[date_from, date_to])
        elif date_from:
            invoices = invoices.filter(invoice_date__gte=date_from)
        elif date_to:
            invoices = invoices.filter(invoice_date__lte=date_to)

        if  client_id:

            try:
                client = Customer.objects.get(id=client_id)
            except Customer.DoesNotExist:
                return Response({
                    "Status": "0",
                    "Message": "Client not found."
                }, status=404)

            invoices = invoices.filter(client=client)

            invoice_serializer = ClientStatementReportSerializer(invoices, many=True)

            return Response({
                "Status": "1",
                "Message": "Success",
                "Invoices": invoice_serializer.data,
            })
        
        invoice_serializer = ClientStatementReportSerializer(invoices, many=True)
        return Response({
            "Status": "1",
            "Message": "Success",
            "Invoices": invoice_serializer.data,
        })

class ClientStatementDetailReportView(APIView):

    def get(self, request, client_id):

        # Get query params
        date_from = request.query_params.get('date_from')
        date_to = request.query_params.get('date_to')

        # Convert to date objects safely
        try:
            if date_from:
                date_from = datetime.strptime(date_from, "%Y-%m-%d").date()
            if date_to:
                date_to = datetime.strptime(date_to, "%Y-%m-%d").date()
        except ValueError:
            return Response({
                "Status": "0",
                "Message": "Invalid date format. Use YYYY-MM-DD"
            }, status=400)

        # Validate client
        try:
            client = Customer.objects.get(id=client_id)
        except Customer.DoesNotExist:
            return Response({
                "Status": "0",
                "Message": "Client not found."
            }, status=404)

        # Base queryset
        invoices = InvoiceModel.objects.filter(
            invoice_type='client',
            client=client
        )

        receipts = ReceiptModel.objects.filter(
            receipt_type='client',
            client=client
        )

        # Apply date filters
        if date_from:
            invoices = invoices.filter(invoice_date__gte=date_from)
            receipts = receipts.filter(receipt_date__gte=date_from)

        if date_to:
            invoices = invoices.filter(invoice_date__lte=date_to)
            receipts = receipts.filter(receipt_date__lte=date_to)

        data = []

        # Invoices (Debit)
        for inv in invoices:

            # terms_data = None

            # if inv.termsandconditions:
            #     terms_obj = inv.termsandconditions

            #     points = TermsAndConditionsPoint.objects.filter(
            #         terms_and_conditions=terms_obj
            #     ).values_list('point', flat=True)

            #     terms_data = {
            #         "title": terms_obj.title,
            #         "points": list(points)
            #     }

            data.append({
                "date": inv.invoice_date,
                "created_at": inv.created_at or datetime.min,
                "invoice_number": inv.invoice_number,
                # "terms_and_conditions": terms_data,
                "ref": f"Invoice[{inv.invoice_number}]{inv.invoice_date}",
                "debit": Decimal(inv.invoice_grand_total or 0),
                "credit": Decimal(0)
            })

        # Receipts (Credit)
        for rec in receipts:
            data.append({
                "date": rec.receipt_date,
                "created_at": rec.created_at or datetime.min,
                "receipt_number": rec.receipt_number,
                "description": rec.description,
                "ref": f"Receipt/{rec.receipt_number}",
                "debit": Decimal(0),
                "credit": Decimal(rec.total_amount or 0)
            })

        # Sort by created_at (safe)
        data = sorted(data, key=lambda x: x['created_at'])

        # Remove created_at from response (internal field)
        for row in data:
            row.pop("created_at", None)

        # Running balance
        balance = Decimal(0)

        for row in data:
            balance += row["debit"]
            balance -= row["credit"]
            row["balance"] = balance

        # Totals
        total_debit = sum((row["debit"] for row in data), Decimal(0))
        total_credit = sum((row["credit"] for row in data), Decimal(0))
        final_balance = balance

        data.append({
            "date": None,
            "ref": "Total",
            "debit": total_debit,
            "credit": total_credit,
            "balance": final_balance
        })

        return Response({
            "Status": "1",
            "Message": "Success",
            "client_name": f"{client.first_name or ''} {client.last_name or ''}".strip(),
            "client_id": client.id,
            "client_number": client.customer_number,
            "salesperson": (
                f"{client.salesperson.first_name or ''} {client.salesperson.last_name or ''}".strip()
                if client.salesperson else None
            ),
            "salesperson_id": client.salesperson.id if client.salesperson else None,
            "summary": {
                "total_debit": total_debit,
                "total_credit": total_credit,
                "final_balance": final_balance
            },
            "Data": data
        })
    

class InternStatementReportView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):

        intern_id = request.query_params.get('intern_id')
        date_from = request.query_params.get('date_from')
        date_to = request.query_params.get('date_to')


        invoices = InvoiceModel.objects.select_related('intern__user', 'intern__job_detail').filter(
            invoice_type='intern',
            intern__student_profile__isnull=False
        ).annotate(
            receipt_total_amount=Coalesce(
                Sum('receipts__total_amount'),
                Value(0, output_field=DecimalField())
            )
        )

        if date_from and date_to:
            invoices = invoices.filter(invoice_date__range=[date_from, date_to])
        elif date_from:
            invoices = invoices.filter(invoice_date__gte=date_from)
        elif date_to:
            invoices = invoices.filter(invoice_date__lte=date_to)

        if intern_id:
            try:
                intern = StaffProfile.objects.filter(student_profile__isnull=False).get(id=intern_id)
            except StaffProfile.DoesNotExist:
                return Response({"Status": "0", "Message": "Intern not found."}, status=404)

            invoices = invoices.filter(intern=intern)

            invoice_serializer = InternStatementReportSerializer(invoices, many=True)

            return Response({
                "Status": "1",
                "Message": "Success",
                "Invoices": invoice_serializer.data,
            })
        
        invoice_serializer = InternStatementReportSerializer(invoices, many=True)
        return Response({
            "Status": "1",
            "Message": "Success",
            "Invoices": invoice_serializer.data,
        })
        

class PendingInvoiceReportView(APIView):
    def get(self, request, id):

        try:
            client = Customer.objects.select_related('salesperson').get(id=id)
        except Customer.DoesNotExist:
            return Response({
                "status": "0",
                "message": "Client not found."
            }, status=404)

        invoices = InvoiceModel.objects.filter(
            client=client,
            invoice_type='client',
        ).annotate(
            total_receipt=Coalesce(
                Sum('receipts__total_amount', distinct=True),
                Value(Decimal("0.00"), output_field=DecimalField())
            ),
            total_return=Coalesce(
                Sum('sales_returns__grand_total', distinct=True),
                Value(Decimal("0.00"), output_field=DecimalField())
            ),
        ).annotate(
            pending_amount=ExpressionWrapper(
                F('invoice_grand_total') - F('total_receipt') - F('total_return'),
                output_field=DecimalField(max_digits=12, decimal_places=2)
            )
        ).filter(pending_amount__gt=0).order_by('-created_at')

        # Helper
        def fmt(value):
            return str(Decimal(value or 0).quantize(Decimal("0.01")))

        # ✅ Format invoice rows
        data = [
            {
                "invoice_id": inv.id,
                "invoice_number": inv.invoice_number,
                "invoice_date": inv.invoice_date,
                "total": fmt(inv.invoice_grand_total),
                "paid": fmt(inv.total_receipt),
                "returned": fmt(inv.total_return),
                "pending": fmt(inv.pending_amount)
            }
            for inv in invoices
        ]

        totals = invoices.aggregate(
            total_invoice_amount=Coalesce(
                Sum('invoice_grand_total'),
                Value(Decimal("0.00"), output_field=DecimalField())
            ),
            total_paid_amount=Coalesce(
                Sum('total_receipt'),
                Value(Decimal("0.00"), output_field=DecimalField())
            ),
            total_return_amount=Coalesce(
                Sum('total_return'),
                Value(Decimal("0.00"), output_field=DecimalField())
            ),
            total_pending_amount=Coalesce(
                Sum('pending_amount'),
                Value(Decimal("0.00"), output_field=DecimalField())
            ),
        )

        client_name = f"{client.first_name or ''} {client.last_name or ''}".strip() or client.company_name

        return Response({
            "status": "1",
            "message": "Success",
            "client": {
                "id": client.id,
                "name": client_name,
                "customer_number": client.customer_number,
                "company_name": client.company_name or '',
                "salesperson": {
                    "id": client.salesperson.id if client.salesperson else None,
                    "name": (
                        f"{client.salesperson.first_name or ''} {client.salesperson.last_name or ''}".strip()
                        if client.salesperson else None
                    )
                }
            },
            # ✅ Format all totals
            "total_invoice_amount": fmt(totals["total_invoice_amount"]),
            "total_return_amount": fmt(totals["total_return_amount"]),
            "total_pending_amount": fmt(totals["total_pending_amount"]),
            "total_paid_amount": fmt(totals["total_paid_amount"]),
            "invoices": data
        })
    
from decimal import Decimal, InvalidOperation

class ClientOutstandingReportView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):

        # Query params
        search = request.query_params.get('search')
        salesperson = request.query_params.get('salesperson')
        min_pending = request.query_params.get('min_pending')
        max_pending = request.query_params.get('max_pending')
        ordering = request.query_params.get('ordering')  # ex: asc, desc, total_pending_amount, -total_pending_amount

        # Validate Decimal inputs
        try:
            min_pending = Decimal(min_pending) if min_pending else None
        except InvalidOperation:
            return Response({"status": "0", "message": "Invalid min_pending"}, status=400)

        try:
            max_pending = Decimal(max_pending) if max_pending else None
        except InvalidOperation:
            return Response({"status": "0", "message": "Invalid max_pending"}, status=400)

        # Base Query
        invoices = InvoiceModel.objects.filter(
            invoice_type='client'
        ).values(
            'client',
            'client__first_name',
            'client__last_name',
            'client__company_name',
            'client__customer_number',
            'client__salesperson__first_name',
            'client__salesperson__last_name',
            'client__salesperson__id',
        ).annotate(
            total_invoice=Coalesce(
                Sum('invoice_grand_total'),
                Value(Decimal("0.00"), output_field=DecimalField())
            ),
            total_paid_amount=Coalesce(
                Sum('receipts__total_amount', distinct=True),
                Value(Decimal("0.00"), output_field=DecimalField())
            ),
            total_return_amount=Coalesce(
                Sum('sales_returns__grand_total', distinct=True),
                Value(Decimal("0.00"), output_field=DecimalField())
            ),
        ).annotate(
            total_pending_amount=ExpressionWrapper(
                F('total_invoice') - F('total_paid_amount') - F('total_return_amount'),
                output_field=DecimalField(max_digits=12, decimal_places=2)
            )
        )

        # Search
        if search:
            invoices = invoices.filter(
                Q(client__first_name__icontains=search) |
                Q(client__last_name__icontains=search) |
                Q(client__salesperson__first_name__icontains=search) |
                Q(client__salesperson__last_name__icontains=search) |
                Q(client__company_name__icontains=search) |
                Q(client__customer_number__icontains=search)
            )

        # Pending filters
        if min_pending is not None:
            invoices = invoices.filter(total_pending_amount__gte=min_pending)

        if max_pending is not None:
            invoices = invoices.filter(total_pending_amount__lte=max_pending)

        if salesperson:
            invoices = invoices.filter(client__salesperson=salesperson)


        # Only pending > 0
        invoices = invoices.filter(total_pending_amount__gt=0)

        # Ordering (SAFE)
        allowed_fields = ['total_pending_amount', 'total_invoice']

        if ordering:
            if ordering in ["asc", "desc"]:
                invoices = invoices.order_by(
                    'total_pending_amount' if ordering == "asc" else '-total_pending_amount'
                )
            else:
                field = ordering.lstrip('-')
                if field not in allowed_fields:
                    return Response(
                        {"status": "0", "message": "Invalid ordering field"},
                        status=400
                    )
                invoices = invoices.order_by(ordering)
        else:
            invoices = invoices.order_by('-total_pending_amount')

        # Total before pagination
        totals = invoices.aggregate(
            grand_total_pending=Coalesce(
                Sum('total_pending_amount'),
                Value(Decimal("0.00"), output_field=DecimalField())
            )
        )

        # Use your optional pagination
        response = paginate_response(
            queryset=invoices,
            request=request,
            serializer_class=ClientOutstandingSerializer
        )

        # Inject grand total
        grand_total = totals["grand_total_pending"]
        response.data["grand_total_pending"] = str(grand_total.quantize(Decimal("0.01")))
        return response




class ClientMonthlyAgingReportView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        try:
            search = (request.query_params.get("search") or "").strip()

            date_from = request.query_params.get("date_from")
            date_to = request.query_params.get("date_to")
            client_id = request.query_params.get("client")
            salesperson = request.query_params.get("salesperson")


            try:
                month_count = int(request.query_params.get("month_count") or 12)

                if month_count <= 0:
                    month_count = 12

                if month_count > 12:
                    month_count = 12

            except ValueError:
                return Response({
                    "status": "0",
                    "message": "Invalid month_count. Must be a number"
                }, status=400)

            # Date Handling
            today = datetime.today().date().replace(day=1)

            try:
                if date_from:
                    start_date = datetime.strptime(date_from, "%Y-%m-%d").date().replace(day=1)
                else:
                    start_date = today - relativedelta(months=month_count - 1)

                if date_to:
                    end_date = datetime.strptime(date_to, "%Y-%m-%d").date().replace(day=1) + relativedelta(months=1)
                else:
                    end_date = today + relativedelta(months=1)

            except ValueError:
                return Response({
                    "status": "0",
                    "message": "Invalid date format. Use YYYY-MM-DD"
                }, status=400)

            # Dynamic Months List (LATEST FIRST)
            months_list = []
            temp = start_date

            while temp < end_date:
                months_list.append(temp.strftime("%Y-%m"))
                temp += relativedelta(months=1)

            months_list = list(reversed(months_list))

            # Fields
            money = DecimalField(max_digits=14, decimal_places=2)
            zero = Value(Decimal("0.00"), output_field=money)

            # Subqueries
            receipt_sq = (
                ReceiptModel.objects.filter(invoice_id=OuterRef("pk"))
                .values("invoice_id")
                .annotate(total=Coalesce(Sum("total_amount"), zero))
                .values("total")
            )

            return_sq = (
                SalesReturnModel.objects.filter(invoice_id=OuterRef("pk"))
                .values("invoice_id")
                .annotate(total=Coalesce(Sum("grand_total"), zero))
                .values("total")
            )

            # Base Query
            invoices = InvoiceModel.objects.filter(
                invoice_type="client",
                client__isnull=False,
                invoice_date__gte=start_date,
                invoice_date__lt=end_date,
            )

            # Search
            if search:
                invoices = invoices.filter(
                    Q(client__first_name__icontains=search) |
                    Q(client__last_name__icontains=search) |
                    Q(client__company_name__icontains=search)
                )

            # Client Filter
            if client_id:
                if not Customer.objects.filter(id=client_id).exists():
                    return Response({
                        "status": "0",
                        "message": "Client not found."
                    }, status=404)

                invoices = invoices.filter(client=client_id)

            if salesperson:
                invoices = invoices.filter(client__salesperson__id=salesperson)

            # Annotate
            invoices = invoices.annotate(
                month=TruncMonth("invoice_date"),
                total_receipt=Coalesce(Subquery(receipt_sq, output_field=money), zero),
                total_return=Coalesce(Subquery(return_sq, output_field=money), zero),
            ).annotate(
                pending=ExpressionWrapper(
                    F("invoice_grand_total") - F("total_receipt") - F("total_return"),
                    output_field=money,
                )
            ).filter(pending__gt=0)

            # Group
            rows = invoices.values(
                "client_id",
                "client__first_name",
                "client__last_name",
                "client__company_name",
                "client__customer_number",
                "client__salesperson__first_name",
                "client__salesperson__last_name",
                "client__salesperson__id",
            ).annotate(
                month=TruncMonth("invoice_date"),
                amount=Coalesce(Sum("pending"), zero)
            ).order_by("client_id", "-month")

            # Build Response — keep raw Decimals while accumulating
            data_map = {}

            for r in rows:
                cid = r["client_id"]

                if cid not in data_map:
                    name = f"{r.get('client__first_name') or ''} {r.get('client__last_name') or ''}".strip()
                    name = name or r.get("client__company_name")

                    data_map[cid] = {
                        "client_id": cid,
                        "client_name": name,
                        "customer_number": r.get("client__customer_number"),
                        "salesperson": {
                            "id": r.get("client__salesperson__id"),
                            "name": f"{r.get('client__salesperson__first_name') or ''} {r.get('client__salesperson__last_name') or ''}".strip()
                        },
                        "total_pending": Decimal("0.00"),
                        "monthly": {m: Decimal("0.00") for m in months_list}
                    }

                month_key = r["month"].strftime("%Y-%m")

                if month_key in data_map[cid]["monthly"]:
                    data_map[cid]["monthly"][month_key] += r["amount"]

                data_map[cid]["total_pending"] += r["amount"]

            # Format Decimals AFTER accumulation
            def fmt(value):
                return str(value.quantize(Decimal("0.01")))

            clients = []
            for c in data_map.values():
                clients.append({
                    "client_id": c["client_id"],
                    "client_name": c["client_name"],
                    "customer_number": c["customer_number"],
                    "salesperson": c["salesperson"],
                    "total_pending": fmt(c["total_pending"]),
                    "monthly": {
                        m: fmt(v)
                        for m, v in c["monthly"].items()
                    }
                })

            # Grand Total
            grand_total = sum(
                (c["total_pending"] for c in data_map.values()),
                Decimal("0.00")
            )

            return Response({
                "status": "1",
                "message": "Success",
                "count": len(clients),
                "months": months_list,
                "grand_total_pending": fmt(grand_total),
                "clients": clients
            })

        except Exception as e:
            return Response({
                "status": "0",
                "message": "Something went wrong",
                "error": str(e)
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
