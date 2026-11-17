import hashlib
import json

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

from apps.faskes.models import Faskes, KantorCabang, Wilayah
from apps.kredensial.models import Kredensial
from apps.plkb.models import KredensialPLKB
from apps.plkb.validators import kunci_nama


class AdditiveMigrationTests(TransactionTestCase):
    def test_initial_migration_does_not_change_existing_rows_or_columns(self):
        executor = MigrationExecutor(connection)
        leaves = executor.loader.graph.leaf_nodes()
        try:
            executor.migrate([("plkb", None)])
            wilayah = Wilayah.objects.create(nama="KANWIL HISTORIS SINTETIS")
            kantor = KantorCabang.objects.create(wilayah=wilayah, nama="KANTOR HISTORIS SINTETIS")
            faskes = Faskes.objects.create(wilayah=wilayah, kantor=kantor, kode_faskes="HIST-SINTETIS", nama_faskes="RS Historis Sintetis")
            Kredensial.objects.create(faskes=faskes, periode=2025)

            def snapshot():
                rows = {}
                with connection.cursor() as cursor:
                    tables = connection.introspection.table_names(cursor)
                    for table in tables:
                        if table in {"django_migrations", "plkb_kredensialplkb"}:
                            continue
                        columns = [c.name for c in connection.introspection.get_table_description(cursor, table)]
                        cursor.execute(f"SELECT * FROM {connection.ops.quote_name(table)}")
                        values = sorted(json.dumps(row, default=str) for row in cursor.fetchall())
                        rows[table] = (columns, hashlib.sha256("\n".join(values).encode()).hexdigest())
                return rows

            before = snapshot()
            executor = MigrationExecutor(connection)
            executor.migrate([("plkb", "0001_initial")])
            self.assertEqual(snapshot(), before)
            self.assertIn("plkb_kredensialplkb", connection.introspection.table_names())
            self.assertEqual((Faskes.objects.count(), Kredensial.objects.count()), (1, 1))
        finally:
            MigrationExecutor(connection).migrate(leaves)


class NomorPengajuanMigrationTests(TransactionTestCase):
    """0002_nomor_pengajuan pada data PLKB sintetis bentuk lama: tidak ada baris hilang/berubah; semua bernomor 1."""

    def test_existing_rows_kept_numbered_1_and_old_style_insert_still_valid(self):
        executor = MigrationExecutor(connection)
        leaves = executor.loader.graph.leaf_nodes()
        try:
            executor.migrate([("plkb", "0001_initial")])
            lama = MigrationExecutor(connection).loader.project_state([("plkb", "0001_initial")]).apps
            Lama = lama.get_model("plkb", "KredensialPLKB")
            WilayahLama, KantorLama = lama.get_model("faskes", "Wilayah"), lama.get_model("faskes", "KantorCabang")
            wilayah = WilayahLama.objects.create(nama="KANWIL MIGRASI SINTETIS")
            kantor = KantorLama.objects.create(wilayah=wilayah, nama="KANTOR MIGRASI SINTETIS")
            for i in range(3):
                Lama.objects.create(wilayah=wilayah, kantor=kantor, nama=f"PLKB Lama {i}", nama_kunci=kunci_nama(f"PLKB Lama {i}"),
                                    wilayah_snapshot=wilayah.nama, kantor_snapshot=kantor.nama, periode=2027,
                                    jawaban={"x": i}, identitas={"alamat": f"Alamat {i}"}, revisi=i)

            def rows():
                with connection.cursor() as cursor:
                    cursor.execute("SELECT id, nama, nama_kunci, periode, jawaban, identitas, revisi, pemilik_browser "
                                   "FROM plkb_kredensialplkb ORDER BY nama")
                    return [tuple(str(v) for v in r) for r in cursor.fetchall()]

            before = rows()
            MigrationExecutor(connection).migrate([("plkb", "0002_nomor_pengajuan")])
            self.assertEqual(rows(), before)
            with connection.cursor() as cursor:
                cursor.execute("SELECT nomor_pengajuan, count(*) FROM plkb_kredensialplkb GROUP BY nomor_pengajuan")
                self.assertEqual(cursor.fetchall(), [(1, 3)])
            # Kode versi lama (tanpa kolom baru) masih dapat INSERT: kolom diisi DEFAULT 1 oleh database.
            Lama.objects.create(wilayah=wilayah, kantor=kantor, nama="PLKB Kode Lama", nama_kunci=kunci_nama("PLKB Kode Lama"),
                                wilayah_snapshot=wilayah.nama, kantor_snapshot=kantor.nama, periode=2027)
            self.assertEqual(KredensialPLKB.objects.get(nama="PLKB Kode Lama").nomor_pengajuan, 1)
            # Kunci yang sama dengan nomor berikutnya kini sah.
            KredensialPLKB.objects.create(wilayah_id=wilayah.pk, kantor_id=kantor.pk, nama="PLKB Lama 0",
                                          wilayah_snapshot=wilayah.nama, kantor_snapshot=kantor.nama, periode=2027,
                                          nomor_pengajuan=2)
            self.assertEqual(KredensialPLKB.objects.filter(nama_kunci=kunci_nama("PLKB Lama 0")).count(), 2)
        finally:
            # Maju ke semua leaf DULU: migrasi lain yang bergantung pada plkb.0002 (mis. monitoring.0002, tabel penanda
            # draft dihapus yang merujuk PLKB) ikut mundur saat test ini kembali ke plkb.0001, sedangkan delete() memakai
            # model terkini yang memeriksa relasi CASCADE ke tabel tersebut.
            MigrationExecutor(connection).migrate(leaves)
            KredensialPLKB.objects.all().delete()
