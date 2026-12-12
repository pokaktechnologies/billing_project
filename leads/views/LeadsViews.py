from django.db import transaction
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework import generics

from django.utils import timezone
from django.utils.timezone import make_aware
from django.utils.dateparse import parse_date
from datetime import datetime, date, time
from django.db.models import Q, Count, Max

from accounts.permissions import HasModulePermission
from attendance.models import DailyAttendance
from attendance.serializers import DailyAttendanceSessionDetailSerializer

from ..models import *
from ..serializers.LeadsSerializers import *
from ..utils import (
    log_activity,
    get_leads_count_summary,
    apply_lead_priority_and_category_filters,
    apply_lead_sorting,
    record_salesperson_history,
    record_status_history,
)
from ..notifications import schedule_followup_websocket_notifications, cancel_followup_timer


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

class SalesPersonBaseView(APIView):
    def get_salesperson(self, user):
        try:
            staff = StaffProfile.objects.get(user=user)
            return SalesPerson.objects.get(assigned_staff=staff)
        except (StaffProfile.DoesNotExist, SalesPerson.DoesNotExist):
            return None

class StaffLeadView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user
        try:
            staff_profile = StaffProfile.objects.get(user=user)
            salesperson = SalesPerson.objects.get(assigned_staff=staff_profile)
        except (StaffProfile.DoesNotExist, SalesPerson.DoesNotExist):
            return Response(
                {"status": "0", "message": "No salesperson assigned to this staff"},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Base queryset
        leads = Lead.objects.filter(salesperson=salesperson)

        # --- Filters ---
        lead_source = request.query_params.get('lead_source')
        campaign_reference = request.query_params.get('campaign_reference')
        location = request.query_params.get('location')
        lead_type = request.query_params.get('lead_type')  # my_lead / assigned_lead
        start_date = request.query_params.get('start_date')  # yyyy-mm-dd
        end_date = request.query_params.get('end_date')      # yyyy-mm-dd
        name = request.query_params.get('name')
        lead_status = request.query_params.get('lead_status')
        priority_status = request.query_params.get('priority_status') or request.query_params.get('priority')
        lead_category = request.query_params.get('lead_category')
        course = request.query_params.get("course")

        
        leads = apply_lead_priority_and_category_filters(
            leads,
            priority_status=priority_status,
            lead_category=lead_category,
        )

        if name:
            leads = leads.filter(name__icontains=name)

        if lead_status:
            leads = leads.filter(lead_status=lead_status)
            
        if lead_source:
            leads = leads.filter(lead_source=lead_source)

        if campaign_reference:
            leads = leads.filter(campaign_reference_id=campaign_reference)

        if location:
            leads = leads.filter(location=location)

        if lead_type:
            leads = leads.filter(lead_type=lead_type)
        
        if course:
            leads = leads.filter(course_id=course)



        if start_date:
            try:
                start_datetime = make_aware(datetime.combine(
                    datetime.strptime(start_date, "%Y-%m-%d").date(),
                    time.min
                ))
                leads = leads.filter(lead_date__gte=start_datetime)
            except ValueError:
                return Response({"status": "0", "message": "Invalid start_date format"}, status=400)

        if end_date:
            try:
                end_datetime = make_aware(datetime.combine(
                    datetime.strptime(end_date, "%Y-%m-%d").date(),
                    time.max
                ))
                leads = leads.filter(lead_date__lte=end_datetime)
            except ValueError:
                return Response({"status": "0", "message": "Invalid end_date format"}, status=400)

            
        # Count summary before follow-up join annotations
        summary = get_leads_count_summary(leads)

        today = timezone.localdate()
        leads = leads.annotate(
            this_month_followup_count=Count(
                'follow_ups',
                filter=Q(follow_ups__date__year=today.year, follow_ups__date__month=today.month),
                distinct=True
            ),
            this_month_followup_date=Max(
                'follow_ups__date',
                filter=Q(follow_ups__date__year=today.year, follow_ups__date__month=today.month)
            ),
            latest_followup_date=Max('follow_ups__date'),
        )
        sort_by = request.query_params.get('sort_by', 'lead_number')
        sort_order = request.query_params.get('sort_order', 'desc')
        leads = apply_lead_sorting(leads, sort_by=sort_by, sort_order=sort_order)
        leads = leads.select_related(
            'salesperson',
            'course',
            'lead_source',
            'campaign_reference',
            'quotation',
        ).prefetch_related(
            'salesperson_history__salesperson',
            'salesperson_history__previous_salesperson',
            'salesperson_history__assigned_by',
            'status_history__salesperson',
            'status_history__changed_by',
            'follow_ups',
        )

        # Pagination 
        paginator = Pagination()
        paginated_leads = paginator.paginate_queryset(leads, request)

        if paginated_leads is not None:
            serializer = LeadSerializerListDisplay(paginated_leads, many=True)
            
            return paginator.get_paginated_response({
                "status": "1",
                "message": "success",
                "summary": summary,
                "data": serializer.data
            })
        
        serializer = LeadSerializerListDisplay(leads, many=True)

        return Response({
            "status": "1",
            "message": "success",
            "summary": summary,
            "data": serializer.data
        })


    def post(self, request):
        user = request.user
        
        # Lookup staff -> salesperson mapping
        try:
            staff_profile = StaffProfile.objects.get(user=user)
            salesperson = SalesPerson.objects.get(assigned_staff=staff_profile)
        except (StaffProfile.DoesNotExist, SalesPerson.DoesNotExist):
            return Response(
                {"status": "0", "message": "No salesperson assigned to this staff"},
                status=status.HTTP_400_BAD_REQUEST
            )
        

        serializer = LeadSerializer(data=request.data)
        if serializer.is_valid():
            lead = serializer.save(CustomUser=user, salesperson=salesperson , lead_type="my_lead")
            record_salesperson_history(lead, salesperson, assigned_by=user)
            record_status_history(lead, lead.lead_status, changed_by=user)
            log_activity(
                lead,
                "created",
                f"Lead created: {lead.name}",
                model="Lead",
                obj_id=lead.id
            )
            return Response({"status": "1", "message": "Lead created successfully"}, status=201)

        return Response(
            {"status": "0", "message": "Lead creation failed", "errors": serializer.errors},
            status=400
        )




class StaffLeadDetailView(SalesPersonBaseView, APIView):
    permission_classes = [IsAuthenticated]

    # -----------------------
    # OBJECT FETCHER
    # -----------------------
    def get_object(self, pk, salesperson):
        try:
            today = timezone.localdate()
            return Lead.objects.prefetch_related(
                'salesperson_history__salesperson',
                'salesperson_history__previous_salesperson',
                'salesperson_history__assigned_by',
                'status_history__salesperson',
                'status_history__changed_by',
            ).annotate(
                this_month_followup_count=Count(
                    'follow_ups',
                    filter=Q(follow_ups__date__year=today.year, follow_ups__date__month=today.month),
                    distinct=True
                ),
                this_month_followup_date=Max(
                    'follow_ups__date',
                    filter=Q(follow_ups__date__year=today.year, follow_ups__date__month=today.month)
                ),
                latest_followup_date=Max('follow_ups__date'),
            ).get(pk=pk, salesperson=salesperson)
        except Lead.DoesNotExist:
            return None

    # -----------------------
    # GET ONE LEAD
    # -----------------------
    def get(self, request, pk):
        salesperson = self.get_salesperson(request.user)
        if not salesperson:
            return Response({"status": "0", "message": "Unauthorized"}, status=400)

        lead = self.get_object(pk, salesperson)
        if not lead:
            return Response({"status": "0", "message": "Lead not found"}, status=404)

        serializer = LeadSerializerDetailDisplay(lead)
        return Response({"status": "1", "message": "success", "data": serializer.data})

    # -----------------------
    # UPDATE LEAD
    # -----------------------
    def patch(self, request, pk):
        salesperson = self.get_salesperson(request.user)
        if not salesperson:
            return Response({"status": "0", "message": "Unauthorized"}, status=400)

        lead = self.get_object(pk, salesperson)
        if not lead:
            return Response({"status": "0", "message": "Lead not found"}, status=404)

        old_status = lead.lead_status
        old_status_display = lead.get_lead_status_display()
        old_salesperson = lead.salesperson
        old_salesperson_id = lead.salesperson_id
        serializer = LeadSerializer(lead, data=request.data, partial=True)

        if serializer.is_valid():
            serializer.save()
            if lead.salesperson_id != old_salesperson_id:
                record_salesperson_history(
                    lead,
                    lead.salesperson,
                    previous_salesperson=old_salesperson,
                    assigned_by=request.user,
                )
            # Status change logging & history
            if old_status != lead.lead_status:
                lead_status_display = lead.get_lead_status_display()
                record_status_history(
                    lead,
                    lead.lead_status,
                    previous_status=old_status,
                    changed_by=request.user,
                )
                log_activity(
                    lead,
                    "status_change",
                    f"Lead status changed from '{old_status_display}' to '{lead_status_display}'",
                    model="Lead",
                    obj_id=lead.id
                )

            return Response({"status": "1", "message": "Lead updated"})
        
        return Response(
            {"status": "0", "message": "Update failed", "errors": serializer.errors},
            status=400
        )

    # -----------------------
    # DELETE LEAD
    # -----------------------
    def delete(self, request, pk):
        salesperson = self.get_salesperson(request.user)
        if not salesperson:
            return Response({"status": "0", "message": "Unauthorized"}, status=400)

        lead = self.get_object(pk, salesperson)
        if not lead:
            return Response({"status": "0", "message": "Lead not found"}, status=404)

        lead.delete()
        return Response({"status": "1", "message": "Lead deleted"})




# -----------------------
# FOLLOW-UPS
# -----------------------

class StaffFollowUpView(SalesPersonBaseView,APIView):
    permission_classes = [IsAuthenticated]

    # -----------------------
    # LIST FOLLOW-UPS
    # -----------------------
    def get(self, request):
        salesperson = self.get_salesperson(request.user)
        if not salesperson:
            return Response(
                {"status": "0", "message": "No salesperson assigned"},
                status=400
            )

        followups = FollowUp.objects.filter(
            lead__salesperson=salesperson
        )

        title = request.query_params.get("title")
        followup_type = request.query_params.get("type")
        status_param = request.query_params.get("status")
        filter_by = request.query_params.get("filter_by")  # today, upcoming, overdue, completed
        from_date = request.query_params.get("from_date") or request.query_params.get("start_date")
        to_date = request.query_params.get("to_date") or request.query_params.get("end_date")

        # TEXT FILTER
        if title:
            followups = followups.filter(title__icontains=title)

        # TYPE FILTER
        if followup_type:
            followups = followups.filter(types__contains=[followup_type])

        # DATE RANGE FILTER (from_date / to_date)
        if from_date:
            try:
                parsed_from = datetime.strptime(from_date.strip(), "%Y-%m-%d").date()
                followups = followups.filter(date__gte=parsed_from)
            except (ValueError, TypeError):
                pass

        if to_date:
            try:
                parsed_to = datetime.strptime(to_date.strip(), "%Y-%m-%d").date()
                followups = followups.filter(date__lte=parsed_to)
            except (ValueError, TypeError):
                pass

        # DATE-BASED FILTER
        today = date.today()

        if filter_by:
            if filter_by == "today":
                followups = followups.filter(date=today)

            elif filter_by == "upcoming":
                followups = followups.filter(date__gt=today)

            elif filter_by == "overdue":
                followups = followups.filter(status="new", date__lt=today)

            elif filter_by == "completed":
                followups = followups.filter(status="completed")

            else:
                return Response({
                    "status": "0",
                    "message": "Invalid filter_by value"
                }, status=400)

        # STATUS FILTER (only if filter_by NOT used)
        else:
            if status_param:
                followups = followups.filter(status=status_param)

        followups = followups.order_by('-created_at')

        # PAGINATION
        paginator = Pagination()
        paginated_followups = paginator.paginate_queryset(followups, request)

        if paginated_followups is not None:
            serializer = FollowUpSerializer(paginated_followups, many=True)

            return paginator.get_paginated_response({
                "status": "1",
                "message": "success",
                "data": serializer.data
            })
        
        serializer = FollowUpSerializer(followups, many=True)
        return Response({
            "status": "1",
            "message": "success",
            "data": serializer.data
        })


    # -----------------------
    # CREATE FOLLOW-UP
    # -----------------------
    def post(self, request):
        user = request.user
        salesperson = self.get_salesperson(user)

        if not salesperson:
            return Response(
                {
                    "status": "0",
                    "message": "No salesperson assigned"
                },
                status=400
            )

        # Support both single and multiple lead creation
        lead_ids = request.data.get("leads")

        if lead_ids is None:
            single_lead = request.data.get("lead")

            if not single_lead:
                return Response({
                    "status": "0",
                    "message": "Lead ID or leads list is required"
                }, status=400)

            lead_ids = [single_lead]

        # Validate leads format
        if not isinstance(lead_ids, list) or not lead_ids:
            return Response({
                "status": "0",
                "message": "Leads must be a non-empty list"
            }, status=400)

        # Remove duplicate IDs while preserving order
        lead_ids = list(dict.fromkeys(lead_ids))

        # Fetch only leads belonging to this salesperson
        leads = Lead.objects.filter(
            id__in=lead_ids,
            salesperson=salesperson
        )

        leads_by_id = {
            str(lead.id): lead for lead in leads
        }

        # Check whether all requested leads are valid
        invalid_ids = [
            lead_id for lead_id in lead_ids
            if str(lead_id) not in leads_by_id
        ]

        if invalid_ids:
            return Response({
                "status": "0",
                "message": "Some leads were not found or unauthorized",
                "invalid_leads": invalid_ids
            }, status=400)

        # Remove lead selection fields from common follow-up data
        followup_data = request.data.copy()
        followup_data.pop("lead", None)
        followup_data.pop("leads", None)

        # Validate all follow-ups before creating any
        serializers = []

        for lead_id in lead_ids:
            lead = leads_by_id[str(lead_id)]

            serializer = FollowUpSerializer(
                data={
                    **followup_data,
                    "lead": lead.id
                }
            )

            if not serializer.is_valid():
                return Response({
                    "status": "0",
                    "message": "Follow-up validation failed",
                    "lead_id": lead.id,
                    "errors": serializer.errors
                }, status=400)

            serializers.append((serializer, lead))

        # Create all follow-ups together
        created_followups = []

        with transaction.atomic():

            for serializer, lead in serializers:

                followup = serializer.save()

                log_activity(
                    lead,
                    "created",
                    f"Follow-up created: {followup.title}",
                    model="FollowUp",
                    obj_id=followup.id
                )

                created_followups.append(followup)

        # Trigger real-time WebSocket follow-up notifications (no scheduler polling)
        for fu in created_followups:
            schedule_followup_websocket_notifications(fu)

        # Preserve the existing single-create response
        if len(created_followups) == 1:
            return Response({
                "status": "1",
                "message": "Follow-up created successfully"
            }, status=201)

        return Response({
            "status": "1",
            "message": "Follow-ups created successfully",
            "total_created": len(created_followups),
            "data": FollowUpSerializer(
                created_followups,
                many=True
            ).data
        }, status=201)


class StaffFollowUpDetailView(SalesPersonBaseView,APIView):
    permission_classes = [IsAuthenticated]



    def get_object(self, pk, salesperson):
        try:
            return FollowUp.objects.get(pk=pk, lead__salesperson=salesperson)
        except FollowUp.DoesNotExist:
            return None

    # -----------------------
    # GET ONE FOLLOW-UP
    # -----------------------
    def get(self, request, pk):
        salesperson = self.get_salesperson(request.user)
        if not salesperson:
            return Response({"status": "0", "message": "Unauthorized"}, status=400)

        followup = self.get_object(pk, salesperson)
        if not followup:
            return Response({"status": "0", "message": "Follow-up not found"}, status=404)

        serializer = FollowUpSerializer(followup)
        return Response({"status": "1", "message": "success", "data": serializer.data})

    def patch(self, request, pk):
        salesperson = self.get_salesperson(request.user)
        followup = self.get_object(pk, salesperson)
        if not followup:
            return Response({"status": "0", "message": "Follow-up not found"}, status=404)

        old_status = followup.status
        old_label = followup.get_status_display()

        serializer = FollowUpSerializer(followup, data=request.data, partial=True)
        if serializer.is_valid():
            followup = serializer.save()

            if "status" in request.data and old_status != followup.status:
                new_label = followup.get_status_display()

                log_activity(
                    followup.lead, "status_change",
                    f"Follow-up status changed {old_label} → {new_label}",
                    model="FollowUp", obj_id=followup.id
                )

            schedule_followup_websocket_notifications(followup, force_reschedule=True)

            return Response({"status": "1", "message": "Follow-up updated"})

        return Response({"status": "0", "message": "Update error", "errors": serializer.errors}, status=400)

    def delete(self, request, pk):
        salesperson = self.get_salesperson(request.user)
        followup = self.get_object(pk, salesperson)
        if not followup:
            return Response({"status": "0", "message": "Follow-up not found"}, status=404)

        log_activity(
            followup.lead, "deleted",
            f"Follow-up deleted: {followup.title}",
            model="FollowUp", obj_id=followup.id
        )

        cancel_followup_timer(followup.id)
        followup.delete()
        return Response({"status": "1", "message": "Follow-up deleted"})

# list all followups for a lead
class LeadFollowUpView(SalesPersonBaseView,APIView):
    def get(self, request, lead_id):
        followups = FollowUp.objects.filter(lead__id=lead_id, lead__salesperson=self.get_salesperson(request.user)).order_by('-created_at')
        serializer = FollowUpSerializer(followups, many=True)
        return Response(serializer.data)
    

class LeadsWithoutQuotationView(APIView):
    permission_classes = [IsAuthenticated]
    def get(self, request):
        # Filter leads without quotation and select only required fields
        leads = Lead.objects.filter(quotation__isnull=True) \
            .values('id', 'lead_number', 'name','company')

        return Response(leads, status=status.HTTP_200_OK)

class LeadSearchView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        name = request.query_params.get('name', '').strip()
        from_date_str = request.query_params.get('from_date')
        to_date_str = request.query_params.get('to_date')
        status_filter = request.query_params.get('status', '').strip()
        sales_person = request.query_params.get('salesperson', '').strip()

        if (from_date_str and not to_date_str) or (to_date_str and not from_date_str):
            return Response(
                {"status": "0", "message": "Both 'from_date' and 'to_date' must be provided"},
                status=status.HTTP_400_BAD_REQUEST
            )

        leads = Lead.objects.all().order_by('-created_at')

        if from_date_str and to_date_str:
            try:
                from_parsed = parse_date(from_date_str)
                to_parsed = parse_date(to_date_str)

                if not from_parsed or not to_parsed:
                    raise ValueError

                if from_parsed > to_parsed:
                    return Response(
                        {"status": "0", "message": "'from_date' cannot be greater than 'to_date'."},
                        status=status.HTTP_400_BAD_REQUEST
                    )

                from_date = make_aware(datetime.combine(from_parsed, datetime.min.time()))
                to_date = make_aware(datetime.combine(to_parsed, datetime.max.time()))
                leads = leads.filter(created_at__range=(from_date, to_date))

            except ValueError:
                return Response(
                    {"status": "0", "message": "Invalid date format. Use 'YYYY-MM-DD'."},
                    status=status.HTTP_400_BAD_REQUEST
                )

        if name:
            search_terms = name.strip().split()
            query = Q()
            for term in search_terms:
                query |= Q(name__icontains=term)
            leads = leads.filter(query)

        if status_filter:
            leads = leads.filter(lead_status=status_filter)
        
        if sales_person:
            leads = leads.filter(salesperson=sales_person)

        serializer = LeadSerializerListDisplay(leads, many=True)
        return Response({
            "status": "1",
            "message": "success",
            "data": serializer.data
        }, status=status.HTTP_200_OK)


class StaffFollowUpSummaryView(SalesPersonBaseView,APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        salesperson = self.get_salesperson(request.user)
        if not salesperson:
            return Response({"status": "0", "message": "No salesperson assigned"}, status=400)

        today = date.today()

        qs = FollowUp.objects.filter(lead__salesperson=salesperson)

        # Counts
        total = qs.count()
        today_count = qs.filter(date=today).count()
        upcoming = qs.filter(date__gt=today).count()
        completed = qs.filter(status="completed").count()
        overdue = qs.filter(status="new", date__lt=today).count()

        return Response({
            "status": "1",
            "message": "success",
            "data": {
                "total": total,
                "today": today_count,
                "upcoming": upcoming,
                "completed": completed,
                "overdue": overdue
            }
        })


# -----------------------
# MEETINGS VIEWS
# -----------------------

class MeetingsView(SalesPersonBaseView, APIView):
    permission_classes = [IsAuthenticated]

    # LIST MEETINGS
    def get(self, request):
        salesperson = self.get_salesperson(request.user)
        if not salesperson:
            return Response({"status": "0", "message": "No salesperson assigned"}, status=400)

        # Base queryset FIRST
        meetings = Meeting.objects.filter(
            lead__salesperson=salesperson
        ).order_by('-created_at')

        title = request.query_params.get("title")
        status = request.query_params.get("status")
        meeting_type = request.query_params.get("meeting_type")
        filter_by = request.query_params.get("filter_by")  # today, upcoming, overdue

        # Filters
        if title:
            meetings = meetings.filter(title__icontains=title)

        if status:
            meetings = meetings.filter(status=status)

        if meeting_type:
            meetings = meetings.filter(meeting_type=meeting_type)

        # Date-based filters
        if filter_by:
            today = date.today()

            if filter_by == "today":
                meetings = meetings.filter(date=today)
            elif filter_by == "upcoming":
                meetings = meetings.filter(date__gt=today)
            elif filter_by == "overdue":
                meetings = meetings.filter(date__lt=today)

        paginator = Pagination()
        paginated_meetings = paginator.paginate_queryset(meetings, request)
        if paginated_meetings is not None:

            serializer = MeetingSerializerDisplay(paginated_meetings, many=True)
            return paginator.get_paginated_response({"status": "1", "message": "success", "data": serializer.data})

        serializer = MeetingSerializerDisplay(meetings, many=True)
        return Response({"status": "1", "message": "success", "data": serializer.data})

    # CREATE MEETING
    def post(self, request):
        salesperson = self.get_salesperson(request.user)
        if not salesperson:
            return Response({"status": "0", "message": "No salesperson assigned"}, status=400)

        lead_id = request.data.get("lead")
        if not lead_id:
            return Response({"status": "0", "message": "Lead ID is required"}, status=400)

        # validate lead ownership
        try:
            lead = Lead.objects.get(id=lead_id, salesperson=salesperson)
        except Lead.DoesNotExist:
            return Response({"status": "0", "message": "Lead not found or unauthorized"}, status=404)

        serializer = MeetingSerializer(data=request.data, context={'request': request})
        if serializer.is_valid():
            meeting = serializer.save()

            log_activity(
                lead, "created",
                f"Meeting created: {meeting.title}",
                model="Meeting", obj_id=meeting.id
            )
            return Response({"status": "1", "message": "Meeting created successfully"}, status=201)

        return Response({
            "status": "0",
            "message": "Meeting creation failed",
            "errors": serializer.errors
        }, status=400)


class MeetingDetailView(SalesPersonBaseView, APIView):
    permission_classes = [IsAuthenticated]


    def get_object(self, pk, user):
        salesperson = self.get_salesperson(user)
        if not salesperson:
            return None

        try:
            return Meeting.objects.get(pk=pk, lead__salesperson=salesperson)
        except Meeting.DoesNotExist:
            return None

    # GET SINGLE MEETING
    def get(self, request, pk):
        meeting = self.get_object(pk, request.user)
        if not meeting:
            return Response({"status": "0", "message": "Meeting not found"}, status=404)

        serializer = MeetingSerializerDisplay(meeting)
        return Response({"status": "1", "message": "success", "data": [serializer.data]})

    # UPDATE MEETING
    def patch(self, request, pk):
        meeting = self.get_object(pk, request.user)
        if not meeting:
            return Response({"status": "0", "message": "Meeting not found"}, status=404)
        old_status = meeting.status
        old_label = meeting.get_status_display()
        serializer = MeetingSerializer(meeting, data=request.data, partial=True, context={'request': request})
        if serializer.is_valid():
            meeting = serializer.save()

            if "status" in request.data and old_status != meeting.status:
                new_label = meeting.get_status_display()

                log_activity(
                    meeting.lead, "status_change",
                    f"Meeting status changed {old_label} → {new_label}",
                    model="Meeting", obj_id=meeting.id
                )
            return Response({"status": "1", "message": "Meeting updated successfully"})

        return Response({"status": "0", "message": "Update failed", "errors": serializer.errors}, status=400)

    # DELETE MEETING
    def delete(self, request, pk):
        meeting = self.get_object(pk, request.user)
        if not meeting:
            return Response({"status": "0", "message": "Meeting not found"}, status=404)
        log_activity(
            meeting.lead, "deleted",
            f"Meeting deleted: {meeting.title}",
            model="Meeting", obj_id=meeting.id
        )
        meeting.delete()
        return Response({"status": "1", "message": "Meeting deleted successfully"}, status=200)

class MeetingSummaryView(SalesPersonBaseView, APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        salesperson = self.get_salesperson(request.user)
        if not salesperson:
            return Response({"status": "0", "message": "No salesperson assigned"}, status=400)
        
        today = date.today()

        qs = Meeting.objects.filter(lead__salesperson=salesperson)
        # Counts
        total = qs.count()
        today_count = qs.filter(date=today).count()
        upcoming = qs.filter(date__gt=today).count()
        completed = qs.filter(status="completed").count()
        overdue = qs.filter(status="scheduled", date__lt=today).count()

        return Response({
            "status": "1",
            "message": "success",
            "data": {
                "total": total,
                "today": today_count,
                "upcoming": upcoming,
                "completed": completed,
                "overdue": overdue
            }
        })
    

class LeadMeetingView(SalesPersonBaseView, APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, lead_id):
        meetings = Meeting.objects.filter(lead__id=lead_id, lead__salesperson=self.get_salesperson(request.user)).order_by('-created_at')
        serializer = MeetingSerializerDisplay(meetings, many=True)
        return Response({
            "status": "1",
            "message": "success",
            "data": serializer.data
        }, status=status.HTTP_200_OK)



#display all Todays meetings 
class MeetingRemiderView(APIView):
    permission_classes = [IsAuthenticated]


    def get(self, request):
        today = date.today()
        meetings = Meeting.objects.filter(date__date=today, lead__CustomUser=request.user).order_by('date')
        # meetings = Meeting.objects.filter(date__date=today, lead__CustomUser=request.user).order_by('-created_at')
        serializer = MeetingSerializerDisplay(meetings, many=True)
        return Response({
            "status": "1",
            "message": "success",
            "data": serializer.data
        }, status=status.HTTP_200_OK)


class ManualActivityLogView(SalesPersonBaseView, APIView):
    permission_classes = [IsAuthenticated]

    # CREATE MANUAL LOG
    def post(self, request):
        salesperson = self.get_salesperson(request.user)
        if not salesperson:
            return Response({"status": "0", "message": "Unauthorized"}, status=400)

        lead_id = request.data.get("lead")
        if not lead_id:
            return Response({"status": "0", "message": "Lead ID required"}, status=400)

        try:
            lead = Lead.objects.get(id=lead_id, salesperson=salesperson)
        except Lead.DoesNotExist:
            return Response({"status": "0", "message": "Lead not found"}, status=404)

        serializer = ActivityLogManualSerializer(data=request.data)
        if serializer.is_valid():
            log = serializer.save(related_model="Lead", related_id=lead.id)
            return Response({"status": "1", "message": "Activity added", "data": serializer.data}, status=201)

        return Response({"status": "0", "message": "Error", "errors": serializer.errors}, status=400)


class ManualActivityLogDetailView(SalesPersonBaseView, APIView):
    permission_classes = [IsAuthenticated]

    def get_object(self, pk, salesperson):
        try:
            return ActivityLog.objects.get(
                id=pk,
                lead__salesperson=salesperson,
                activity_type__in=["call", "email", "whatsapp", "quotation"]
            )
        except ActivityLog.DoesNotExist:
            return None

    # UPDATE LOG
    def patch(self, request, pk):
        salesperson = self.get_salesperson(request.user)
        log = self.get_object(pk, salesperson)

        if not log:
            return Response({"status": "0", "message": "Activity not found"}, status=404)

        serializer = ActivityLogManualSerializer(log, data=request.data, partial=True)
        if serializer.is_valid():
            serializer.save()
            return Response({"status": "1", "message": "Activity updated"})

        return Response({"status": "0", "errors": serializer.errors}, status=400)


    # DELETE LOG
    def delete(self, request, pk):
        salesperson = self.get_salesperson(request.user)
        log = self.get_object(pk, salesperson)

        if not log:
            return Response({"status": "0", "message": "Activity not found"}, status=404)

        log.delete()
        return Response({"status": "1", "message": "Activity deleted"})


class RemindersView(SalesPersonBaseView, APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        salesperson = self.get_salesperson(request.user)
        if not salesperson:
            return Response(
                {"status": "0", "message": "No salesperson assigned"},
                status=400
            )

        reminders = Reminders.objects.filter(lead__salesperson=salesperson)

        title = request.query_params.get('title')
        reminder_type = request.query_params.get('type')
        status_param = request.query_params.get('status')
        filter_by = request.query_params.get('filter_by')

        if title:
            reminders = reminders.filter(title__icontains=title)

        if reminder_type:
            reminders = reminders.filter(type=reminder_type)

        today = date.today()

        # filter_by has priority
        if filter_by:
            if filter_by == 'today':
                reminders = reminders.filter(date=today)

            elif filter_by == 'upcoming':
                reminders = reminders.filter(date__gt=today)

            elif filter_by == 'overdue':
                reminders = reminders.filter(
                    status='scheduled',
                    date__lt=today
                )

            elif filter_by == 'completed':
                reminders = reminders.filter(status='completed')

            else:
                return Response(
                    {"status": "0", "message": "Invalid filter_by value"},
                    status=400
                )
        else:
            if status_param:
                reminders = reminders.filter(status=status_param)

        reminders = reminders.order_by('-date')

        paginator = Pagination()
        paginated_reminders = paginator.paginate_queryset(reminders, request)

        if paginated_reminders is not None:

            serializer = RemindersGetSerializer(paginated_reminders, many=True)
            return paginator.get_paginated_response({
                "status": "1",
                "message": "success",
                "data": serializer.data
            })
        
        serializer = RemindersGetSerializer(reminders, many=True)
        return Response({"status": "1", "message": "success", "data": serializer.data})


    def post(self, request):
        salesperson = self.get_salesperson(request.user)
        if not salesperson:
            return Response({"status": "0", "message": "No salesperson assigned"}, status=400)

        lead_id = request.data.get('lead')
        if not lead_id:
            return Response({"status": "0", "message": "Lead ID is required"}, status=400)

        try:
            lead = Lead.objects.get(id=lead_id)
            if lead.CustomUser != request.user and lead.salesperson != salesperson:
                return Response({"status": "0", "message": "You do not have permission to create a reminder for this lead"}, status=403)
        except Lead.DoesNotExist:
            return Response({"status": "0", "message": "Lead not found"}, status=404)

        serializer = RemindersSerializer(data=request.data, context={'request': request})
        if serializer.is_valid():
            serializer.save()
            return Response({"status": "1", "message": "Reminder created successfully", "data": serializer.data}, status=201)
        return Response({"status": "0", "message": "Reminder creation failed", "errors": serializer.errors}, status=400)


class RemindersDetailView(SalesPersonBaseView, APIView):
    permission_classes = [IsAuthenticated]


    def get_object(self, pk, salesperson):
        try:
            return Reminders.objects.get(pk=pk, lead__salesperson=salesperson)
        except Reminders.DoesNotExist:
            return None

    def get(self, request, pk):
        salesperson = self.get_salesperson(request.user)
        if not salesperson:
            return Response({"status": "0", "message": "Unauthorized"}, status=400)

        reminder = self.get_object(pk, salesperson)
        if not reminder:
            return Response({"status": "0", "message": "Reminder not found"}, status=404)

        serializer = RemindersGetSerializer(reminder)
        return Response({"status": "1", "message": "success", "data": serializer.data})

    def patch(self, request, pk):
        salesperson = self.get_salesperson(request.user)
        if not salesperson:
            return Response({"status": "0", "message": "Unauthorized"}, status=400)

        reminder = self.get_object(pk, salesperson)
        if not reminder:
            return Response({"status": "0", "message": "Reminder not found"}, status=404)

        serializer = RemindersSerializer(reminder, data=request.data, partial=True, context={'request': request})
        if serializer.is_valid():
            serializer.save()
            return Response({"status": "1", "message": "Reminder updated", "data": serializer.data})
        return Response({"status": "0", "message": "Update failed", "errors": serializer.errors}, status=400)

    def delete(self, request, pk):
        salesperson = self.get_salesperson(request.user)
        if not salesperson:
            return Response({"status": "0", "message": "Unauthorized"}, status=400)

        reminder = self.get_object(pk, salesperson)
        if not reminder:
            return Response({"status": "0", "message": "Reminder not found"}, status=404)

        reminder.delete()
        return Response({"status": "1", "message": "Reminder deleted"}, status=200)


# list all reminders for a lead
class LeadRemindersView(SalesPersonBaseView, APIView):
    permission_classes = [IsAuthenticated]


    def get(self, request, lead_id):
        reminders = Reminders.objects.filter(lead__id=lead_id, lead__salesperson=self.get_salesperson(request.user)).order_by('-date')
        serializer = RemindersSerializer(reminders, many=True)
        return Response({"status": "1", "message": "success", "data": serializer.data})


class RemindersSummaryView(SalesPersonBaseView, APIView):
    permission_classes = [IsAuthenticated]


    def get(self, request):
        salesperson = self.get_salesperson(request.user)
        if not salesperson:
            return Response({"status": "0", "message": "No salesperson assigned"}, status=400)

        today = date.today()
        qs = Reminders.objects.filter(lead__salesperson=salesperson)

        total = qs.count()
        today_count = qs.filter(date=today).count()
        upcoming = qs.filter(date__gt=today).count()
        completed = qs.filter(status='completed').count()
        overdue = qs.filter(status='scheduled', date__lt=today).count()

        return Response({
            "status": "1",
            "message": "success",
            "data": {
                "total": total,
                "today": today_count,
                "upcoming": upcoming,
                "completed": completed,
                "overdue": overdue
            }
        })


#Dashboard BDE ---------

from datetime import date, timedelta, datetime
from django.db.models import Count
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated

class BDEDashboardView(SalesPersonBaseView, APIView):
    permission_classes = [IsAuthenticated]


    def get(self, request):
        salesperson = self.get_salesperson(request.user)
        if not salesperson:
            return Response({"status": "0", "message": "No salesperson assigned"}, status=400)

        today = date.today()
        start_of_month = today.replace(day=1)
        start_of_week = today - timedelta(days=today.weekday())
        tomorrow = today + timedelta(days=1)

        # ================= LEADS =================
        all_leads = Lead.objects.filter(salesperson=salesperson)

        total_leads = all_leads.count()

        # Leads by status (SINGLE QUERY)
        lead_status_summary = {
            'new': 0,
            'contacted': 0,
            'follow_up': 0,
            'in_progress': 0,
            'converted': 0,
            'lost': 0,
            'rnr': 0,
            'prospects': 0,
            'details_shared': 0,
            'registration': 0,
        }

        status_counts = all_leads.values('lead_status').annotate(count=Count('id'))
        for item in status_counts:
            lead_status_summary[item['lead_status']] = item['count']

        # Leads by source (SINGLE QUERY)
        leads_by_source_qs = all_leads.values(
            'lead_source__name'
        ).annotate(count=Count('id'))

        leads_by_source_data = {
            item['lead_source__name'] or 'Unknown': item['count']
            for item in leads_by_source_qs
        }

        leads_this_month = all_leads.filter(created_at__gte=start_of_month).count()
        leads_this_week = all_leads.filter(created_at__gte=start_of_week).count()

        # ================= MEETINGS =================
        meetings_base = Meeting.objects.filter(
            lead__salesperson=salesperson
        )

        meetings_today_qs = meetings_base.filter(
            date=today,
            status='scheduled'
        ).select_related('lead').order_by('time')

        meetings_data = [
            {
                "client": m.lead.company or m.lead.name,
                "time": m.time.strftime("%I:%M %p") if m.time else "N/A",
                "type": m.get_meeting_type_display(),
                "date": "Today"
            }
            for m in meetings_today_qs
        ]

        meeting_counts = meetings_base.values('status').annotate(count=Count('id'))
        meeting_summary_map = {m['status']: m['count'] for m in meeting_counts}

        total_meetings = sum(meeting_summary_map.values())
        completed_meetings = meeting_summary_map.get('completed', 0)
        upcoming_meetings = meetings_base.filter(
            date__gte=today,
            status='scheduled'
        ).count()

        meeting_summary = {
            'total': total_meetings,
            'completed': completed_meetings,
            'upcoming': upcoming_meetings,
            'today': meetings_today_qs.count(),
            'conversion_rate': f"{round((completed_meetings / total_meetings * 100), 1) if total_meetings else 0}%"
        }

        # ================= REMINDERS =================
        reminders_today = Reminders.objects.filter(
            lead__salesperson=salesperson,
            date=today,
            status='scheduled'
        ).order_by('time')

        reminders_data = []
        current_time = datetime.now().time()

        for r in reminders_today:
            if r.time and r.time > current_time:
                diff = (
                    datetime.combine(today, r.time)
                    - datetime.combine(today, current_time)
                )
                hours, remainder = divmod(diff.seconds, 3600)
                minutes = remainder // 60
                time_display = (
                    f"In {hours} hour{'s' if hours != 1 else ''}"
                    if hours > 0 else
                    f"In {minutes} minute{'s' if minutes != 1 else ''}"
                )
            else:
                time_display = "Overdue"

            reminders_data.append({
                "text": r.title,
                "time": time_display
            })

        tomorrow_reminders = Reminders.objects.filter(
            lead__salesperson=salesperson,
            date=tomorrow,
            status='scheduled'
        ).order_by('time')[:2]

        for r in tomorrow_reminders:
            reminders_data.append({
                "text": r.title,
                "time": "Tomorrow"
            })

        # ================= FOLLOW UPS =================
        all_followups = FollowUp.objects.filter(lead__salesperson=salesperson)

        followup_counts = all_followups.values('status').annotate(count=Count('id'))
        followup_status_map = {f['status']: f['count'] for f in followup_counts}

        followup_summary = {
            'total': all_followups.count(),
            'today': all_followups.filter(date=today).count(),
            'upcoming': all_followups.filter(date__gt=today).count(),
            'overdue': all_followups.filter(date__lt=today, status='new').count(),
            'completed': followup_status_map.get('completed', 0),
        }

        # ================= Attendance =================
        staff_profile = salesperson.assigned_staff
        today = timezone.localdate()

        today_attendance = DailyAttendance.objects.filter(
            staff=staff_profile,
            date=today
        ).first()

        attendance = (
            DailyAttendanceSessionDetailSerializer(today_attendance).data
            if today_attendance else None
        )
        # ================= ACTIVITY LOGS =================
        # recent_activities = ActivityLog.objects.filter(
        #     lead__salesperson=salesperson
        # ).select_related('lead').order_by('-timestamp')[:5]

        # activities_data = [
        #     {
        #         'lead_name': a.lead.name,
        #         'activity_type': a.get_activity_type_display(),
        #         'action': a.action,
        #         'timestamp': a.timestamp.strftime("%b %d, %I:%M %p")
        #     }
        #     for a in recent_activities
        # ]

        # ================= CONVERSION METRICS =================
        # converted = lead_status_summary['converted']
        # lost = lead_status_summary['lost']

        # metrics = {
        #     'conversion_rate': f"{round((converted / total_leads * 100), 1) if total_leads else 0}%",
        #     'loss_rate': f"{round((lost / total_leads * 100), 1) if total_leads else 0}%",
        #     'converted_leads': converted,
        #     'lost_leads': lost,
        #     'pending_leads': total_leads - converted - lost
        # }

        return Response({
            "status": "1",
            "message": "success",
            "data": {
                "lead_overview": {
                    "total_leads": total_leads,
                    "leads_this_month": leads_this_month,
                    "leads_this_week": leads_this_week,
                    "by_status": lead_status_summary,
                    "by_source": leads_by_source_data,
                },
                "meetings": {
                    "today_list": meetings_data,
                    "summary": meeting_summary,
                },
                "reminders": reminders_data,
                "follow_ups": followup_summary,
                # "recent_activities": activities_data,
                # "conversion_metrics": metrics,
                "attendance": attendance,
            }
        })



from rest_framework.permissions import IsAuthenticated

from rest_framework.permissions import IsAuthenticated

class LeadReportAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):

        leads = Lead.objects.select_related(
            "lead_source",
            "salesperson",
            "location"
        ).prefetch_related(
            "status_history__salesperson",
            "status_history__changed_by",
            "salesperson_history__salesperson",
            "salesperson_history__previous_salesperson",
            "salesperson_history__assigned_by",
        ).all()

        # -----------------------------
        # GET QUERY PARAMS
        # -----------------------------
        from_date = request.GET.get("from_date")
        to_date = request.GET.get("to_date")
        lead_status = request.GET.get("lead_status")
        lead_source = request.GET.get("lead_source")
        salesperson = request.GET.get("salesperson")
        location = request.GET.get("location")
        lead_type = request.GET.get("lead_type")
        ordering = request.GET.get("ordering")
        client_name = request.GET.get("client_name")

        # -----------------------------
        # DATE FILTERING (SAFE WAY)
        # -----------------------------
        if from_date:
            parsed_from = parse_date(from_date)
            if parsed_from:
                start_datetime = make_aware(
                    datetime.combine(parsed_from, datetime.min.time())
                )
                leads = leads.filter(created_at__gte=start_datetime)

        if to_date:
            parsed_to = parse_date(to_date)
            if parsed_to:
                end_datetime = make_aware(
                    datetime.combine(parsed_to, datetime.max.time())
                )
                leads = leads.filter(created_at__lte=end_datetime)

        # -----------------------------
        # OTHER FILTERS
        # -----------------------------
        if client_name:
            leads = leads.filter(name__icontains=client_name)

        if lead_status:
            leads = leads.filter(lead_status=lead_status)

        if lead_source:
            leads = leads.filter(lead_source_id=lead_source)

        if salesperson:
            leads = leads.filter(salesperson_id=salesperson)

        if location:
            leads = leads.filter(location__name__icontains=location)

        if lead_type:
            leads = leads.filter(lead_type=lead_type)

        # -----------------------------
        # ORDERING
        # -----------------------------
        if ordering == "oldest":
            leads = leads.order_by("created_at")
        else:
            leads = leads.order_by("-created_at")

        serializer = LeadReportSerializer(leads, many=True)

        return Response({
            "count": leads.count(),
            "results": serializer.data
        })
    







from django.db.models import Count, Q, F, Value, Avg, ExpressionWrapper, DurationField

from django.db.models import Count, Q, F, Value
from django.db.models.functions import Concat

class LeadPerformanceAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):

        leads = Lead.objects.select_related(
            "salesperson",
            "lead_source",
            "location"
        ).all()

        # =========================
        # ROLE RESTRICTION
        # =========================
        if not request.user.is_staff:
            leads = leads.filter(CustomUser=request.user)

        # =========================
        # FILTERING
        # =========================

        from_date = request.GET.get("from_date")
        to_date = request.GET.get("to_date")
        search = request.GET.get("search")

        # ✅ SAFE DATE RANGE FILTER
        if from_date:
            parsed_from = parse_date(from_date)
            if parsed_from:
                start_datetime = make_aware(
                    datetime.combine(parsed_from, time.min)
                )
                leads = leads.filter(created_at__gte=start_datetime)

        if to_date:
            parsed_to = parse_date(to_date)
            if parsed_to:
                end_datetime = make_aware(
                    datetime.combine(parsed_to, time.max)
                )
                leads = leads.filter(created_at__lte=end_datetime)

        # Other filters
        if request.GET.get("lead_status"):
            leads = leads.filter(lead_status=request.GET.get("lead_status"))

        if request.GET.get("lead_source"):
            leads = leads.filter(lead_source_id=request.GET.get("lead_source"))

        if request.GET.get("salesperson"):
            leads = leads.filter(salesperson_id=request.GET.get("salesperson"))

        if request.GET.get("location"):
            leads = leads.filter(location_id=request.GET.get("location"))

        if request.GET.get("lead_type"):
            leads = leads.filter(lead_type=request.GET.get("lead_type"))

        # Global Search
        if search:
            leads = leads.filter(
                Q(name__icontains=search) |
                Q(company__icontains=search) |
                Q(phone__icontains=search) |
                Q(email__icontains=search) |
                Q(lead_number__icontains=search)
            )

        # =========================
        # KPI Aggregation
        # =========================

        kpi = leads.aggregate(
            total=Count("id"),
            converted=Count("id", filter=Q(lead_status="converted")),
            lost=Count("id", filter=Q(lead_status="lost")),
            new=Count("id", filter=Q(lead_status="new")),
            in_progress=Count("id", filter=Q(lead_status="in_progress")),
            contacted=Count("id", filter=Q(lead_status="contacted")),
            qualified=Count("id", filter=Q(lead_status="created")),
        )

        total_leads = kpi["total"] or 0
        converted = kpi["converted"] or 0

        conversion_rate = round(
            (converted / total_leads) * 100, 2
        ) if total_leads else 0

        # =========================
        # FOLLOW-UP STATS
        # =========================

        followups = FollowUp.objects.filter(lead__in=leads)

        followup_stats = followups.aggregate(
            pending=Count("id", filter=Q(status="new")),
            completed=Count("id", filter=Q(status="completed")),
        )

        # =========================
        # AVG RESPONSE TIME
        # =========================

        response_time = followups.annotate(
            response_duration=ExpressionWrapper(
                F("created_at") - F("lead__created_at"),
                output_field=DurationField()
            )
        ).aggregate(avg_time=Avg("response_duration"))

        avg_response = response_time["avg_time"]

        avg_hours = round(
            avg_response.total_seconds() / 3600, 2
        ) if avg_response else 0

        # =========================
        # SALESPERSON PERFORMANCE
        # =========================

        salesperson_data = leads.filter(
            salesperson__isnull=False
        ).annotate(
            full_name=Concat(
                F("salesperson__first_name"),
                Value(" "),
                F("salesperson__last_name")
            )
        ).values(
            "salesperson_id",
            "full_name"
        ).annotate(
            total=Count("id"),
            contacted=Count(
                "id",
                filter=Q(lead_status="contacted")
            ),
            qualified=Count(
                "id",
                filter=Q(lead_status="created")
            ),
            converted=Count(
                "id",
                filter=Q(lead_status="converted")
            ),
        ).order_by("-total")

        salesperson_list = list(salesperson_data)

        # Calculate conversion rate
        for sp in salesperson_list:
            sp["conversion_rate"] = round(
                (sp["converted"] / sp["total"]) * 100, 2
            ) if sp["total"] else 0

            sp["leads"] = []

        # --------------------------------
        # FETCH ACTUAL LEAD DETAILS
        # --------------------------------

        salesperson_leads = list(
            leads.filter(
                salesperson__isnull=False
            ).select_related(
                "salesperson",
                "lead_source",
                "location"
            ).order_by("-created_at")
        )

        lead_serializer = LeadPerformanceDetailSerializer(
            salesperson_leads,
            many=True
        )

        # --------------------------------
        # GROUP LEADS BY SALESPERSON
        # --------------------------------

        salesperson_map = {
            sp["salesperson_id"]: sp
            for sp in salesperson_list
        }

        for lead, lead_data in zip(
            salesperson_leads,
            lead_serializer.data
        ):
            salesperson_id = lead.salesperson_id

            if salesperson_id in salesperson_map:
                salesperson_map[salesperson_id]["leads"].append(
                    lead_data
                )


        # =========================
        # FINAL RESPONSE
        # =========================

        return Response({
            "total_leads": total_leads,
            "contacted": kpi["contacted"],
            "qualified": kpi["qualified"],
            "converted_leads": converted,
            "lost_leads": kpi["lost"],
            "new_leads": kpi["new"],
            "in_progress_leads": kpi["in_progress"],
            "conversion_rate": conversion_rate,
            "follow_up_pending": followup_stats["pending"],
            "follow_up_completed": followup_stats["completed"],
            "avg_response_time_hours": avg_hours,
            "salesperson_performance": salesperson_list
        })

class LeadSourceReportAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):

        # --------------------------------
        # BASE QUERYSET
        # --------------------------------

        leads = Lead.objects.all()

        if not request.user.is_superuser:
            leads = leads.filter(CustomUser=request.user)

        # --------------------------------
        # FILTERS
        # --------------------------------

        from_date = request.GET.get('from_date')
        to_date = request.GET.get('to_date')
        location = request.GET.get('location')
        salesperson = request.GET.get('salesperson')
        lead_status = request.GET.get('lead_status')
        lead_source = request.GET.get('lead_source')

        if from_date:
            parsed_from = parse_date(from_date)

            if parsed_from:
                start_datetime = timezone.make_aware(
                    datetime.combine(parsed_from, time.min),
                    timezone.get_current_timezone()
                )

                leads = leads.filter(
                    created_at__gte=start_datetime
                )

        if to_date:
            parsed_to = parse_date(to_date)

            if parsed_to:
                end_datetime = timezone.make_aware(
                    datetime.combine(parsed_to, time.max),
                    timezone.get_current_timezone()
                )

                leads = leads.filter(
                    created_at__lte=end_datetime
                )

        if location:
            leads = leads.filter(location_id=location)

        if salesperson:
            leads = leads.filter(salesperson_id=salesperson)

        if lead_status:
            leads = leads.filter(lead_status=lead_status)

        if lead_source:
            leads = leads.filter(lead_source_id=lead_source)

        # --------------------------------
        # OPTIMIZE QUERY
        # --------------------------------

        leads = leads.select_related(
            'lead_source',
            'salesperson',
            'location',
            'course',
        ).order_by('-created_at')

        # --------------------------------
        # OVERALL STATISTICS
        # --------------------------------

        overall_stats = leads.aggregate(
            total_leads=Count('id'),
            total_converted=Count(
                'id',
                filter=Q(lead_status='converted')
            ),
        )

        overall_total = overall_stats['total_leads'] or 0
        overall_converted = overall_stats['total_converted'] or 0

        overall_conversion_rate = (
            round((overall_converted / overall_total) * 100, 2)
            if overall_total else 0
        )

        # --------------------------------
        # SOURCE-WISE SUMMARY
        # --------------------------------

        source_data = (
            leads
            .filter(lead_source__isnull=False)
            .values(
                'lead_source_id',
                'lead_source__name'
            )
            .annotate(
                total_leads=Count('id'),

                converted=Count(
                    'id',
                    filter=Q(lead_status='converted')
                ),

                lost=Count(
                    'id',
                    filter=Q(lead_status='lost')
                ),

                new=Count(
                    'id',
                    filter=Q(lead_status='new')
                ),

                in_progress=Count(
                    'id',
                    filter=Q(lead_status='in_progress')
                ),
            )
            .order_by('-total_leads')
        )

        source_list = []

        for item in source_data:

            total = item['total_leads']
            converted = item['converted']

            conversion_rate = (
                round((converted / total) * 100, 2)
                if total else 0
            )

            source_list.append({
                'source_id': item['lead_source_id'],
                'source_name': item['lead_source__name'],
                'total_leads': total,
                'converted': converted,
                'lost': item['lost'],
                'new': item['new'],
                'in_progress': item['in_progress'],
                'conversion_rate': conversion_rate,
            })

        # --------------------------------
        # ACTUAL LEAD RECORDS
        # --------------------------------

        lead_serializer = LeadSourceReportSerializer(
            leads,
            many=True
        )

        # --------------------------------
        # RESPONSE
        # --------------------------------

        return Response({

            'overall': {
                'total_leads': overall_total,
                'converted': overall_converted,
                'conversion_rate': overall_conversion_rate,
            },

            'source_performance': source_list,

            'total_records': overall_total,

            'leads': lead_serializer.data,

        })


# class LeadSourceReportAPIView(APIView):
#     permission_classes = [IsAuthenticated]

#     def get(self, request):

#         # -------------------------
#         # BASE QUERYSET
#         # -------------------------
#         leads = Lead.objects.all()

#         if not request.user.is_superuser:
#             leads = leads.filter(CustomUser=request.user)

#         # -------------------------
#         # FILTERS
#         # -------------------------
#         from_date = request.GET.get("from_date")
#         to_date = request.GET.get("to_date")
#         location = request.GET.get("location")
#         salesperson = request.GET.get("salesperson")
#         lead_status = request.GET.get("lead_status")
#         lead_source = request.GET.get("lead_source")

#         if from_date:
#             parsed_from = parse_date(from_date)
#             if parsed_from:
#                 start_datetime = make_aware(datetime.combine(parsed_from, datetime.min.time()))
#                 leads = leads.filter(created_at__gte=start_datetime)

#         if to_date:
#             parsed_to = parse_date(to_date)
#             if parsed_to:
#                 end_datetime = make_aware(datetime.combine(parsed_to, datetime.max.time()))
#                 leads = leads.filter(created_at__lte=end_datetime)

#         if location:
#             leads = leads.filter(location_id=location)

#         if salesperson:
#             leads = leads.filter(salesperson_id=salesperson)

#         if lead_status:
#             leads = leads.filter(lead_status=lead_status)

#         if lead_source:
#             leads = leads.filter(lead_source_id=lead_source)

#         # -------------------------
#         # GROUP BY LEAD SOURCE
#         # -------------------------
#         source_data = (
#             leads
#             .filter(lead_source__isnull=False)
#             .values(
#                 "lead_source_id",
#                 "lead_source__name"
#             )
#             .annotate(
#                 total_leads=Count("id"),
#                 converted=Count("id", filter=Q(lead_status="converted")),
#                 lost=Count("id", filter=Q(lead_status="lost")),
#                 new=Count("id", filter=Q(lead_status="new")),
#                 in_progress=Count("id", filter=Q(lead_status="in_progress")),
#             )
#             .order_by("-total_leads")
#         )

#         source_list = []

#         for item in source_data:
#             total = item["total_leads"]
#             converted = item["converted"]

#             conversion_rate = round((converted / total) * 100, 2) if total > 0 else 0

#             source_list.append({
#                 "source_id": item["lead_source_id"],
#                 "source_name": item["lead_source__name"],
#                 "total_leads": total,
#                 "converted": converted,
#                 "lost": item["lost"],
#                 "new": item["new"],
#                 "in_progress": item["in_progress"],
#                 "conversion_rate": conversion_rate,
#             })

#         # -------------------------
#         # OVERALL STATS (Optimized)
#         # -------------------------
#         overall_stats = leads.aggregate(
#             total_leads=Count("id"),
#             total_converted=Count("id", filter=Q(lead_status="converted")),
#         )

#         overall_total = overall_stats["total_leads"] or 0
#         overall_converted = overall_stats["total_converted"] or 0

#         overall_conversion_rate = (
#             round((overall_converted / overall_total) * 100, 2)
#             if overall_total > 0 else 0
#         )

#         # -------------------------
#         # RESPONSE
#         # -------------------------
#         return Response({
#             "overall": {
#                 "total_leads": overall_total,
#                 "converted": overall_converted,
#                 "conversion_rate": overall_conversion_rate,
#             },
#             "source_performance": source_list
#         })
    


from hr_section.models import Enquiry
from django.db.models.functions import TruncMonth

class EnquiryReportAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):

        enquiries = Enquiry.objects.all()

        from_date = request.GET.get("from_date")
        to_date = request.GET.get("to_date")
        status = request.GET.get("status")
        search = request.GET.get("search")

        # ✅ SAFE DATETIME RANGE FILTER
        if from_date:
            parsed_from = parse_date(from_date)
            if parsed_from:
                start_datetime = make_aware(
                    datetime.combine(parsed_from, time.min)
                )
                enquiries = enquiries.filter(created_at__gte=start_datetime)

        if to_date:
            parsed_to = parse_date(to_date)
            if parsed_to:
                end_datetime = make_aware(
                    datetime.combine(parsed_to, time.max)
                )
                enquiries = enquiries.filter(created_at__lte=end_datetime)

        if status:
            enquiries = enquiries.filter(status=status)

        if search:
            enquiries = enquiries.filter(
                Q(first_name__icontains=search) |
                Q(last_name__icontains=search) |
                Q(email__icontains=search) |
                Q(phone__icontains=search) |
                Q(message__icontains=search)
            )

        enquiries = enquiries.order_by("-created_at")

        enquiry_list = [
            {
                "enquiry_id": enquiry.id,
                "date": enquiry.created_at.date(),
                "client_name": f"{enquiry.first_name} {enquiry.last_name or ''}".strip(),
                "email": enquiry.email,
                "phone": enquiry.phone,
                "message": enquiry.message,
                "status": enquiry.status,
            }
            for enquiry in enquiries
        ]

        return Response({
            "total_records": enquiries.count(),
            "enquiries": enquiry_list
        })


