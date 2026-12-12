from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0192_alter_modulepermission_module_name"),
    ]

    operations = [
        migrations.AlterField(
            model_name="employeeregistration",
            name="experience_years",
            field=models.DecimalField(
                blank=True,
                decimal_places=1,
                help_text="Total professional experience in years, including decimals (for example, 1.5).",
                max_digits=4,
                null=True,
            ),
        ),
    ]
