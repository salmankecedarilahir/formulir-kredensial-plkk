# Konsep "saran tanggal hasil perhitungan" dihapus: sistem hanya menyimpan informasi durasi +
# tanggal dasar yang terdeteksi, tanpa menghitung tanggal berakhir. Hanya penamaan field yang
# berubah; nilai lama pada baris yang sudah ada tidak dipakai UI maupun aturan mana pun.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("documents", "0003_sip_wajib_tanggal_berakhir_saran"),
    ]

    operations = [
        migrations.RenameField(
            model_name="verifikasidokumen",
            old_name="nilai_saran",
            new_name="nilai_info_durasi",
        ),
        migrations.AlterField(
            model_name="verifikasidokumen",
            name="nilai_info_durasi",
            field=models.JSONField(
                blank=True,
                default=dict,
                verbose_name="informasi durasi terdeteksi saat konfirmasi",
            ),
        ),
    ]