from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from django.db.models import Q, F, Value
from django.db.models.functions import Concat
from django.utils.dateparse import parse_date

class FollowUpReportAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):

        followups = FollowUp.objects.select_related(
            "lead",
            "lead__salesperson"
        )

        # 🔒 Restrict non-admin users
        if not request.user.is_staff:
            followups = followups.filter(lead__CustomUser=request.user)

        # -------------------------
        # FILTER PARAMETERS
        # -------------------------
        from_date = request.GET.get("from_date")
        to_date = request.GET.get("to_date")
        status = request.GET.get("status")
        salesperson = request.GET.get("salesperson")
        lead = request.GET.get("lead")
        search = request.GET.get("search")

        # -------------------------
        # DATE FILTER
        # -------------------------
        if from_date:
            followups = followups.filter(date__gte=parse_date(from_date))

        if to_date:
            followups = followups.filter(date__lte=parse_date(to_date))

        # -------------------------
        # FIELD FILTERS
        # -------------------------
        if status:
            followups = followups.filter(status=status)

        if salesperson:
            followups = followups.filter(lead__salesperson_id=salesperson)

        if lead:
            followups = followups.filter(lead_id=lead)

        # -------------------------
        # GLOBAL SEARCH
        # -------------------------
        if search:
            followups = followups.filter(
                Q(lead__name__icontains=search) |
                Q(lead__lead_number__icontains=search) |
                Q(notes__icontains=search) |
                Q(title__icontains=search)
            )

        # -------------------------
        # RESPONSE DATA FORMAT
        # -------------------------
        data = followups.annotate(
            lead_display=Concat(
                F("lead__lead_number"),
                Value(" - "),
                F("lead__name")
            ),
            salesperson_name=Concat(
                F("lead__salesperson__first_name"),
                Value(" "),
                F("lead__salesperson__last_name")
            )
        ).values(
            "id",
            "lead_display",
            "title",
            "date",
            "time",
            "status",
            "notes",
            "salesperson_name"
        ).order_by("-date", "-time")

        return Response({
            "total_followups": followups.count(),
            "completed": followups.filter(status="completed").count(),
            "pending": followups.filter(status="new").count(),
            "results": data
        })



class SalespersonLeadReportAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):

        leads = Lead.objects.select_related("salesperson")

        # -----------------------------------
        # RESTRICT NON-ADMIN USERS
        # -----------------------------------
        if not request.user.is_staff:
            leads = leads.filter(CustomUser=request.user)

        # -----------------------------------
        # FILTER PARAMETERS
        # -----------------------------------
        salesperson_id = request.GET.get("salesperson_id")
        salesperson_name = request.GET.get("salesperson_name")
        lead_status = request.GET.get("lead_status")
        lead_source = request.GET.get("lead_source")
        location = request.GET.get("location")
        from_date = request.GET.get("from_date")
        to_date = request.GET.get("to_date")

        # -----------------------------------
        # APPLY FILTERS
        # -----------------------------------

        if salesperson_id:
            leads = leads.filter(salesperson_id=salesperson_id)

        if salesperson_name:
            leads = leads.filter(
                Q(salesperson__first_name__icontains=salesperson_name) |
                Q(salesperson__last_name__icontains=salesperson_name)
            )

        if lead_status:
            leads = leads.filter(lead_status=lead_status)

        if lead_source:
            leads = leads.filter(lead_source_id=lead_source)

        if location:
            leads = leads.filter(location_id=location)

        if from_date:
            leads = leads.filter(created_at__date__gte=parse_date(from_date))

        if to_date:
            leads = leads.filter(created_at__date__lte=parse_date(to_date))

        # -----------------------------------
        # GROUP BY SALESPERSON
        # -----------------------------------
        report = leads.filter(
            salesperson__isnull=False
        ).annotate(
            full_name=Concat(
                F("salesperson__first_name"),
                Value(" "),
                F("salesperson__last_name")
            )
        ).values(
            "salesperson_id",
            "full_name"
        ).annotate(
            total_leads=Count("id"),
            new=Count("id", filter=Q(lead_status="new")),
            contacted=Count("id", filter=Q(lead_status="contacted")),
            follow_up=Count("id", filter=Q(lead_status="follow_up")),
            in_progress=Count("id", filter=Q(lead_status="in_progress")),
            converted=Count("id", filter=Q(lead_status="converted")),
            lost=Count("id", filter=Q(lead_status="lost")),
        ).order_by("-total_leads")

        result = []

        for row in report:
            result.append({
                "salesperson_id": row["salesperson_id"],
                "salesperson": row["full_name"].strip(),
                "total_leads": row["total_leads"],
                "new": row["new"],
                "contacted": row["contacted"],
                "follow_up": row["follow_up"],
                "in_progress": row["in_progress"],
                "converted": row["converted"],
                "lost": row["lost"],
            })

        return Response(result)


    # Today activity shedule


