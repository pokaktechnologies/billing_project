from django.contrib.auth.models import User
from django.db import models
# Create your models here.
from accounts.models import  CustomUser,SalesPerson
from django.utils import timezone
from django.db.models import JSONField

from core import settings

class Lead(models.Model):
    CustomUser = models.ForeignKey(CustomUser, on_delete=models.PROTECT, related_name='leads')
    lead_type = models.CharField(
        max_length=50,
        choices=[
            ('my_lead', 'My Lead'),
            ('assigned_lead', 'Assigned Lead'),
        ],
        default='my_lead'
    )

    lead_category = models.CharField(
        max_length=50,
        choices=[
            ('client', 'Client'),
            ('intern', 'Intern'),
            ('other', 'Other'),

        ],
        default='client'
    )
    other_category_detail = models.CharField(
        max_length=100,
        blank=True,
        null=True,
        help_text="Specify details if category is 'Other'"
    )

    lead_contact = models.BooleanField(default=False)
    
    # -------------------
    # CUSTOMER DETAILS
    # -------------------
    name = models.CharField(max_length=100)  # Customer Name
    email = models.EmailField(unique=False, blank=True, null=True)  # Customer Email
    phone = models.CharField(max_length=15, unique=False, blank=True, null=True)  # Mobile
    secondary_contact = models.CharField(max_length=15, unique=False, blank=True, null=True)  # Secondary Contact
    enquiry = models.CharField(max_length=100, blank=True, null=True)  # Customer Enquiry
    project_requirement = models.TextField(blank=True, null=True)  # Project Requirement
    course = models.ForeignKey('internship.Course', on_delete=models.SET_NULL, blank=True, null=True, related_name='leads')
    hours = models.PositiveIntegerField(
        blank=True,
        null=True,
        help_text="Required training/internship hours for college internship students (e.g. 60, 120)"
    )
    qualification = models.CharField(max_length=100, blank=True, null=True)
    college_name = models.CharField(max_length=255, blank=True, null=True)
    add_on_course_attended = models.CharField(max_length=255, blank=True, null=True)
    expected_starting_date = models.DateField(blank=True, null=True)

    # -------------------
    # COMPANY DETAILS
    # -------------------
    company = models.CharField(max_length=100, blank=True, null=True)  # Company Name
    address = models.CharField(max_length=255, blank=True, null=True)  # Company Address
    location = models.ForeignKey('Location', on_delete=models.PROTECT, blank=True, null=True)  # Location
    

    # -------------------
    # LEAD DETAILS
    # -------------------
    lead_number = models.CharField(max_length=50, unique=True,null=True, blank=True)  # Lead Number
    lead_source = models.ForeignKey('Source', on_delete=models.PROTECT, blank=True, null=True)  # Lead Source
    campaign_reference = models.ForeignKey(
        'CampaignReference',
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name='leads',
    )
    source_text = models.CharField(max_length=255, blank=True, null=True)  # Additional remark
    source_code = models.CharField(max_length=100, blank=True, null=True)
    salesperson = models.ForeignKey(SalesPerson, on_delete=models.PROTECT, blank=True, null=True)
    LEAD_STATUS_CHOICES = [
        ('new', 'New'),
        ('contacted', 'Contacted'),
        ('lost', 'Lost'),
        # ('follow_up', 'Follow Up'),
        # ('created', 'Created'),
        ('in_progress', 'In Progress'),
        ('converted', 'Converted'),
        ('rnr', 'Rnr'),
        ('number_not_valid', 'Number Not Valid'),
        # ('prospects', 'Prospects'),
        ('details_shared', 'Details shared'),
        ('registration', 'Registration'),
        ('age_over', 'Age Over'),
        ('busy', 'Busy'),
        ('other_language', 'Other Language'),
        ('other', 'Other'),
    ]
    lead_status = models.CharField(
        max_length=50,
        choices=LEAD_STATUS_CHOICES,
        default='new'
    )
    priority_status = models.CharField(
        max_length=50,
        choices=[
            ('hot', 'prospects'),
            ('warm', 'Warm'),
            ('cold', 'Cold'),
        ],
        blank=True,
        null=True
    )
    notes = models.TextField(blank=True, null=True)
    lead_date = models.DateField(null=True, blank=True)
    other_note = models.TextField(blank=True, null=True)
    reason_note = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(default=timezone.now)  # Date

    def __str__(self):
        return f"{self.name} - {self.lead_number}"


class LeadSalespersonHistory(models.Model):
    """Audit trail of salesperson assignments and reassignments for a lead."""

    lead = models.ForeignKey(
        Lead,
        on_delete=models.CASCADE,
        related_name='salesperson_history',
    )
    salesperson = models.ForeignKey(
        SalesPerson,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='lead_assignment_histories',
    )
    previous_salesperson = models.ForeignKey(
        SalesPerson,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='lead_previous_assignment_histories',
    )
    salesperson_name = models.CharField(max_length=255, blank=True, null=True)
    previous_salesperson_name = models.CharField(max_length=255, blank=True, null=True)
    assigned_by = models.ForeignKey(
        CustomUser,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='lead_salesperson_assignments',
    )
    assigned_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['-assigned_at', '-id']

    def __str__(self):
        return f"{self.lead.name} -> {self.salesperson_name or 'Unassigned'} @ {self.assigned_at}"


