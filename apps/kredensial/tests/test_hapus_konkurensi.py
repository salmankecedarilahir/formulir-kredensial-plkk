"""Race condition hapus kredensial pada PostgreSQL NYATA: dua request HTTP bersamaan (thread + transaksi sungguhan).

Khusus PostgreSQL (penguncian baris, deteksi deadlock, FK DEFERRABLE): di SQLite kelas ini di-skip. Jalankan dengan
DATABASE_URL ke PostgreSQL LOKAL/scratch; jangan pernah ke database Production (test membuat & menghapus data).

Setiap skenario menjeda satu request di titik tertentu (setelah kuncinya diperoleh), menjalankan request kedua, lalu
melepas jeda. Yang diperiksa: tidak ada HTTP 500, maksimal satu pihak berhasil, tidak ada hapus sebagian, tidak ada
baris FK orphan, file storage konsisten dengan database, dan tidak ada transaksi menggantung. Semua data fiktif.
"""

import threading
import time
from pathlib import Path
from unittest import mock, skipUnless

from django.db import connection, connections
from django.test import Client, TransactionTestCase
from django.urls import reverse

from apps.documents.models import Dokumen, JenisDokumen
from apps.documents.tests.fixtures import unggah_pdf
from apps.export_pdf import services as export_services
from apps.export_pdf.models import ExportPDF, PDFBertandaTangan
from apps.export_pdf.tests.base import TEMPLATE_ADA
from apps.kredensial import services
from apps.kredensial.models import Kredensial, StatusKredensial
from apps.kredensial.tests import test_hapus_draft, test_review
from apps.sarpras.models import AspekSarpras, LogSarpras
from apps.sarpras.tests.base import jawaban_maks as sarpras_maks
from apps.sdm.tests.base import SDMTestMixin

from .test_hapus_draft import HAPUS_AKTIF, penghapus

POSTGRESQL = connection.vendor == "postgresql"
STATUS_TERKENDALI = {200, 302, 404, 409}


class Jeda:
    """Hentikan `asli` HANYA di thread bernama `thread` sampai `lanjut` di-set; thread lain langsung lewat."""

    def __init__(self, thread):
        self.thread = thread
        self.masuk = threading.Event()
        self.lanjut = threading.Event()

    def fungsi(self, asli):
        def f(*args, **kwargs):
            if threading.current_thread().name == self.thread:
                self.masuk.set()
                assert self.lanjut.wait(30), "timeout menunggu jeda dilepas"
            return asli(*args, **kwargs)

        return f