class DailyActivityView(SalesPersonBaseView, APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):

        salesperson = self.get_salesperson(request.user)
        if not salesperson:
            return Response(
                {"status": "0", "message": "No salesperson assigned"},
                status=400
            )

        to_date = request.query_params.get("date")
        status_filter = request.query_params.get("status")
        search = request.query_params.get("search")

        # -------- Date Handling --------

        if to_date:
            to_date = parse_date(to_date)
            if not to_date:
                return Response(
                    {"status": "0", "message": "Invalid date format. Use YYYY-MM-DD."},
                    status=400
                )
        else:
            to_date = date.today()

        today = date.today()

        # -------- Base Querysets (Used for counts) --------

        base_followups = FollowUp.objects.filter(
            lead__salesperson=salesperson,
            date=to_date
        )

        base_meetings = Meeting.objects.filter(
            lead__salesperson=salesperson,
            date=to_date
        )

        base_reminders = Reminders.objects.filter(
            lead__salesperson=salesperson,
            date=to_date
        )

        # -------- Search Filter --------

        if search:
            base_followups = base_followups.filter(
                Q(lead__name__icontains=search)
            )

            base_meetings = base_meetings.filter(
                Q(lead__name__icontains=search)
            )

            base_reminders = base_reminders.filter(
                Q(lead__name__icontains=search)
            )

        # -------- Activity Counts --------

        calls_count = base_followups.filter(types__contains=["call"]).count()

        mails_count = base_reminders.filter(type="email").count()

        meetings_count = base_meetings.count()

        completed_count = (
            base_followups.filter(status="completed").count()
            + base_meetings.filter(status="completed").count()
            + base_reminders.filter(status="completed").count()
        )

        overdue_count = (
            FollowUp.objects.filter(
                lead__salesperson=salesperson,
                date__lt=today
            ).exclude(status="completed").count()
            +
            Reminders.objects.filter(
                lead__salesperson=salesperson,
                date__lt=today
            ).exclude(status="completed").count()
        )

        all_activity = (
            base_followups.count()
            + base_meetings.count()
            + base_reminders.count()
        )

        # -------- Filtered Querysets (for response list) --------

        followups = base_followups
        meetings = base_meetings
        reminders = base_reminders

        if status_filter == "completed":
            followups = followups.filter(status="completed")
            meetings = meetings.filter(status="completed")
            reminders = reminders.filter(status="completed")

        elif status_filter == "overdue":
            followups = FollowUp.objects.filter(
                lead__salesperson=salesperson,
                date__lt=today
            ).exclude(status="completed")

            meetings = Meeting.objects.filter(
                lead__salesperson=salesperson,
                date__lt=today
            ).exclude(status="completed")

            reminders = Reminders.objects.filter(
                lead__salesperson=salesperson,
                date__lt=today
            ).exclude(status="completed")

        # -------- Serializers --------

        followup_serializer = FollowUpSerializer(followups.order_by("time"), many=True)
        meeting_serializer = MeetingSerializerDisplay(meetings.order_by("time"), many=True)
        reminder_serializer = RemindersGetSerializer(reminders.order_by("time"), many=True)

        # -------- Response --------

        return Response({
            "status": "1",
            "message": "success",
            "activity_counts": {
                "all_activity": all_activity,
                "calls": calls_count,
                "meetings": meetings_count,
                "mails": mails_count,
                "completed": completed_count,
                "overdue": overdue_count
            },
            "data": {
                "followups": followup_serializer.data,
                "meetings": meeting_serializer.data,
                "reminders": reminder_serializer.data
            }
        })



