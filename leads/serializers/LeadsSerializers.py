from rest_framework import serializers
from ..models import *
from datetime import datetime, date
from django.utils import timezone
from accounts.serializers.serializers import SalesPersonSerializer
from accounts.models import SalesPerson, StaffProfile


class LeadDisplayFieldsMixin(serializers.Serializer):
    """Shared display label fields for lead list, detail, and dashboard serializers."""

    lead_status_display = serializers.SerializerMethodField()
    lead_category_display = serializers.SerializerMethodField()
    priority_status_display = serializers.SerializerMethodField()

    def get_lead_status_display(self, obj):
        return obj.get_lead_status_display()

    def get_lead_category_display(self, obj):
        return obj.get_lead_category_display()

    def get_priority_status_display(self, obj):
        if not obj.priority_status:
            return "Priority Pending"
        return obj.get_priority_status_display()


class LeadSerializer(LeadDisplayFieldsMixin, serializers.ModelSerializer):
    course_name = serializers.CharField(
        source='course.title',
        read_only=True,
        default=None
    )

    campaign_reference_name = serializers.CharField(
        source='campaign_reference.campaign_reference',
        read_only=True,
        default=None
    )
    campaign_reference_name = serializers.CharField(
        source='campaign_reference.campaign_reference',
        read_only=True,
        default=None
    )

    class Meta:
        model = Lead
        fields = '__all__'
        read_only_fields = [
            'CustomUser',
            'lead_type',
        ]

    def get_field_names(self, declared_fields, info):
        fields = super().get_field_names(
            declared_fields,
            info
        )

        for extra_field in ("course_name", "campaign_reference_name"):
            if extra_field not in fields:
                fields.append(extra_field)

        return fields

    def validate(self, data):

        category = data.get(
            'lead_category',
            getattr(
                self.instance,
                'lead_category',
                None
            )
        )

        detail = data.get(
            'other_category_detail',
            getattr(
                self.instance,
                'other_category_detail',
                None
            )
        )

        course = data.get(
            'course',
            getattr(
                self.instance,
                'course',
                None
            )
        )

        priority_status = data.get(
            'priority_status',
            getattr(
                self.instance,
                'priority_status',
                None
            )
        )

        hours = data.get(
            'hours',
            getattr(
                self.instance,
                'hours',
                None
            )
        )

        if 'college_name' in data and isinstance(data['college_name'], str):
            stripped_college = data['college_name'].strip()
            data['college_name'] = stripped_college or None

        college_name = data.get(
            'college_name',
            getattr(
                self.instance,
                'college_name',
                None
            )
        )

        # ----------------------------------------
        # OTHER CATEGORY VALIDATION
        # ----------------------------------------

        if category == 'other' and not detail:
            raise serializers.ValidationError({
                'other_category_detail':
                    "This field is required when category is 'Other'."
            })

        # ----------------------------------------
        # LEAD STATUS NOTE VALIDATION
        # ----------------------------------------

        lead_status = data.get(
            'lead_status',
            getattr(self.instance, 'lead_status', None)
        )

        note = data.get(
            'other_note',
            getattr(self.instance, 'note', None)
        )

        reason_note = data.get(
            'reason_note',
            getattr(self.instance, 'reason_note', None)
        )

        if lead_status == 'other' and not note:
            raise serializers.ValidationError({
                'note': 'Note is required when lead status is Other.'
            })

        if lead_status == 'lost' and not reason_note:
            raise serializers.ValidationError({
                'reason_note': 'Reason note is required when lead status is Lost.'
            })

        # ----------------------------------------
        # SOURCE VALIDATION
        # ----------------------------------------

        lead_source = data.get(
            'lead_source',
            getattr(self.instance, 'lead_source', None)
        )

        campaign_reference = data.get(
            'campaign_reference',
            getattr(self.instance, 'campaign_reference', None)
        )

        source_code = data.get(
            'source_code',
            getattr(self.instance, 'source_code', None)
        )

        source_text = data.get(
            'source_text',
            getattr(self.instance, 'source_text', None)
        )

        if campaign_reference and not lead_source:
            lead_source = campaign_reference.source
            data['lead_source'] = lead_source

        if not lead_source:
            data['campaign_reference'] = None
            data['source_code'] = None
            data['source_text'] = None
        elif campaign_reference:
            if campaign_reference.source_id != lead_source.id:
                if 'campaign_reference' not in data and 'lead_source' in data:
                    data['campaign_reference'] = None
                else:
                    raise serializers.ValidationError({
                        'campaign_reference': (
                            'Selected campaign reference does not belong to the selected lead source.'
                        )
                    })
            active_ref = data.get('campaign_reference', campaign_reference)
            if active_ref and ('campaign_reference' in data or not (source_text or '').strip()):
                if not (data.get('source_text') or '').strip():
                    data['source_text'] = active_ref.campaign_reference

        # ----------------------------------------
        # PRIORITY STATUS VALIDATION
        # ----------------------------------------
        # Priority status is supported for both Client and Intern leads.

        # ----------------------------------------
        # COURSE VALIDATION
        # ----------------------------------------

        if category != 'intern' and course:
            raise serializers.ValidationError({
                'course':
                    'Course can only be selected for intern leads.'
            })

        # ----------------------------------------
        # HOURS VALIDATION (Intern category with course)
        # ----------------------------------------
        if hours is not None:
            if category != 'intern':
                raise serializers.ValidationError({
                    'hours': 'Hours can only be set for intern leads.'
                })
            if not course:
                raise serializers.ValidationError({
                    'hours': 'Course must be selected before specifying required hours.'
                })
            if hours <= 0:
                raise serializers.ValidationError({
                    'hours': 'Hours must be a positive number greater than 0.'
                })

        # ----------------------------------------
        # COLLEGE NAME VALIDATION (Intern category only)
        # ----------------------------------------
        if category != 'intern' and college_name:
            raise serializers.ValidationError({
                'college_name': 'College name can only be set for intern leads.'
            })

        return data


