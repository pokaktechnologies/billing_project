from django.contrib import admin
from django.apps import apps

from .models import CompanyAsset, AssetAssignment, ExitRequest, ExitHandover


class ExitHandoverInline(admin.TabularInline):
    model = ExitHandover
    extra = 0
    raw_id_fields = ('project', 'task', 'handover_to')


@admin.register(ExitRequest)
class ExitRequestAdmin(admin.ModelAdmin):
    list_display = (
        'id',
        'staff',
        'exit_type',
        'status',
        'resignation_date',
        'last_working_day',
        'assets_cleared',
        'settlement_status',
    )
    list_filter = ('status', 'exit_type', 'assets_cleared', 'settlement_status')
    search_fields = (
        'staff__user__email',
        'staff__user__first_name',
        'staff__user__last_name',
        'staff__job_detail__employee_id',
    )
    raw_id_fields = (
        'staff',
        'created_by',
        'reviewed_by',
        'assets_cleared_by',
        'experience_certificate',
        'completed_by',
    )
    inlines = [ExitHandoverInline]


@admin.register(ExitHandover)
class ExitHandoverAdmin(admin.ModelAdmin):
    list_display = ('id', 'exit_request', 'title', 'project', 'task', 'handover_to', 'status')
    list_filter = ('status',)
    search_fields = ('title', 'exit_request__staff__user__email', 'exit_request__staff__user__first_name')
    raw_id_fields = ('exit_request', 'project', 'task', 'handover_to')


@admin.register(CompanyAsset)
class CompanyAssetAdmin(admin.ModelAdmin):
    list_display = ('id', 'asset_code', 'name', 'category', 'serial_number', 'status', 'purchase_date')
    list_filter = ('status', 'category')
    search_fields = ('asset_code', 'name', 'serial_number')


@admin.register(AssetAssignment)
class AssetAssignmentAdmin(admin.ModelAdmin):
    list_display = ('id', 'asset', 'staff', 'status', 'assigned_date', 'returned_date', 'assigned_by')
    list_filter = ('status', 'assigned_date')
    search_fields = ('asset__asset_code', 'asset__name', 'staff__user__email', 'staff__user__first_name')
    raw_id_fields = ('asset', 'staff', 'assigned_by')


models = apps.get_app_config('hr_section').get_models()

for model in models:
    if not admin.site.is_registered(model):
        # Define a function to create a custom admin class per model
        def get_admin_class(model):
            class CustomAdmin(admin.ModelAdmin):
                list_display = ('id', 'display_str')

                def display_str(self, obj):
                    return str(obj)
                display_str.short_description = 'Description'

            return CustomAdmin

        admin.site.register(model, get_admin_class(model))