@skipUnless(POSTGRESQL, "race condition hanya bermakna pada PostgreSQL (penguncian baris & deteksi deadlock)")
@HAPUS_AKTIF
class HapusBersamaanPostgresTests(SDMTestMixin, TransactionTestCase):
    def setUp(self):
        type(self).setUpTestData()  # TransactionTestCase tidak memanggilnya
        super().setUp()
        self.user = penghapus()
        self.url_hapus = reverse("kredensial:hapus", args=[self.kredensial.pk])
        self.hasil = {}

    def tearDown(self):
        with connection.cursor() as c:
            c.execute(
                "select count(*) from pg_stat_activity where datname = current_database() "
                "and state like 'idle in transaction%%' and pid <> pg_backend_pid()"
            )
            self.assertEqual(c.fetchone()[0], 0, "ada transaksi menggantung")
        super().tearDown()

    # --- alat -----------------------------------------------------------------------------------------
    def klien(self):
        klien = Client(raise_request_exception=False)  # galat tak tertangani terlihat sebagai HTTP 500
        klien.force_login(self.user)
        return klien

    def jalankan(self, nama, fn):
        def target():
            try:
                self.hasil[nama] = fn()
            except BaseException as exc:  # pragma: no cover - dicatat agar assert di bawah gagal jelas
                self.hasil[nama] = exc
            finally:
                connections.close_all()

        t = threading.Thread(target=target, name=nama, daemon=True)
        t.start()
        return t

    def post(self, nama, url, data=None):
        klien = self.klien()
        return self.jalankan(nama, lambda: klien.post(url, data or {}))

    def menunggu_lock(self, minimal=1, batas=10):
        akhir = time.monotonic() + batas
        while time.monotonic() < akhir:
            with connection.cursor() as c:
                c.execute("select count(*) from pg_stat_activity where datname = current_database() and wait_event_type = 'Lock'")
                if c.fetchone()[0] >= minimal:
                    return True
            time.sleep(0.05)
        return False

    def tunggu(self, *threads):
        for t in threads:
            t.join(45)
            self.assertFalse(t.is_alive(), f"request {t.name} menggantung")

    def status(self):
        return {nama: getattr(r, "status_code", repr(r)) for nama, r in self.hasil.items()}

    def assert_tanpa_500(self):
        for nama, response in self.hasil.items():
            self.assertIn(getattr(response, "status_code", None), STATUS_TERKENDALI, f"{nama}: {self.status()}")

    def assert_konsisten(self, pk=None):
        """Utuh sepenuhnya ATAU hilang sepenuhnya; tanpa orphan FK; file storage = file yang dirujuk database."""
        pk = pk or self.kredensial.pk
        with connection.cursor() as c:
            c.execute(
                """
                select c.conrelid::regclass::text, a.attname, c.confrelid::regclass::text, af.attname
                from pg_constraint c
                join pg_attribute a on a.attrelid = c.conrelid and a.attnum = c.conkey[1]
                join pg_attribute af on af.attrelid = c.confrelid and af.attnum = c.confkey[1]
                where c.contype = 'f' and array_length(c.conkey, 1) = 1 and c.connamespace = 'public'::regnamespace
                """
            )
            orphan = []
            for tabel, kolom, ref, refkolom in c.fetchall():
                c.execute(
                    f'select count(*) from {tabel} t where t."{kolom}" is not null '
                    f'and not exists (select 1 from {ref} r where r."{refkolom}" = t."{kolom}")'
                )
                if c.fetchone()[0]:
                    orphan.append((tabel, kolom))
            c.execute("select table_name from information_schema.columns where table_schema='public' and column_name='kredensial_id'")
            rujukan = {}
            for (tabel,) in c.fetchall():
                c.execute(f'select count(*) from "{tabel}" where kredensial_id = %s', [pk])
                rujukan[tabel] = c.fetchone()[0]
        self.assertEqual(orphan, [], "baris orphan FK")
        ada = Kredensial.objects.filter(pk=pk).exists()
        if not ada:
            self.assertEqual({t: n for t, n in rujukan.items() if n}, {}, "hapus sebagian")
        root = Path(self.media_root)
        disk = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}
        db = set()
        for model in (Dokumen, ExportPDF, PDFBertandaTangan):
            db |= {n for n in model.objects.values_list("file", flat=True) if n}
        self.assertEqual(disk - db, set(), "file yatim di storage")
        self.assertEqual(db - disk, set(), "baris menunjuk file yang hilang")
        return ada

    def siapkan_penuh(self):
        return test_hapus_draft.HapusDraftPenuhTests.siapkan(self)

    def lengkapi(self):
        self.client.force_login(self.admin)
        for nama in ("isi_identitas", "isi_legalitas", "isi_sdm", "isi_sarpras", "isi_lainnya"):
            test_review.ReviewTestBase.__dict__[nama](self)

    def segar(self):
        return Kredensial.objects.get(pk=self.kredensial.pk)

    def data_sarpras(self):
        # Berbeda dari isian awal (siapkan_penuh menyimpan jawaban minimum) sehingga edit benar-benar menulis + log.
        return {"aksi": "simpan_draft", **{f"sarpras-{k}": v for k, v in sarpras_maks().items()}}

    def url_upload(self):
        return reverse("documents:upload", args=[self.kredensial.pk, "izin-operasional"])

    # --- A: dua hapus bersamaan -----------------------------------------------------------------------
    def test_a_dua_hapus_bersamaan(self):
        self.siapkan_penuh()
        jeda = Jeda("hapus_1")
        with mock.patch.object(services, "_hapus_isian_dan_jejak", jeda.fungsi(services._hapus_isian_dan_jejak)):
            t1 = self.post("hapus_1", self.url_hapus)
            self.assertTrue(jeda.masuk.wait(15))
            t2 = self.post("hapus_2", self.url_hapus)
            self.assertTrue(self.menunggu_lock(), "hapus kedua harus menunggu kunci baris")
            jeda.lanjut.set()
            self.tunggu(t1, t2)
        self.assert_tanpa_500()
        self.assertEqual(self.hasil["hapus_1"]["Location"], reverse("kredensial:dashboard"))
        self.assertIn(self.hasil["hapus_2"].status_code, (302, 404))
        self.assertFalse(self.assert_konsisten())

    # --- B/C: hapus vs export PDF resmi ---------------------------------------------------------------
    @skipUnless(TEMPLATE_ADA, "template PDF resmi belum tersedia")
    def test_b_export_menang_hapus_ditolak(self):
        self.lengkapi()
        self.assertIsNone(services.alasan_tidak_bisa_dihapus(self.segar()))
        url_generate = reverse("export_pdf:generate", args=[self.kredensial.pk])
        jeda = Jeda("export")
        with mock.patch.object(export_services, "baca_template", jeda.fungsi(export_services.baca_template)):
            te = self.post("export", url_generate)
            self.assertTrue(jeda.masuk.wait(15))  # export memegang kunci baris kredensial
            th = self.post("hapus", self.url_hapus)
            self.assertTrue(self.menunggu_lock(), "hapus harus menunggu export")
            jeda.lanjut.set()
            self.tunggu(te, th)
        self.assert_tanpa_500()
        self.assertEqual(self.hasil["hapus"]["Location"], reverse("kredensial:detail", args=[self.kredensial.pk]))
        self.assertTrue(self.assert_konsisten())
        self.assertEqual(ExportPDF.objects.filter(kredensial_id=self.kredensial.pk).count(), 1)
        self.assertEqual(self.segar().status, StatusKredensial.WAITING_SIGNED_DOCUMENT)

    @skipUnless(TEMPLATE_ADA, "template PDF resmi belum tersedia")
    def test_c_hapus_menang_export_ditolak_terkendali(self):
        self.lengkapi()
        url_generate = reverse("export_pdf:generate", args=[self.kredensial.pk])
        jeda = Jeda("hapus")
        with mock.patch.object(services, "_hapus_isian_dan_jejak", jeda.fungsi(services._hapus_isian_dan_jejak)):
            th = self.post("hapus", self.url_hapus)
            self.assertTrue(jeda.masuk.wait(15))
            te = self.post("export", url_generate)
            self.assertTrue(self.menunggu_lock(), "export harus menunggu hapus")
            jeda.lanjut.set()
            self.tunggu(th, te)
        self.assert_tanpa_500()
        self.assertEqual(self.hasil["export"]["Location"], reverse("kredensial:dashboard"))
        self.assertFalse(self.assert_konsisten())
        self.assertEqual(ExportPDF.objects.count(), 0, "metadata export yatim")

    # --- D: hapus vs edit Sarpras (kunci baris AspekSarpras vs kunci baris kredensial) -----------------
    def _d(self, duluan):
        self.siapkan_penuh()
        log_awal = LogSarpras.objects.filter(kredensial_id=self.kredensial.pk).count()
        url = reverse("sarpras:sarpras", args=[self.kredensial.pk])
        if duluan == "edit":  # edit sudah memegang FOR UPDATE baris AspekSarpras saat save()
            jeda = Jeda("edit")
            target = mock.patch.object(AspekSarpras, "save", jeda.fungsi(AspekSarpras.save))
        else:
            jeda = Jeda("hapus")
            target = mock.patch.object(services, "_hapus_isian_dan_jejak", jeda.fungsi(services._hapus_isian_dan_jejak))
        with target:
            pertama = self.post("edit", url, self.data_sarpras()) if duluan == "edit" else self.post("hapus", self.url_hapus)
            self.assertTrue(jeda.masuk.wait(15))
            kedua = self.post("hapus", self.url_hapus) if duluan == "edit" else self.post("edit", url, self.data_sarpras())
            menunggu = self.menunggu_lock()
            jeda.lanjut.set()
            self.tunggu(pertama, kedua)
        self.assert_tanpa_500()
        ada = self.assert_konsisten()
        if ada:  # hapus kalah: edit yang menang tersimpan utuh, tidak ada yang terhapus
            self.assertGreater(LogSarpras.objects.filter(kredensial_id=self.kredensial.pk).count(), log_awal)
            self.assertTrue(Dokumen.objects.filter(kredensial_id=self.kredensial.pk).exists())
        return menunggu, ada

    def test_d1_edit_sarpras_duluan_vs_hapus(self):
        menunggu, ada = self._d("edit")
        self.assertTrue(menunggu)
        print(f"\n[D1] edit duluan: status={self.status()} kredensial_masih_ada={ada}")

    def test_d2_hapus_duluan_vs_edit_sarpras(self):
        menunggu, ada = self._d("hapus")
        self.assertTrue(menunggu)
        print(f"\n[D2] hapus duluan: status={self.status()} kredensial_masih_ada={ada}")

    # --- E/F: hapus vs upload dokumen (pertama / pengganti) -------------------------------------------
    def _upload(self, duluan, pengganti):
        if pengganti:
            self.siapkan_penuh()  # sudah ada Izin Operasional current -> upload mengunci & mengganti baris lama
        data = {"izin-berkas": unggah_pdf("race.pdf", "race")}
        if duluan == "upload":
            jeda = Jeda("upload")
            target = mock.patch(
                "apps.kredensial.services.tandai_data_berubah", jeda.fungsi(services.tandai_data_berubah)
            )  # dipanggil upload SETELAH baris Dokumen baru di-INSERT (transaksi belum commit)
        else:
            jeda = Jeda("hapus")
            target = mock.patch.object(services, "_hapus_isian_dan_jejak", jeda.fungsi(services._hapus_isian_dan_jejak))
        with target:
            pertama = self.post("upload", self.url_upload(), data) if duluan == "upload" else self.post("hapus", self.url_hapus)
            self.assertTrue(jeda.masuk.wait(15))
            kedua = self.post("hapus", self.url_hapus) if duluan == "upload" else self.post("upload", self.url_upload(), data)
            time.sleep(1.5)  # beri waktu request kedua mencapai titik tunggu / deadlock
            jeda.lanjut.set()
            self.tunggu(pertama, kedua)
        self.assert_tanpa_500()
        return self.assert_konsisten()

    def test_e1_upload_pertama_duluan_vs_hapus(self):
        ada = self._upload("upload", pengganti=False)
        print(f"\n[E1] upload pertama duluan: status={self.status()} kredensial_masih_ada={ada}")

    def test_e2_hapus_duluan_vs_upload_pertama(self):
        ada = self._upload("hapus", pengganti=False)
        print(f"\n[E2] hapus duluan vs upload pertama: status={self.status()} kredensial_masih_ada={ada}")

    def test_f1_upload_pengganti_duluan_vs_hapus(self):
        ada = self._upload("upload", pengganti=True)
        print(f"\n[F1] upload pengganti duluan: status={self.status()} kredensial_masih_ada={ada}")

    def test_f2_hapus_duluan_vs_upload_pengganti(self):
        ada = self._upload("hapus", pengganti=True)
        print(f"\n[F2] hapus duluan vs upload pengganti: status={self.status()} kredensial_masih_ada={ada}")
