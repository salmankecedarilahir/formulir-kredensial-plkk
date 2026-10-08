from django.db import migrations


def buat_aspek_sarpras(registry, schema_editor):
    """Baris Aspek Sarpras kosong (semua BELUM_DIJAWAB, belum dinilai) untuk kredensial yang dibuat sebelum Tahap 5."""
    Kredensial = registry.get_model("kredensial", "Kredensial")
    AspekSarpras = registry.get_model("sarpras", "AspekSarpras")
    ada = set(AspekSarpras.objects.values_list("kredensial_id", flat=True))
    AspekSarpras.objects.bulk_create(
        AspekSarpras(kredensial_id=pk) for pk in Kredensial.objects.values_list("pk", flat=True) if pk not in ada
    )


class Migration(migrations.Migration):

    dependencies = [
        ("sarpras", "0001_aspek_sarpras"),
        ("kredensial", "0003_aspek_legalitas"),
    ]

    operations = [migrations.RunPython(buat_aspek_sarpras, migrations.RunPython.noop)]