def format_salesperson_history_name(salesperson, fallback_name=None):
    if salesperson:
        return f"{salesperson.first_name or ''} {salesperson.last_name or ''}".strip() or fallback_name
    return fallback_name


class LeadSalespersonHistorySerializer(serializers.ModelSerializer):
    salesperson_name = serializers.SerializerMethodField()
    previous_salesperson_name = serializers.SerializerMethodField()
    assigned_by_name = serializers.SerializerMethodField()
    assigned_date = serializers.SerializerMethodField()

    class Meta:
        model = LeadSalespersonHistory
        fields = [
            'id',
            'salesperson',
            'salesperson_name',
            'previous_salesperson',
            'previous_salesperson_name',
            'assigned_by',
            'assigned_by_name',
            'assigned_at',
            'assigned_date',
        ]

    def get_salesperson_name(self, obj):
        return format_salesperson_history_name(obj.salesperson, obj.salesperson_name)

    def get_previous_salesperson_name(self, obj):
        return format_salesperson_history_name(obj.previous_salesperson, obj.previous_salesperson_name)

    def get_assigned_by_name(self, obj):
        if obj.assigned_by:
            return obj.assigned_by.get_full_name() or obj.assigned_by.email
        return None

    def get_assigned_date(self, obj):
        if not obj.assigned_at:
            return None
        return timezone.localtime(obj.assigned_at).strftime('%Y-%m-%d')


class LeadStatusHistorySerializer(serializers.ModelSerializer):
    previous_status_display = serializers.SerializerMethodField()
    new_status_display = serializers.SerializerMethodField()
    salesperson_name = serializers.SerializerMethodField()
    changed_by_name = serializers.SerializerMethodField()
    changed_date = serializers.SerializerMethodField()

    class Meta:
        model = LeadStatusHistory
        fields = [
            'id',
            'previous_status',
            'previous_status_display',
            'new_status',
            'new_status_display',
            'salesperson',
            'salesperson_name',
            'changed_by',
            'changed_by_name',
            'note',
            'changed_at',
            'changed_date',
        ]

    def get_previous_status_display(self, obj):
        return obj.get_previous_status_display() if obj.previous_status else None

    def get_new_status_display(self, obj):
        return obj.get_new_status_display()

    def get_salesperson_name(self, obj):
        return format_salesperson_history_name(obj.salesperson, obj.salesperson_name)

    def get_changed_by_name(self, obj):
        if obj.changed_by:
            return obj.changed_by.get_full_name() or obj.changed_by.email
        return None

    def get_changed_date(self, obj):
        if not obj.changed_at:
            return None
        return timezone.localtime(obj.changed_at).strftime('%Y-%m-%d')


