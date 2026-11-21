import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("monitoring", "0004_slot_global_ekspor"), migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [
        migrations.CreateModel(
            name="KuotaAkunEkspor",
            fields=[("akun", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, primary_key=True,
                                                 related_name="+", serialize=False, to=settings.AUTH_USER_MODEL)),
                    ("hingga", models.DateTimeField(default=django.utils.timezone.now)),
                    ("request", models.PositiveIntegerField(default=0)), ("byte", models.PositiveBigIntegerField(default=0))],
            options={"default_permissions": ()},
        ),
        migrations.CreateModel(
            name="KuotaInventarisEkspor",
            fields=[("ekspor", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, primary_key=True,
                                                   related_name="+", serialize=False, to="monitoring.ekspormonitoring")),
                    ("request", models.PositiveIntegerField(default=0)), ("byte", models.PositiveBigIntegerField(default=0))],
            options={"default_permissions": ()},
        ),
    ]
