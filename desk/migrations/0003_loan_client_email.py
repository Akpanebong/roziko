from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("desk", "0002_add_system_administrator_role")]

    operations = [
        migrations.AddField(
            model_name="loan",
            name="client_email",
            field=models.EmailField(blank=True, max_length=254),
        ),
    ]