class LeadSerializerListDisplay(LeadDisplayFieldsMixin, serializers.ModelSerializer):
    salesperson_first_name = serializers.CharField(source='salesperson.first_name', read_only=True, default=None)
    salesperson_last_name = serializers.CharField(source='salesperson.last_name', read_only=True, default=None)
    quotation_number = serializers.CharField(source='quotation.quotation_number', read_only=True, default=None)
    qoutation_grand_total = serializers.DecimalField(source='quotation.grand_total', read_only=True, default=None, max_digits=10, decimal_places=2)
    course_name = serializers.CharField(source='course.title', read_only=True, default=None)
    lead_source_name = serializers.CharField(source='lead_source.name', read_only=True, default=None)
    campaign_reference_name = serializers.CharField(source='campaign_reference.campaign_reference', read_only=True, default=None)
    salesperson_history = LeadSalespersonHistorySerializer(many=True, read_only=True)
    status_history = LeadStatusHistorySerializer(many=True, read_only=True)
    this_month_followup_count = serializers.SerializerMethodField()
    this_month_followup_date = serializers.SerializerMethodField()
    followup_date = serializers.SerializerMethodField()
    latest_followup_date = serializers.SerializerMethodField()

    class Meta:
        model = Lead
        fields = "__all__"  # or specify the fields you want to include

    def get_field_names(self, declared_fields, info):
        fields = super().get_field_names(declared_fields, info)
        for custom_field in [
            "course_name",
            "campaign_reference_name",
            "salesperson_history",
            "status_history",
            "this_month_followup_count",
            "this_month_followup_date",
            "followup_date",
            "latest_followup_date",
        ]:
            if custom_field not in fields:
                fields.append(custom_field)
        return fields

    def get_this_month_followup_count(self, obj):
        if hasattr(obj, 'this_month_followup_count'):
            return obj.this_month_followup_count
        today = timezone.localdate()
        return obj.follow_ups.filter(date__year=today.year, date__month=today.month).count()

    def get_this_month_followup_date(self, obj):
        if hasattr(obj, 'this_month_followup_date'):
            val = obj.this_month_followup_date
            return val.strftime('%Y-%m-%d') if val else None
        today = timezone.localdate()
        latest = obj.follow_ups.filter(date__year=today.year, date__month=today.month).order_by('-date').first()
        return latest.date.strftime('%Y-%m-%d') if latest and latest.date else None

    def get_latest_followup_date(self, obj):
        if hasattr(obj, 'latest_followup_date'):
            val = obj.latest_followup_date
            return val.strftime('%Y-%m-%d') if val else None
        latest = obj.follow_ups.order_by('-date').first()
        return latest.date.strftime('%Y-%m-%d') if latest and latest.date else None

    def get_followup_date(self, obj):
        return self.get_this_month_followup_date(obj) or self.get_latest_followup_date(obj)


