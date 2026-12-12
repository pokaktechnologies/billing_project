import logging
import threading
from datetime import datetime, timedelta
from django.db import transaction, close_old_connections
from django.utils import timezone
from accounts.models import CustomUser, SalesPerson, StaffProfile

logger = logging.getLogger("leads.notifications")

# In-memory registry of one-shot timers for today's follow-up 5-min reminders
# Keyed by followup_id -> {"timer": threading.Timer, "remind_at": datetime}
_followup_timers = {}
_followup_timers_lock = threading.Lock()


def get_salesperson_user(salesperson):
    """
    Safely resolve the active CustomUser linked to a SalesPerson.
    Checks assigned_staff.user first, then falls back to matching email.
    """
    if not salesperson:
        return None

    try:
        if salesperson.assigned_staff and salesperson.assigned_staff.user:
            user = salesperson.assigned_staff.user
            if user.is_active:
                return user
    except Exception:
        pass

    try:
        if salesperson.email:
            user = CustomUser.objects.filter(email=salesperson.email, is_active=True).first()
            if user:
                return user
    except Exception:
        pass

    return None


def serialize_assigned_lead_details(lead_obj):
    """
    Return a clean JSON-serializable summary of lead details for notifications
    and real-time WebSocket alerts.
    """
    if not lead_obj:
        return None

    return {
        "id": lead_obj.id,
        "lead_number": lead_obj.lead_number,
        "name": lead_obj.name,
        "phone": lead_obj.phone,
        "email": lead_obj.email,
        "company": lead_obj.company,
        "lead_category": lead_obj.lead_category,
        "lead_category_display": lead_obj.get_lead_category_display(),
        "lead_status": lead_obj.lead_status,
        "lead_status_display": lead_obj.get_lead_status_display(),
        "priority_status": lead_obj.priority_status,
        "enquiry": lead_obj.enquiry,
        "course_id": lead_obj.course_id,
        "course_name": lead_obj.course.title if lead_obj.course_id and lead_obj.course else None,
        "hours": lead_obj.hours,
        "college_name": lead_obj.college_name,
        "location_id": lead_obj.location_id,
        "location_name": lead_obj.location.name if lead_obj.location_id and lead_obj.location else None,
        "lead_source_id": lead_obj.lead_source_id,
        "lead_source_name": lead_obj.lead_source.name if lead_obj.lead_source_id and lead_obj.lead_source else None,
        "campaign_reference_id": lead_obj.campaign_reference_id,
        "campaign_reference_name": (
            lead_obj.campaign_reference.campaign_reference
            if lead_obj.campaign_reference_id and lead_obj.campaign_reference
            else None
        ),
        "source_text": lead_obj.source_text,
        "lead_date": str(lead_obj.lead_date) if lead_obj.lead_date else None,
        "notes": lead_obj.notes,
    }


def send_lead_notification(notification):
    """
    Send notification through WebSocket to the assigned salesperson.
    Database notification is already saved before this function runs.
    """
    try:
        from channels.layers import get_channel_layer
        from asgiref.sync import async_to_sync

        channel_layer = get_channel_layer()
        if channel_layer is None:
            return

        lead_obj = notification.lead or (
            notification.followup.lead if notification.followup_id and notification.followup else None
        )
        lead_details = serialize_assigned_lead_details(lead_obj)

        async_to_sync(channel_layer.group_send)(
            f"lead_notifications_{notification.user_id}",
            {
                "type": "notification_message",
                "data": {
                    "id": notification.id,
                    "title": notification.title,
                    "message": notification.message,
                    "notification_type": notification.notification_type,
                    "is_read": notification.is_read,
                    "followup_id": notification.followup_id,
                    "lead_id": lead_obj.id if lead_obj else None,
                    "lead_name": lead_obj.name if lead_obj else None,
                    "lead_details": lead_details,
                    "created_at": notification.created_at.isoformat(),
                },
            },
        )
    except Exception:
        logger.exception(
            "WebSocket delivery failed for notification %s",
            notification.id,
        )