class NotificationListAPIView(APIView):

    permission_classes = [IsAuthenticated]

    def get(self, request):

        notifications = Notification.objects.filter(
            user=request.user
        ).select_related(
            "followup",
            "followup__lead",
            "lead",
            "lead__course",
            "lead__location",
            "lead__lead_source",
        )

        unread_only = request.query_params.get("unread")

        if unread_only == "true":
            notifications = notifications.filter(is_read=False)

        serializer = NotificationSerializer(
            notifications,
            many=True
        )

        return Response({
            "status": "1",
            "message": "Notifications fetched successfully",
            "unread_count": Notification.objects.filter(
                user=request.user,
                is_read=False
            ).count(),
            "data": serializer.data
        })


class UnreadNotificationCountAPIView(APIView):

    permission_classes = [IsAuthenticated]

    def get(self, request):

        count = Notification.objects.filter(
            user=request.user,
            is_read=False
        ).count()

        return Response({
            "status": "1",
            "unread_count": count
        })


class MarkNotificationReadAPIView(APIView):

    permission_classes = [IsAuthenticated]

    def patch(self, request, pk):

        notification = Notification.objects.filter(
            id=pk,
            user=request.user
        ).first()

        if not notification:
            return Response({
                "status": "0",
                "message": "Notification not found"
            }, status=status.HTTP_404_NOT_FOUND)

        notification.is_read = True
        notification.save(update_fields=["is_read"])

        return Response({
            "status": "1",
            "message": "Notification marked as read"
        })


