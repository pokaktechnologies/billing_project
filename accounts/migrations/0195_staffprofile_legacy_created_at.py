from django.db import migrations, models


def clear_legacy_created_at(apps, schema_editor):
    StaffProfile = apps.get_model('accounts', 'StaffProfile')
    StaffProfile.objects.all().update(created_at=None)


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0194_staffprofile_created_at'),
    ]

    operations = [
        migrations.AlterField(
            model_name='staffprofile',
            name='created_at',
            field=models.DateTimeField(auto_now_add=True, blank=True, null=True),
        ),
        migrations.RunPython(clear_legacy_created_at, migrations.RunPython.noop),
    ]