def create_lead_assigned_notification(lead, assigned_by=None):
    """
    Event-driven notification (NO scheduler required):
    Creates a DB Notification and immediately pushes it via WebSocket
    when an admin creates/assigns a lead to a salesperson.
    """
    from leads.models import Notification

    if not lead or not lead.salesperson_id:
        return None

    try:
        user = get_salesperson_user(lead.salesperson)
        if not user:
            return None

        assigner_name = None
        if assigned_by and getattr(assigned_by, "is_authenticated", False):
            assigner_name = assigned_by.get_full_name() or assigned_by.username or assigned_by.email

        category_label = lead.get_lead_category_display() if hasattr(lead, "get_lead_category_display") else lead.lead_category
        detail_parts = [f"Category: {category_label}"]
        if lead.phone:
            detail_parts.append(f"Phone: {lead.phone}")
        if lead.course_id and lead.course:
            course_str = f"Course: {lead.course.title}"
            if lead.hours:
                course_str += f" ({lead.hours}h)"
            detail_parts.append(course_str)
        elif lead.company:
            detail_parts.append(f"Company: {lead.company}")
        elif lead.enquiry:
            detail_parts.append(f"Enquiry: {lead.enquiry}")

        title = f"New Lead Assigned: {lead.name}"
        summary = " | ".join(detail_parts)
        if assigner_name:
            message = f"{assigner_name} assigned lead '{lead.name}' to you. {summary}."
        else:
            message = f"Lead '{lead.name}' has been assigned to you. {summary}."

        notification = Notification.objects.create(
            user=user,
            lead=lead,
            followup=None,
            notification_type="lead_assigned",
            title=title,
            message=message,
        )

        # Send WebSocket message safely after DB commit
        transaction.on_commit(lambda: send_lead_notification(notification))

        logger.info(
            "Lead assigned notification created | User: %s | Lead: %s | Notification: %s",
            user.id,
            lead.id,
            notification.id,
        )
        return notification

    except Exception:
        logger.exception(
            "Failed to create lead assigned notification for lead %s",
            getattr(lead, "id", None),
        )
        return None


def create_followup_notification(followup, notification_type):
    """
    Create a follow-up notification once (idempotent via UniqueConstraint)
    and push immediately via WebSocket.
    """
    from leads.models import Notification

    try:
        salesperson = followup.lead.salesperson if followup.lead_id else None
        user = get_salesperson_user(salesperson)
        if not user:
            return None

        if notification_type == "followup_today":
            title = "You have a follow-up today!"
            message = (
                f"{followup.title} with {followup.lead.name}. "
                f"Scheduled at {followup.time.strftime('%I:%M %p')}."
            )
        elif notification_type == "followup_5_min":
            title = "Follow-up starting in 5 minutes!"
            message = (
                f"Your {followup.title} with {followup.lead.name} "
                f"starts in 5 minutes."
            )
        else:
            return None

        notification, created = Notification.objects.get_or_create(
            user=user,
            followup=followup,
            notification_type=notification_type,
            defaults={
                "lead": followup.lead,
                "title": title,
                "message": message,
            },
        )

        if created:
            transaction.on_commit(lambda: send_lead_notification(notification))
            logger.info(
                "FollowUp notification created: %s | User: %s | FollowUp: %s",
                notification_type,
                user.id,
                followup.id,
            )
        return notification

    except Exception:
        logger.exception(
            "Failed to create notification for follow-up %s",
            getattr(followup, "id", None),
        )
        return None


def cancel_followup_timer(followup_id):
    """Cancel any armed 5-minute reminder timer for the given FollowUp ID."""
    with _followup_timers_lock:
        entry = _followup_timers.pop(followup_id, None)
        if entry and entry.get("timer"):
            try:
                entry["timer"].cancel()
            except Exception:
                pass