class LeadSerializerDetailDisplay(LeadDisplayFieldsMixin, serializers.ModelSerializer):
    salesperson_detail = SalesPersonSerializer(source='salesperson', read_only=True, default=None)
    salesperson_history = LeadSalespersonHistorySerializer(many=True, read_only=True)
    status_history = LeadStatusHistorySerializer(many=True, read_only=True)
    location_name = serializers.CharField(source='location.name', read_only=True, default=None)
    quotation = serializers.CharField(source='quotation.quotation_number', read_only=True, default=None)
    lead_source_name = serializers.CharField(source='lead_source.name', read_only=True, default=None)
    campaign_reference_name = serializers.CharField(source='campaign_reference.campaign_reference', read_only=True, default=None)
    course_name = serializers.CharField(source='course.title', read_only=True, default=None)
    this_month_followup_count = serializers.SerializerMethodField()
    this_month_followup_date = serializers.SerializerMethodField()
    followup_date = serializers.SerializerMethodField()
    latest_followup_date = serializers.SerializerMethodField()

    class Meta:
        model = Lead
        fields = '__all__' 

    def get_field_names(self, declared_fields, info):
        fields = super().get_field_names(declared_fields, info)
        for custom_field in [
            "course_name",
            "campaign_reference_name",
            "this_month_followup_count",
            "this_month_followup_date",
            "followup_date",
            "latest_followup_date",
            "salesperson_history",
            "status_history",
        ]:
            if custom_field not in fields:
                fields.append(custom_field)
        return fields

    def get_this_month_followup_count(self, obj):
        if hasattr(obj, 'this_month_followup_count'):
            return obj.this_month_followup_count
        today = timezone.localdate()
        return obj.follow_ups.filter(date__year=today.year, date__month=today.month).count()

    def get_this_month_followup_date(self, obj):
        if hasattr(obj, 'this_month_followup_date'):
            val = obj.this_month_followup_date
            return val.strftime('%Y-%m-%d') if val else None
        today = timezone.localdate()
        latest = obj.follow_ups.filter(date__year=today.year, date__month=today.month).order_by('-date').first()
        return latest.date.strftime('%Y-%m-%d') if latest and latest.date else None

    def get_latest_followup_date(self, obj):
        if hasattr(obj, 'latest_followup_date'):
            val = obj.latest_followup_date
            return val.strftime('%Y-%m-%d') if val else None
        latest = obj.follow_ups.order_by('-date').first()
        return latest.date.strftime('%Y-%m-%d') if latest and latest.date else None

    def get_followup_date(self, obj):
        return self.get_this_month_followup_date(obj) or self.get_latest_followup_date(obj)


class FollowUpSerializer(serializers.ModelSerializer):
    lead_name = serializers.CharField(source='lead.name', read_only=True)
    lead_phone = serializers.CharField(source='lead.phone', read_only=True)
    lead_email = serializers.CharField(source='lead.email', read_only=True)
    lead_company = serializers.CharField(source='lead.company', read_only=True)
    class Meta:
        model = FollowUp
        fields = '__all__'
        read_only_fields = ['id', 'created_at']
    def validate_types(self, value):
        allowed = ["call", "meeting", "email", "whatsapp"]

        if not isinstance(value, list):
            raise serializers.ValidationError("types must be a list")

        for v in value:
            if v not in allowed:
                raise serializers.ValidationError(f"Invalid type value: {v}")

        return value

class MeetingSerializer(serializers.ModelSerializer):
    date = serializers.DateField()
    time = serializers.TimeField()

    class Meta:
        model = Meeting
        fields = [
            'id', 'lead', 'title', 'meeting_type', 'meeting_place',
            'description', 'additional_notes', 'status', 'date', 'time',
        ]



class MeetingSerializerDisplay(serializers.ModelSerializer):
    lead_name = serializers.CharField(source='lead.name', read_only=True)
    lead_id = serializers.IntegerField(source='lead.id', read_only=True)
    phone = serializers.CharField(source='lead.phone', read_only=True)
    status = serializers.SerializerMethodField()
    lead_email = serializers.CharField(source='lead.email', read_only=True)
    lead_company = serializers.CharField(source='lead.company', read_only=True)

    class Meta:
        model = Meeting
        fields = [
            'id', 'lead_name', 'lead_id', 'title', 'meeting_type',
            'meeting_place', 'description','additional_notes', 'date', 'time',
            'status', 'phone', 'lead_email', 'lead_company'
        ]


    def get_status(self, obj):
        return obj.get_status_display()

class ActivityLogManualSerializer(serializers.ModelSerializer):
    activity_type_display = serializers.SerializerMethodField(read_only=True)
    class Meta:
        model = ActivityLog
        fields = [
            "id",
            "lead",
            "activity_type",
            "action",
            "related_model",
            "related_id",
            "timestamp",
            "activity_type_display"
        ]

    def validate(self, data):
        # Only allow manual types
        manual_types = ["call", "email", "whatsapp", "quotation"]
        if data["activity_type"] not in manual_types:
            raise serializers.ValidationError("Only manual types allowed here.")
        return data

    def get_activity_type_display(self, obj):
        return obj.get_activity_type_display()