class MarkAllNotificationsReadAPIView(APIView):

    permission_classes = [IsAuthenticated]

    def patch(self, request):

        updated_count = Notification.objects.filter(
            user=request.user,
            is_read=False
        ).update(is_read=True)

        return Response({
            "status": "1",
            "message": "All notifications marked as read",
            "updated_count": updated_count
        })


def build_grouped_lead_report(
    request,
    *,
    group_filter,
    group_fields,
    summary_key,
    row_mapper,
):
    """
    Shared report builder for grouped lead reports (by Location, CampaignReference, etc.)
    following the same overall + breakdown + leads contract as LeadSourceReportAPIView.
    """
    leads = Lead.objects.all()
    if not (request.user.is_superuser or request.user.is_staff):
        leads = leads.filter(CustomUser=request.user)

    from_date = request.GET.get("from_date")
    to_date = request.GET.get("to_date")
    location = request.GET.get("location") or request.GET.get("location_id")
    salesperson = request.GET.get("salesperson") or request.GET.get("salesperson_id")
    lead_status = request.GET.get("lead_status")
    lead_source = request.GET.get("lead_source") or request.GET.get("source")
    campaign_reference = request.GET.get("campaign_reference") or request.GET.get("campaign_reference_id")
    lead_category = request.GET.get("lead_category")
    priority_status = request.GET.get("priority_status") or request.GET.get("priority")
    lead_type = request.GET.get("lead_type")

    if from_date:
        parsed_from = parse_date(from_date)
        if parsed_from:
            start_datetime = make_aware(datetime.combine(parsed_from, time.min))
            leads = leads.filter(created_at__gte=start_datetime)

    if to_date:
        parsed_to = parse_date(to_date)
        if parsed_to:
            end_datetime = make_aware(datetime.combine(parsed_to, time.max))
            leads = leads.filter(created_at__lte=end_datetime)

    leads = apply_lead_priority_and_category_filters(
        leads,
        priority_status=priority_status,
        lead_category=lead_category,
    )

    if location:
        leads = leads.filter(location_id=location)
    if salesperson:
        leads = leads.filter(salesperson_id=salesperson)
    if lead_status:
        leads = leads.filter(lead_status=lead_status)
    if lead_source:
        leads = leads.filter(lead_source_id=lead_source)
    if campaign_reference:
        leads = leads.filter(campaign_reference_id=campaign_reference)
    if lead_type:
        leads = leads.filter(lead_type=lead_type)

    leads = leads.select_related(
        "lead_source",
        "campaign_reference",
        "salesperson",
        "location",
        "course",
    ).order_by("-created_at", "-id")

    overall_stats = leads.aggregate(
        total_leads=Count("id"),
        total_converted=Count("id", filter=Q(lead_status="converted")),
    )
    overall_total = overall_stats["total_leads"] or 0
    overall_converted = overall_stats["total_converted"] or 0
    overall_conversion_rate = (
        round((overall_converted / overall_total) * 100, 2)
        if overall_total
        else 0
    )

    grouped_qs = (
        leads.filter(**group_filter)
        .values(*group_fields)
        .annotate(
            total_leads=Count("id"),
            converted=Count("id", filter=Q(lead_status="converted")),
            lost=Count("id", filter=Q(lead_status="lost")),
            new=Count("id", filter=Q(lead_status="new")),
            in_progress=Count("id", filter=Q(lead_status="in_progress")),
        )
        .order_by("-total_leads")
    )

    summary_rows = []
    for item in grouped_qs:
        total = item["total_leads"]
        converted = item["converted"]
        conversion_rate = round((converted / total) * 100, 2) if total else 0
        summary_rows.append({
            **row_mapper(item),
            "total_leads": total,
            "converted": converted,
            "lost": item["lost"],
            "new": item["new"],
            "in_progress": item["in_progress"],
            "conversion_rate": conversion_rate,
        })

    lead_serializer = LeadSourceReportSerializer(leads, many=True)

    return Response({
        "overall": {
            "total_leads": overall_total,
            "converted": overall_converted,
            "conversion_rate": overall_conversion_rate,
        },
        summary_key: summary_rows,
        "total_records": overall_total,
        "leads": lead_serializer.data,
    })


class LocationLeadReportAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return build_grouped_lead_report(
            request,
            group_filter={"location__isnull": False},
            group_fields=["location_id", "location__name"],
            summary_key="location_performance",
            row_mapper=lambda item: {
                "location_id": item["location_id"],
                "location_name": item["location__name"],
            },
        )


class CampaignReferenceLeadReportAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return build_grouped_lead_report(
            request,
            group_filter={"campaign_reference__isnull": False},
            group_fields=[
                "campaign_reference_id",
                "campaign_reference__campaign_reference",
                "campaign_reference__source_id",
                "campaign_reference__source__name",
            ],
            summary_key="campaign_performance",
            row_mapper=lambda item: {
                "campaign_reference_id": item["campaign_reference_id"],
                "campaign_reference": item["campaign_reference__campaign_reference"],
                "source_id": item["campaign_reference__source_id"],
                "source_name": item["campaign_reference__source__name"],
            },
        )