def _fire_delayed_5min_reminder(followup_id):
    """
    One-shot callback executed at exact (followup_datetime - 5 minutes).
    Re-validates live DB state so cancelled/completed/rescheduled follow-ups never false-fire.
    """
    from leads.models import FollowUp

    close_old_connections()
    try:
        with _followup_timers_lock:
            _followup_timers.pop(followup_id, None)

        followup = (
            FollowUp.objects.select_related(
                "lead",
                "lead__salesperson",
                "lead__salesperson__assigned_staff__user",
                "lead__course",
                "lead__location",
                "lead__lead_source",
            )
            .filter(pk=followup_id, status="new")
            .first()
        )
        if not followup or not followup.date or not followup.time:
            return

        now = timezone.localtime()
        if followup.date != now.date():
            return

        followup_dt = timezone.make_aware(
            datetime.combine(followup.date, followup.time),
            timezone.get_current_timezone(),
        )
        reminder_dt = followup_dt - timedelta(minutes=5)

        if reminder_dt <= now < followup_dt:
            create_followup_notification(followup, "followup_5_min")
    except Exception:
        logger.exception("Delayed 5-min reminder failed for follow-up %s", followup_id)
    finally:
        close_old_connections()


def schedule_followup_websocket_notifications(followup, force_reschedule=False):
    """
    Pure WebSocket + event-driven follow-up notifications (NO scheduler polling):
      - If follow-up is scheduled for today & status == 'new':
          1. Immediately create + push 'followup_today' notification over WebSocket.
          2. If within the 5-minute window right now, push 'followup_5_min' immediately.
          3. If scheduled later today, arm a single lightweight daemon Timer for
             (followup_datetime - 5 min) so zero 1-minute DB polling occurs.
      - If edited/completed/rescheduled to future date, cancels any existing timer.
    """
    if not followup:
        return

    if force_reschedule:
        cancel_followup_timer(followup.id)

    if followup.status != "new" or not followup.date or not followup.time:
        cancel_followup_timer(followup.id)
        return

    now = timezone.localtime()
    if followup.date != now.date():
        cancel_followup_timer(followup.id)
        return

    # 1. Today's follow-up notification (idempotent)
    create_followup_notification(followup, "followup_today")

    # 2. Exact 5-minute window check or one-shot timer
    followup_dt = timezone.make_aware(
        datetime.combine(followup.date, followup.time),
        timezone.get_current_timezone(),
    )
    reminder_dt = followup_dt - timedelta(minutes=5)

    if reminder_dt <= now < followup_dt:
        create_followup_notification(followup, "followup_5_min")
        return

    if now < reminder_dt:
        delay_seconds = max(1.0, (reminder_dt - now).total_seconds())
        with _followup_timers_lock:
            existing = _followup_timers.get(followup.id)
            if existing and existing.get("remind_at") == reminder_dt and existing["timer"].is_alive():
                return
            if existing and existing.get("timer"):
                existing["timer"].cancel()

            timer = threading.Timer(
                delay_seconds,
                _fire_delayed_5min_reminder,
                args=[followup.id],
            )
            timer.daemon = True
            timer.start()
            _followup_timers[followup.id] = {
                "timer": timer,
                "remind_at": reminder_dt,
            }


def sync_user_followup_notifications(user):
    """
    Runs once when a salesperson connects via WebSocket.
    Ensures today's pending follow-ups are notified and armed for 5-min alerts.
    """
    from leads.models import FollowUp

    if not user or not user.is_authenticated:
        return

    try:
        salesperson = None
        staff = StaffProfile.objects.filter(user=user).first()
        if staff:
            salesperson = SalesPerson.objects.filter(assigned_staff=staff).first()
        if not salesperson and getattr(user, "email", None):
            salesperson = SalesPerson.objects.filter(email=user.email).first()
        if not salesperson:
            return

        today = timezone.localdate()
        todays_followups = FollowUp.objects.filter(
            lead__salesperson=salesperson,
            date=today,
            status="new",
        ).select_related(
            "lead",
            "lead__salesperson",
            "lead__salesperson__assigned_staff__user",
            "lead__course",
            "lead__location",
            "lead__lead_source",
        )

        for fu in todays_followups:
            schedule_followup_websocket_notifications(fu)

    except Exception:
        logger.exception("Failed to sync WebSocket follow-ups for user %s", getattr(user, "id", None))
