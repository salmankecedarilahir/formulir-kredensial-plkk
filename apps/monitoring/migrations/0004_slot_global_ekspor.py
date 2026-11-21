import django.utils.timezone
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("monitoring", "0003_ekspor_nasional")]
    operations = [migrations.CreateModel(
        name="SlotGlobalEkspor",
        fields=[("nomor", models.PositiveSmallIntegerField(primary_key=True, serialize=False)),
                ("sampai", models.DateTimeField(default=django.utils.timezone.now)),
                ("klaim", models.UUIDField(null=True))],
        options={"default_permissions": ()},
    )]
