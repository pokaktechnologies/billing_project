from django.db.models import Count, Q
from .models import ActivityLog, Lead


def log_activity(lead, activity_type, action, model=None, obj_id=None):
    ActivityLog.objects.create(
        lead=lead,
        activity_type=activity_type,
        action=action,
        related_model=model,
        related_id=obj_id,
    )


def get_leads_count_summary(leads_qs):
    """
    Compute a unified count summary for any filtered Lead queryset
    (total, assignment, lead_type, lead_category, priority_status, and lead_status breakdown).
    """
    agg = leads_qs.aggregate(
        total_leads=Count("id"),
        assigned=Count("id", filter=Q(salesperson__isnull=False)),
        unassigned=Count("id", filter=Q(salesperson__isnull=True)),
        my_lead=Count("id", filter=Q(lead_type="my_lead")),
        assigned_lead=Count("id", filter=Q(lead_type="assigned_lead")),
        client=Count("id", filter=Q(lead_category="client")),
        intern=Count("id", filter=Q(lead_category="intern")),
        other_category=Count("id", filter=Q(lead_category="other")),
        priority_pending=Count("id", filter=Q(priority_status__isnull=True) | Q(priority_status="")),
        hot=Count("id", filter=Q(priority_status="hot")),
        warm=Count("id", filter=Q(priority_status="warm")),
        cold=Count("id", filter=Q(priority_status__in=["cold", "cool"])),
    )

    status_choices = [choice[0] for choice in Lead._meta.get_field("lead_status").choices]
    by_status = {key: 0 for key in status_choices}
    for row in leads_qs.values("lead_status").annotate(count=Count("id")):
        key = row["lead_status"]
        if key:
            by_status[key] = row["count"]

    return {
        "total_leads": agg["total_leads"] or 0,
        "by_assignment": {
            "assigned": agg["assigned"] or 0,
            "unassigned": agg["unassigned"] or 0,
        },
        "by_lead_type": {
            "my_lead": agg["my_lead"] or 0,
            "assigned_lead": agg["assigned_lead"] or 0,
        },
        "by_category": {
            "client": agg["client"] or 0,
            "intern": agg["intern"] or 0,
            "other": agg["other_category"] or 0,
        },
        "by_priority": {
            "priority_pending": agg["priority_pending"] or 0,
            "hot": agg["hot"] or 0,
            "warm": agg["warm"] or 0,
            "cold": agg["cold"] or 0,
        },
        "by_status": by_status,
    }
