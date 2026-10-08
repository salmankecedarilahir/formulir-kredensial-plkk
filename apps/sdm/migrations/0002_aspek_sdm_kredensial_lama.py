from django.db import migrations


def buat_aspek_sdm(registry, schema_editor):
    """Baris Aspek SDM kosong (semua BELUM_DIJAWAB, belum ada daftar dokter) untuk kredensial yang dibuat sebelum Tahap 4."""
    Kredensial = registry.get_model("kredensial", "Kredensial")
    AspekSDM = registry.get_model("sdm", "AspekSDM")
    ada = set(AspekSDM.objects.values_list("kredensial_id", flat=True))
    AspekSDM.objects.bulk_create(
        AspekSDM(kredensial_id=pk) for pk in Kredensial.objects.values_list("pk", flat=True) if pk not in ada
    )


class Migration(migrations.Migration):

    dependencies = [
        ("sdm", "0001_aspek_sdm_daftar_dokter"),
        ("kredensial", "0003_aspek_legalitas"),
    ]

    operations = [migrations.RunPython(buat_aspek_sdm, migrations.RunPython.noop)]
