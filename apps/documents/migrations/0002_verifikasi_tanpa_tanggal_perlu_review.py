# Langkah data sebelum field `tanpa_tanggal_berakhir` dihapus (0003). Dipisah dari
# perubahan skema sesuai anjuran Django untuk PostgreSQL (RunPython + ALTER TABLE).

from django.db import migrations


def kembalikan_verifikasi_tanpa_tanggal(registry, schema_editor):
    """Dokumen VERIFIED yang konfirmasi terakhirnya tanpa tanggal berakhir -> NEEDS_REVIEW.

    Aturan final: dokumen yang masa berlakunya tidak dapat dipastikan tidak boleh
    dianggap berlaku. Baris VerifikasiDokumen lama TIDAK dihapus (jejak audit tetap ada);
    hanya status dokumennya yang dikembalikan agar admin mengonfirmasi ulang dengan tanggal.
    """
    Dokumen = registry.get_model("documents", "Dokumen")
    VerifikasiDokumen = registry.get_model("documents", "VerifikasiDokumen")
    for dokumen in Dokumen.objects.filter(status_verifikasi="VERIFIED"):
        terakhir = VerifikasiDokumen.objects.filter(dokumen_id=dokumen.pk).order_by("-pk").first()
        if terakhir is None or terakhir.tanggal_berakhir is None:
            Dokumen.objects.filter(pk=dokumen.pk).update(status_verifikasi="NEEDS_REVIEW")


class Migration(migrations.Migration):

    dependencies = [
        ("documents", "0001_dokumen_legalitas"),
    ]

    operations = [
        migrations.RunPython(kembalikan_verifikasi_tanpa_tanggal, migrations.RunPython.noop),
    ]
