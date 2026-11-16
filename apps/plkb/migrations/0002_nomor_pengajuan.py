"""PLKB: izinkan beberapa pengajuan untuk Kantor Cabang + nama + periode yang sama (nomor_pengajuan 1, 2, 3, ...).

Non-destruktif: tidak ada baris yang diubah atau dihapus. Kolom baru bernilai 1 untuk semua baris lama (DEFAULT di
database, juga untuk INSERT dari kode versi sebelumnya); constraint unik lama (kantor, nama_kunci, periode) menjamin
tidak ada baris lama yang bentrok dengan constraint unik baru (kantor, nama_kunci, periode, nomor_pengajuan).

Urutan: kolom + constraint baru dipasang lebih dahulu, constraint lama dilepas terakhir (seluruhnya satu transaksi di
PostgreSQL). Kebalikan (unapply) hanya aman selama belum ada pengajuan bernomor > 1: constraint lama akan gagal
dipasang bila sudah ada pengajuan ganda; JANGAN membalik migrasi ini di Production (rollback = kembalikan kode saja).
"""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("plkb", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="kredensialplkb",
            name="nomor_pengajuan",
            field=models.PositiveSmallIntegerField(db_default=1, default=1, editable=False),
        ),
        migrations.AddConstraint(
            model_name="kredensialplkb",
            constraint=models.UniqueConstraint(
                fields=("kantor", "nama_kunci", "periode", "nomor_pengajuan"), name="plkb_kantor_nama_periode_nomor_unik"
            ),
        ),
        migrations.AddConstraint(
            model_name="kredensialplkb",
            constraint=models.CheckConstraint(condition=models.Q(("nomor_pengajuan__gte", 1)), name="plkb_nomor_pengajuan_positif"),
        ),
        migrations.RemoveConstraint(
            model_name="kredensialplkb",
            name="plkb_kantor_nama_periode_unik",
        ),
    ]
