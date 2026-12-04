# permissions.py
from rest_framework.permissions import BasePermission
from accounts.models import ModulePermission


PARENT_MODULE_MAP = [

    {
        "name": "dashboard",
        "submodules": [
            "hr_dashboard",
            "intern_dashboard",
            "bde_dashboard",
            "project_manager_dashboard",
            "developer_dashboard"
        ]
    },

    {
        "name": "home",
        "submodules": [
            "home"
        ]
    },

    {
        "name": "sales",
        "submodules": [
            "quotation",
            "invoice",
            "receipt",
            "sales_returns",
            "sales_reports"
        ]
    },

    {
        "name": "purchases",
        "submodules": [
            "purchase_order",
            "material_receive",
            "supplier",
            "purchase_reports"
        ]
    },

    {
        "name": "marketing",
        "submodules": [
            "staff_lead_dashboard",
            "marketing_data",
            "marketing_leads",
            "marketing_report"
        ]
    },

    {
        "name": "leads_management",
        "submodules": [
            "admin_lead_dashboard",
            "leads_management",
            "crm_reports"
        ]
    },

    {
        "name": "hr_controls",
        "submodules": [
            "hr_enquiries",
            "hr_staff_management",
            "hr_faculty",
            "hr_attendance",
            "hr_holidays",
            "hr_leaves",
            "hr_payroll",
            "hr_salary_statements",
            "hr_reports",
            "hr_admissions",
            "hr_policy",
            "hr_asset_management",
            "hr_exit_management"
        ]
    },

    {
        "name": "pending_controls",
        "submodules": [
            "academy_pending",
            "sales_pending",
            "purchase_pending",
            "marketing_pending",
            "products_pending",
            "certificate_pending",
            "hr_pending",
            "lead_management_pending",
            "finance_pending",
            "faculty_pending",
            "dev_project_pending",
            "testing_pending",
            "digital_marketing_pending",


        ]
    },

    {
        "name": "Academy",
        "submodules": [
            "dashboard",
            "courses",
            "academy_interns",
            "faculty",
            "academy_payments",
            "centers",
            "classes",
            "form_submissions",
            "internship_reports"
        ]
    },

    {
        "name": "Academy Team Lead",
        "submodules": [
            "admission_report"
        ]
    },

    {
        "name": "Faculty Management",
        "submodules": [
            "faculty_dashboard",
            # "all_tasks",
            "my_courses",
            "schedule",
            "faculty_attendance", 
            "faculty_interns",
            "submissions",
            "faculty_reports"
        ]
    },

    {
        "name": "Internship Pro",
        "submodules": [
            "my_tasks",
            "study_materials",
            "intern_payments"
        ]
    },
    
    {
        "name": "accounts",
        "submodules": [
            "journal_entries",
            "journal_voucher",
            "chart_of_accounts",
            "tax_settings",
            "finance_reports",
            "transactions",
            "payment_voucher",
            "trial_balance",
            "balance_sheet",
            "profit_loss",
            "financial_year",
            "accounts_admissions"
        ]
    },

    {
        "name": "project_management",
        "submodules": [
            "project",
            "project_timeline",
            "project_reports",
            "client_contract",
            "team_member",
        ]
    },
    {
        "name": "Digital_Marketing",
        "submodules": [
            "dm_projects",
            "dm",
            "dm_client_contract",
            "dm_team_member",
        ]
    },
    {
        "name": "Testing_Management",
        "submodules": [
            "testing_projects",
            "testing",
            "bug_sheet"
        ]
    },

    {
        "name": "certificate",
        "submodules": [
            "certificate"
        ]
    },

    {
        "name": "products",
        "submodules": [
            "products",
            "stock",
            "inventory_reports",
            "product_setup"
        ]
    },

    {
        "name": "sales_person",
        "submodules": [
            "sales_person"
        ]
    },

    {
        "name": "contacts",
        "submodules": [
            "contacts"
        ]
    },

    {
        "name": "reports",
        "submodules": [
            "sales_reports",
            "purchase_reports",
            "finance_reports",
            "crm_reports",
            "hr_reports",
            "internship_reports",
            "project_reports",
            "inventory_reports"
        ]
    },

    {
        "name": "setup",
        "submodules": [
            "setup"
        ]
    },

]



# class HasModulePermission(BasePermission):
#
#     def has_permission(self, request, view):
#         # Admin bypass
#         if request.user.is_superuser:
#             return True
#         required_module = getattr(view, "required_module", None)
#
#         # If view does not require specific module
#         if not required_module:
#             return True
#
#         # Get all parent modules assigned to user
#         user_parents = set(
#             ModulePermission.objects.filter(
#                 user=request.user
#             ).values_list("module_name", flat=True)
#         )
#
#         # Check if required module belongs to any parent user has
#         for parent in user_parents:
#             children = PARENT_MODULE_MAP.get(parent, [])
#             if required_module in children:
#                 return True
#
#         return False


class HasModulePermission(BasePermission):
    def has_permission(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return False

        # Superusers (admin) always have access
        if request.user.is_superuser:
            return True

        # For others, check required_module
        required_module = getattr(view, 'required_module', None)
        if not required_module:
            return True  # No specific module required

        return ModulePermission.objects.filter(user=request.user, module_name=required_module).exists()