class RemindersSerializer(serializers.ModelSerializer):
    lead = serializers.PrimaryKeyRelatedField(queryset=Lead.objects.all())
    class Meta:
        model = Reminders
        fields = ['id', 'lead', 'title', 'type', 'date', 'time', 'description', 'additional_notes',  'status']


    def validate_type(self, value):
        valid_types = ['call', 'email', 'meeting', 'whatsapp']
        if value and value not in valid_types:
            raise serializers.ValidationError(f"Type must be one of: {', '.join(valid_types)}")
        return value

    def validate(self, data):
        lead = data.get('lead')
        date_val = data.get('date')
        time_val = data.get('time')

        # Required fields
        if not self.partial:
            if not data.get('title'):
                raise serializers.ValidationError({"title": "Title is required."})
            if not data.get('type'):
                raise serializers.ValidationError({"type": "Type is required."})
            if date_val is None:
                raise serializers.ValidationError({"date": "Date is required."})
            if time_val is None:
                raise serializers.ValidationError({"time": "Time is required."})

        # Ownership check: ensure the requester can create/update reminders for this lead
        request = self.context.get('request')
        if request and lead:
            user = request.user
            if not (lead.CustomUser == user or lead.salesperson and lead.salesperson.assigned_staff and lead.salesperson.assigned_staff.user == user):
                raise serializers.ValidationError({"lead": "You do not have permission for this lead."})

        return data
    
class RemindersGetSerializer(serializers.ModelSerializer):
    lead = serializers.StringRelatedField()
    lead_id = serializers.IntegerField(source='lead.id', read_only=True)
    salesperson_name = serializers.CharField(source='lead.name', read_only=True, default=None)
    salesperson_phone = serializers.CharField(source='lead.phone', read_only=True, default=None)
    salesperson_email = serializers.CharField(source='lead.email', read_only=True, default=None)
    salesperson_lead_status = serializers.CharField(source='lead.lead_status', read_only=True, default=None)
    salesperson_company = serializers.CharField(source='lead.company', read_only=True, default=None)


    class Meta:
        model = Reminders
        fields = ['id', 'lead', 'lead_id', 'title', 'type', 'date', 'time', 'description', 'additional_notes', 'status', 'salesperson_name', 'salesperson_phone',
                  'salesperson_email', 'salesperson_lead_status', 'salesperson_company']
    


from rest_framework import serializers
from leads.models import Lead

class LeadReportSerializer(serializers.ModelSerializer):
    source = serializers.CharField(source="lead_source.name", default=None)
    salesperson_name = serializers.SerializerMethodField()
    location_name = serializers.CharField(source="location.name", default=None)
    lead_status_display = serializers.CharField(source="get_lead_status_display", read_only=True)
    status_history = LeadStatusHistorySerializer(many=True, read_only=True)
    salesperson_history = LeadSalespersonHistorySerializer(many=True, read_only=True)

    class Meta:
        model = Lead
        fields = [
            "id",
            "lead_number",
            "name",
            "phone",
            "company",
            "source",
            "source_text",
            "salesperson_name",
            "notes",
            "email",
            "location_name",
            "lead_status",
            "lead_status_display",
            "lead_type",
            "created_at",
            "status_history",
            "salesperson_history",
        ]

    def get_salesperson_name(self, obj):
        if obj.salesperson:
            return f"{obj.salesperson.first_name} {obj.salesperson.last_name}"
        return None


