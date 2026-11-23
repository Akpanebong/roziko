from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("desk", "0001_initial"),
    ]

    operations = [
        migrations.AlterField(
            model_name="user",
            name="role",
            field=models.CharField(
                choices=[
                    ("cashier", "Cashier"),
                    ("officer", "Loans Officer"),
                    ("manager", "Branch Manager"),
                    ("advisor", "Advisory Board"),
                    ("system_admin", "System Administrator"),
                ],
                default="officer",
                max_length=12,
            ),
        ),
    ]