class LeadStatusHistory(models.Model):
    """Audit trail of lead_status transitions with date, assigned salesperson, and actor."""

    lead = models.ForeignKey(
        Lead,
        on_delete=models.CASCADE,
        related_name='status_history',
    )
    previous_status = models.CharField(
        max_length=50,
        choices=Lead.LEAD_STATUS_CHOICES,
        blank=True,
        null=True,
    )
    new_status = models.CharField(
        max_length=50,
        choices=Lead.LEAD_STATUS_CHOICES,
    )
    salesperson = models.ForeignKey(
        SalesPerson,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='lead_status_histories',
    )
    salesperson_name = models.CharField(max_length=255, blank=True, null=True)
    changed_by = models.ForeignKey(
        CustomUser,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='lead_status_changes',
    )
    note = models.TextField(blank=True, null=True)
    changed_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['-changed_at', '-id']

    def __str__(self):
        return f"{self.lead.name}: {self.previous_status or 'None'} -> {self.new_status} @ {self.changed_at}"


class FollowUp(models.Model):
    FOLLOWUP_TYPES = ["call", "meeting", "email", "whatsapp"]
    lead = models.ForeignKey(Lead, on_delete=models.CASCADE, related_name='follow_ups')
    title = models.CharField(max_length=100)
    date = models.DateField()  # correct field
    time = models.TimeField()  # correct field
    status = models.CharField(
        max_length=50,
        choices=[
            ('new', 'New'),
            ('completed', 'Completed'),
        ],
        default='new'
    )
    types = JSONField(default=list)  
    notes = models.TextField(blank=True, null=True)
    additional_notes = models.TextField(blank=True, null=True)

    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Follow-up for {self.lead.name} on {self.date} at {self.time}"


class Meeting(models.Model):
    lead = models.ForeignKey(
        Lead,
        on_delete=models.CASCADE,
        related_name='meetings'
    )

    date = models.DateField(default=timezone.now)  
    time = models.TimeField(default=timezone.now) 

    title = models.CharField(max_length=100, blank=True, null=True)

    status = models.CharField(
        max_length=20,
        choices=[
            ('scheduled', 'Scheduled'),
            ('completed', 'Completed'),
            ('cancelled', 'Cancelled'),
        ],
        default='scheduled'
    )

    meeting_type = models.CharField(
        max_length=20,
        choices=[
            ('in_person', 'In Person'),
            ('video_call', 'Video Call'),
            ('phone_call', 'Phone Call'),
        ],
        default='in_person'
    )

    meeting_place = models.TextField(
        blank=True,
        null=True,
        help_text="Address for in-person or URL for online meetings"
    )
    additional_notes = models.TextField(blank=True, null=True)

    description = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        lead_display = getattr(self.lead, "name", str(self.lead))
        return f"Meeting with {lead_display} at {self.time} on {self.date}"


# marketing section
class Location(models.Model):
    name = models.CharField(max_length=100, unique=True)
    created_at = models.DateTimeField(default=timezone.now)  # Date

    def __str__(self):
        return self.name

class Source(models.Model):
    name = models.CharField(max_length=100, unique=True)
    created_at = models.DateTimeField(default=timezone.now)  # Date

    def __str__(self):
        return self.name

class Category(models.Model):
    name = models.CharField(max_length=100)
    source = models.ForeignKey(Source, on_delete=models.PROTECT, related_name="categories")
    created_at = models.DateTimeField(default=timezone.now)  # Date

    class Meta:
        unique_together = ('name', 'source')

    def __str__(self):
        return f"{self.name} ({self.source.name})"


class CampaignReference(models.Model):
    """Manual campaign reference strings grouped under a Lead Source (e.g. '4M-COURSE-25/11/202')."""

    source = models.ForeignKey(
        Source,
        on_delete=models.PROTECT,
        related_name='campaign_references',
    )
    campaign_reference = models.CharField(max_length=255)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        unique_together = ('campaign_reference', 'source')
        ordering = ['-created_at', '-id']

    def __str__(self):
        return f"{self.campaign_reference} ({self.source.name})"


# -------------------
# Daily Report (Main Entry)
# -------------------
class MarketingReport(models.Model):
    date = models.DateField()
    user = models.ForeignKey(CustomUser, on_delete=models.PROTECT, related_name="daily_reports")
    salesperson = models.ForeignKey(SalesPerson, on_delete=models.PROTECT, related_name="reports")
    source = models.ForeignKey(Source, on_delete=models.PROTECT)
    location = models.ForeignKey(Location, on_delete=models.PROTECT)
    category = models.ForeignKey(Category, on_delete=models.PROTECT)
    calls = models.PositiveIntegerField(default=0)
    leads = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(default=timezone.now)  # Date
    

    def __str__(self):
        return f"{self.salesperson.first_name} | {self.source.name} | {self.location.name} | {self.category.name}"
    