class AcademicLeadDashboardSerializer(LeadDisplayFieldsMixin, serializers.ModelSerializer):
    course_name = serializers.CharField(
        source='course.title',
        read_only=True,
        default=None
    )

    campaign_reference_name = serializers.CharField(
        source='campaign_reference.campaign_reference',
        read_only=True,
        default=None
    )

    course_enquiry = serializers.CharField(
        source='enquiry',
        read_only=True
    )

    call_count = serializers.IntegerField(
        read_only=True
    )

    next_call_followup_date = serializers.DateField(
        read_only=True,
        allow_null=True
    )

    salesperson_name = serializers.SerializerMethodField()
    lead_source_name = serializers.SerializerMethodField()
    campaign_reference_name = serializers.CharField(
        source='campaign_reference.campaign_reference',
        read_only=True,
        default=None
    )

    class Meta:
        model = Lead
        fields = [
            'id',
            'lead_number',
            'lead_category',
            'lead_category_display',
            'name',
            'phone',
            'email',
            'company',
            'project_requirement',
            'qualification',
            'college_name',
            'add_on_course_attended',
            'expected_starting_date',
            'course',
            'course_name',
            'hours',
            'course_enquiry',
            'call_count',
            'next_call_followup_date',
            'priority_status',
            'priority_status_display',
            'lead_status',
            'lead_status_display',
            'lead_date',
            'salesperson',
            'salesperson_name',
            'lead_source',
            'lead_source_name',
            'campaign_reference',
            'campaign_reference_name',
            'source_text',
            'source_code',
            'notes',
        ]

    def get_salesperson_name(self, obj):
        if obj.salesperson:
            return f"{obj.salesperson.first_name} {obj.salesperson.last_name or ''}".strip()
        return None

    def get_lead_source_name(self, obj):
        if obj.lead_source_id and obj.lead_source:
            return obj.lead_source.name
        return None



class NotificationSerializer(serializers.ModelSerializer):

    followup_title = serializers.SerializerMethodField()
    lead_name = serializers.SerializerMethodField()
    lead_details = serializers.SerializerMethodField()

    class Meta:
        model = Notification
        fields = [
            "id",
            "title",
            "message",
            "notification_type",
            "followup",
            "followup_title",
            "lead",
            "lead_name",
            "lead_details",
            "is_read",
            "created_at",
        ]
        read_only_fields = fields

    def get_followup_title(self, obj):
        if obj.followup_id and obj.followup:
            return obj.followup.title
        return None

    def get_lead_name(self, obj):
        if obj.lead_id and obj.lead:
            return obj.lead.name
        if obj.followup_id and obj.followup and obj.followup.lead:
            return obj.followup.lead.name
        return None

    def get_lead_details(self, obj):
        from leads.notifications import serialize_assigned_lead_details

        lead_obj = obj.lead if obj.lead_id else (
            obj.followup.lead if obj.followup_id and obj.followup else None
        )
        return serialize_assigned_lead_details(lead_obj)


class LeadSourceReportSerializer(serializers.ModelSerializer):
    lead_source_name = serializers.CharField(
        source='lead_source.name',
        read_only=True,
        default=None
    )

    lead_status_display = serializers.CharField(
        source='get_lead_status_display',
        read_only=True
    )

    lead_category_display = serializers.CharField(
        source='get_lead_category_display',
        read_only=True
    )

    priority_status_display = serializers.CharField(
        source='get_priority_status_display',
        read_only=True
    )

    salesperson_first_name = serializers.CharField(
        source='salesperson.first_name',
        read_only=True,
        default=None
    )

    salesperson_last_name = serializers.CharField(
        source='salesperson.last_name',
        read_only=True,
        default=None
    )

    location_name = serializers.CharField(
        source='location.name',
        read_only=True,
        default=None
    )

    course_name = serializers.CharField(
        source='course.title',
        read_only=True,
        default=None
    )

    campaign_reference_name = serializers.CharField(
        source='campaign_reference.campaign_reference',
        read_only=True,
        default=None
    )

    class Meta:
        model = Lead
        fields = '__all__'


class LeadPerformanceDetailSerializer(serializers.ModelSerializer):

    lead_status_display = serializers.CharField(
        source='get_lead_status_display',
        read_only=True
    )

    lead_source_name = serializers.CharField(
        source='lead_source.name',
        read_only=True,
        default=None
    )

    class Meta:
        model = Lead
        fields = [
            'id',
            'lead_number',
            'name',
            'phone',
            'email',
            'company',
            'lead_status',
            'lead_status_display',
            'lead_source_name',
            'lead_date',
            'created_at',
        ]
