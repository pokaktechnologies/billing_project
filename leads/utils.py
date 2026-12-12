from django.db.models import Count, DateField, F, Q
from django.db.models.functions import Cast, Coalesce
from .models import ActivityLog, Lead, LeadSalespersonHistory, LeadStatusHistory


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


LEAD_CATEGORY_ALIASES = {
    "client": "client",
    "clients": "client",
    "intern": "intern",
    "interns": "intern",
    "student": "intern",
    "students": "intern",
    "other": "other",
    "others": "other",
}


def apply_lead_priority_and_category_filters(
    leads_qs,
    priority_status=None,
    lead_category=None,
):
    """
    Apply normalized priority_status and lead_category filters to a Lead queryset.
    Supports 'all', comma-separated values, and user-friendly aliases such as 'student' -> 'intern'
    and 'priority_pending'/'null' -> NULL/empty priority_status.
    """
    if lead_category:
        cat_tokens = [
            token.strip().lower()
            for token in str(lead_category).split(",")
            if token.strip()
        ]
        if cat_tokens and "all" not in cat_tokens:
            mapped_categories = [
                LEAD_CATEGORY_ALIASES.get(token, token) for token in cat_tokens
            ]
            leads_qs = leads_qs.filter(lead_category__in=mapped_categories)

    if priority_status:
        prio_tokens = [
            token.strip().lower()
            for token in str(priority_status).split(",")
            if token.strip()
        ]
        if prio_tokens and "all" not in prio_tokens:
            prio_query = Q()
            for token in prio_tokens:
                if token in {"priority_pending", "pending", "null", "none", "unassigned"}:
                    prio_query |= Q(priority_status__isnull=True) | Q(priority_status="")
                elif token in {"hot", "prospect", "prospects"}:
                    prio_query |= Q(priority_status="hot")
                elif token in {"cold", "cool"}:
                    prio_query |= Q(priority_status__in=["cold", "cool"])
                else:
                    prio_query |= Q(priority_status=token)
            leads_qs = leads_qs.filter(prio_query)

    return leads_qs


def apply_lead_sorting(leads_qs, sort_by="lead_number", sort_order="desc"):
    """
    Sort leads cleanly with deterministic secondary ordering by created_at and id.
    - 'lead_number' (default): orders by lead_number (nulls last), then id.
    - 'date': orders by effective date (lead_date falling back to created_at date), then created_at and id.
    - 'id' / 'created_at' / 'latest': orders by id directly.
    """
    sort_by_norm = (sort_by or "lead_number").strip().lower()
    sort_order_norm = (sort_order or "desc").strip().lower()
    if sort_order_norm not in ("asc", "desc"):
        sort_order_norm = "desc"

    is_desc = sort_order_norm == "desc"

    if sort_by_norm == "lead_number":
        primary_expr = (
            F("lead_number").desc(nulls_last=True)
            if is_desc
            else F("lead_number").asc(nulls_last=True)
        )
        return leads_qs.order_by(
            primary_expr,
            "-id" if is_desc else "id",
        )

    if sort_by_norm in ("id", "latest", "created_at"):
        return leads_qs.order_by(
            "-id" if is_desc else "id",
        )

    leads_qs = leads_qs.annotate(
        effective_lead_date=Coalesce(
            "lead_date",
            Cast("created_at", output_field=DateField()),
        )
    )
    return leads_qs.order_by(
        "-effective_lead_date" if is_desc else "effective_lead_date",
        "-created_at" if is_desc else "created_at",
        "-id" if is_desc else "id",
    )


def format_salesperson_name(salesperson):
    """Return a clean display name for a SalesPerson instance or None."""
    if not salesperson:
        return None
    return f"{salesperson.first_name or ''} {salesperson.last_name or ''}".strip() or None


def record_salesperson_history(
    lead,
    salesperson,
    previous_salesperson=None,
    assigned_by=None,
):
    """Create a LeadSalespersonHistory entry when a lead's salesperson is assigned or changed."""
    new_sp_id = salesperson.id if salesperson else None
    prev_sp_id = previous_salesperson.id if previous_salesperson else None
    if new_sp_id == prev_sp_id:
        return None

    return LeadSalespersonHistory.objects.create(
        lead=lead,
        salesperson=salesperson,
        previous_salesperson=previous_salesperson,
        salesperson_name=format_salesperson_name(salesperson),
        previous_salesperson_name=format_salesperson_name(previous_salesperson),
        assigned_by=assigned_by,
    )


def record_bulk_salesperson_history(lead_prev_pairs, salesperson, assigned_by=None):
    """Bulk-create LeadSalespersonHistory entries after a bulk QuerySet assignment."""
    new_sp_name = format_salesperson_name(salesperson)
    entries = [
        LeadSalespersonHistory(
            lead=lead,
            salesperson=salesperson,
            previous_salesperson=prev_sp,
            salesperson_name=new_sp_name,
            previous_salesperson_name=format_salesperson_name(prev_sp),
            assigned_by=assigned_by,
        )
        for lead, prev_sp in lead_prev_pairs
        if (salesperson.id if salesperson else None) != (prev_sp.id if prev_sp else None)
    ]
    if entries:
        LeadSalespersonHistory.objects.bulk_create(entries)
    return entries


def record_status_history(
    lead,
    new_status,
    previous_status=None,
    changed_by=None,
    note=None,
):
    """Create a LeadStatusHistory entry when a lead is created or its lead_status changes."""
    if not new_status or new_status == previous_status:
        return None

    salesperson = getattr(lead, "salesperson", None)
    if note is None:
        if new_status == "lost":
            note = lead.reason_note
        elif new_status == "other":
            note = lead.other_note

    return LeadStatusHistory.objects.create(
        lead=lead,
        previous_status=previous_status,
        new_status=new_status,
        salesperson=salesperson,
        salesperson_name=format_salesperson_name(salesperson),
        changed_by=changed_by,
        note=note,
    )