class Reminders(models.Model):
    lead = models.ForeignKey(Lead, on_delete=models.CASCADE, related_name='reminders')
    title = models.CharField(max_length=100)
    type = models.CharField(max_length=50, choices=[
        ('call', 'Call'),
        ('email', 'Email'),
        ('whatsapp', 'WhatsApp'),
        ('meeting', 'Meeting')
    ], default='call')
    date = models.DateField()
    time = models.TimeField()
    description = models.TextField(blank=True, null=True)
    status = models.CharField(max_length=50, choices=[
        ('scheduled', 'Scheduled'),
        ('completed', 'Completed'),
    ], default='scheduled')

    additional_notes = models.TextField(blank=True, null=True)

    def __str__(self):
        return f"Reminder for {self.lead.name} on {self.date} at {self.time}"


class ActivityLog(models.Model):
    ACTIVITY_TYPES = [
        ('created', 'Created'),
        ('status_change', 'Status Changed'),
        ('deleted', 'Deleted'),

        # manual
        ('call', 'Call'),
        ('email', 'Email'),
        ('whatsapp', 'WhatsApp'),
        ('quotation', 'Quotation'),
    ]

    lead = models.ForeignKey(
        Lead,
        on_delete=models.CASCADE,
        related_name='activity_logs'
    )

    activity_type = models.CharField(max_length=50, choices=ACTIVITY_TYPES)

    action = models.CharField(max_length=255)

    # THESE TWO MAKE IT REAL CRM-QUALITY
    related_model = models.CharField(max_length=100, blank=True, null=True)
    related_id = models.PositiveIntegerField(blank=True, null=True)

    timestamp = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.lead.name} - {self.activity_type} @ {self.timestamp}"


class CommunicationLog(models.Model):

    COMM_TYPE_CHOICES = [
        ('call', 'Call'),
        ('email', 'Email'),
        ('whatsapp', 'WhatsApp'),
    ]

    DIRECTION_CHOICES = [
        ('outgoing', 'Outgoing'),
        ('incoming', 'Incoming'),
    ]

    STATUS_CHOICES = [
        ('initiated', 'Initiated'),
        ('completed', 'Completed'),
        ('missed', 'Missed'),
        ('failed', 'Failed'),
    ]
    lead = models.ForeignKey('Lead', on_delete=models.CASCADE, related_name='communications')
    communication_type = models.CharField(max_length=20, choices=COMM_TYPE_CHOICES)
    direction = models.CharField(max_length=20, choices=DIRECTION_CHOICES)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='initiated')
    notes = models.TextField(blank=True, null=True)

    created_by = models.ForeignKey(CustomUser, on_delete=models.SET_NULL, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.lead.name} - {self.communication_type} - {self.status}"


class CallDetail(models.Model):

    CALL_STATUS_CHOICES = [
        ('answered', 'Answered'),
        ('no_answer', 'No Answer'),
        ('busy', 'Busy'),
        ('wrong_number', 'Wrong Number'),
    ]

    communication = models.OneToOneField(CommunicationLog, on_delete=models.CASCADE, related_name='call_detail')
    phone_number = models.CharField(max_length=20)
    call_status = models.CharField(max_length=50, choices=CALL_STATUS_CHOICES, blank=True, null=True)
    duration = models.IntegerField( help_text="Duration in seconds", blank=True, null=True)
    summary = models.TextField(blank=True, null=True)
    follow_up_required = models.BooleanField(default=False)
    follow_up_date = models.DateTimeField(blank=True, null=True)

    def __str__(self):
        return f"Call with {self.phone_number}"


class EmailDetail(models.Model):
    communication = models.OneToOneField( CommunicationLog, on_delete=models.CASCADE, related_name='email_detail')
    to_email = models.EmailField()
    subject = models.CharField(max_length=255)
    body = models.TextField()
    is_read = models.BooleanField(default=False)

    def __str__(self):
        return self.subject


class WhatsAppDetail(models.Model):
    communication = models.OneToOneField( CommunicationLog, on_delete=models.CASCADE, related_name='whatsapp_detail')
    phone_number = models.CharField(max_length=20)
    message = models.TextField()

    def __str__(self):
        return f"WhatsApp to {self.phone_number}"



class Notification(models.Model):

    NOTIFICATION_TYPES = [
        ("followup_today", "Follow-up Today"),
        ("followup_5_min", "Follow-up Reminder"),
        ("lead_assigned", "Lead Assigned"),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="notifications"
    )

    followup = models.ForeignKey(
        "leads.FollowUp",
        on_delete=models.CASCADE,
        related_name="notifications",
        null=True,
        blank=True,
    )

    lead = models.ForeignKey(
        "leads.Lead",
        on_delete=models.CASCADE,
        related_name="notifications",
        null=True,
        blank=True,
    )

    title = models.CharField(max_length=200)
    message = models.TextField()

    notification_type = models.CharField(
        max_length=50,
        choices=NOTIFICATION_TYPES
    )

    is_read = models.BooleanField(default=False)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "followup", "notification_type"],
                name="unique_user_followup_notification"
            )
        ]

    def __str__(self):
        return f"{self.title} - {self.user}"
