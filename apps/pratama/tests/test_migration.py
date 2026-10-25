import hashlib
import json
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase


class PreservasiMigrationTests(TransactionTestCase):
    def test_4401_master_dan_7_histori_sintetis_tetap_utuh(self):
        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes()
        baseline = [("kredensial", "0004_percobaan_pin_hapus"), ("faskes", "0005_jenis_faskes_log_klasifikasi"), ("pratama", None)]
        try:
            executor.migrate(baseline)
            apps = executor.loader.project_state([x for x in baseline if x[1]]).apps
            W = apps.get_model("faskes", "Wilayah")
            K = apps.get_model("faskes", "KantorCabang")
            F = apps.get_model("faskes", "Faskes")
            C = apps.get_model("kredensial", "Kredensial")
            w = W.objects.create(nama="SINTETIS MIGRATION")
            kantor = K.objects.create(wilayah_id=w.pk, nama="SINTETIS MIGRATION")
            F.objects.bulk_create([F(wilayah_id=w.pk, kantor_id=kantor.pk, kode_faskes=f"UJI-{i:05}",
                                    nama_faskes=f"FASKES SINTETIS {i}") for i in range(4401)])
            f = F.objects.order_by("pk").first()
            for year in range(2000, 2007):
                C.objects.create(faskes_id=f.pk, periode=year, nama_faskes_snapshot=f.nama_faskes,
                                 kode_faskes_snapshot=f.kode_faskes, wilayah_snapshot=w.nama)
            def digest(model, fields):
                return hashlib.sha256(json.dumps(list(model.objects.order_by("pk").values(*fields)),
                                                  default=str, sort_keys=True).encode()).hexdigest()
            f_fields = [field.name for field in F._meta.fields]
            c_fields = [field.name for field in C._meta.fields]
            before = digest(F, f_fields), digest(C, c_fields)
            MigrationExecutor(connection).migrate(latest)
            from apps.faskes.models import Faskes
            from apps.kredensial.models import Kredensial
            from apps.pratama.models import FormulirPratama
            self.assertEqual((Faskes.objects.count(), Kredensial.objects.count()), (4401, 7))
            self.assertEqual((digest(Faskes, f_fields), digest(Kredensial, c_fields)), before)
            self.assertEqual(Kredensial.objects.filter(jenis_formulir="RS", jenis_faskes_snapshot="").count(), 7)
            # Histori tidak mendapat dasar routing apa pun: nama/klasifikasi tidak dipakai merekonstruksi masa lalu.
            self.assertEqual(Kredensial.objects.filter(dasar_formulir="").count(), 7)
            self.assertFalse(FormulirPratama.objects.exists())
            from apps.faskes.models import LogIzinKlasifikasi
            self.assertFalse(LogIzinKlasifikasi.objects.exists())
        finally:
            MigrationExecutor(connection).migrate(latest)
