import uuid

import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('monitoring', '0002_draft_dihapus'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='LogEksporMonitoring',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('waktu', models.DateTimeField(db_index=True, default=django.utils.timezone.now)),
                ('akun_id', models.BigIntegerField()),
                ('ekspor_id', models.UUIDField(db_index=True, null=True)),
                ('aksi', models.CharField(max_length=20)),
                ('hasil', models.CharField(max_length=24)),
                ('rincian', models.JSONField(blank=True, default=dict)),
            ],
            options={'default_permissions': ()},
        ),
        migrations.CreateModel(
            name='SlotEksporMonitoring',
            fields=[
                ('akun', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, primary_key=True,
                                             related_name='+', serialize=False, to=settings.AUTH_USER_MODEL)),
                ('sampai', models.DateTimeField(default=django.utils.timezone.now)),
                ('klaim', models.UUIDField(null=True)),
            ],
            options={'default_permissions': ()},
        ),
        migrations.CreateModel(
            name='EksporMonitoring',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('sesi', models.CharField(max_length=64)),
                ('waktu', models.DateTimeField()),
                ('berakhir', models.DateTimeField(db_index=True)),
                ('filter', models.JSONField()),
                ('jumlah', models.PositiveIntegerField()),
                ('akun', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={'default_permissions': (),
                     'permissions': [('ekspor_nasional', 'Boleh mengekspor formulir dan dokumen monitoring nasional')]},
        ),
        migrations.CreateModel(
            name='BagianEksporMonitoring',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('nomor', models.PositiveIntegerField()),
                ('wilayah_id', models.PositiveIntegerField()),
                ('jumlah', models.PositiveIntegerField()),
                ('jumlah_file', models.PositiveIntegerField()),
                ('byte_file', models.PositiveBigIntegerField()),
                ('rencana', models.JSONField()),
                ('ekspor', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='bagian', to='monitoring.ekspormonitoring')),
            ],
            options={'default_permissions': (),
                     'constraints': [models.UniqueConstraint(fields=('ekspor', 'nomor'), name='monitoring_ekspor_bagian_unik')]},
        ),
    ]
