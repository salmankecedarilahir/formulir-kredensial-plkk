"""Filter tanggal operasional ekspor (data SINTETIS). Batas: 11 November 2026 00.00 WIB, berdasarkan `created_at` asli."""

import hashlib
from datetime import datetime, timezone as dt_timezone
from itertools import product
from zoneinfo import ZoneInfo

from django.contrib.auth.models import Permission
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.documents.models import Dokumen
from apps.kredensial.models import IdentitasPLKK, Kredensial, StatusKredensial
from apps.monitoring import queries
from apps.monitoring.ekspor_data import BATAS_OPERASIONAL
from apps.monitoring.models import EksporMonitoring, LogEksporMonitoring
from apps.plkb.models import KredensialPLKB

from .base import DataMonitoring, akun, masuk

WIB = ZoneInfo("Asia/Jakarta")
T_2359 = datetime(2026, 11, 10, 23, 59, tzinfo=WIB)
T_0000 = datetime(2026, 11, 11, 0, 0, tzinfo=WIB)
T_0001 = datetime(2026, 11, 11, 0, 1, tzinfo=WIB)
T_LAMA = datetime(2026, 11, 5, 9, 0, tzinfo=WIB)
T_BARU = datetime(2026, 11, 15, 10, 0, tzinfo=WIB)


def buat_pada(obj, dibuat, diubah=None):
    """Set the original creation time of synthetic test rows (auto_now_add cannot be passed to create())."""
    type(obj).objects.filter(pk=obj.pk).update(created_at=dibuat, updated_at=diubah or dibuat)
    return obj


@override_settings(MONITORING_EKSPOR_AKTIF=True, PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class TanggalOperasionalEksporTests(DataMonitoring, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.siapkan_data()
        cls.user = akun()
        cls.user.user_permissions.add(Permission.objects.get(content_type__app_label="monitoring", codename="ekspor_nasional"))
        S = StatusKredensial
        # RS around the boundary (Kanwil A, cabang A1)
        cls.r_2359 = buat_pada(cls.rs(cls.rs_1, versi=1), T_2359)
        cls.r_0000 = buat_pada(cls.rs(cls.rs_1, versi=2), T_0000)
        cls.r_0001 = buat_pada(cls.rs(cls.rs_1, versi=3, status=S.COMPLETED), T_0001)
        # Old draft edited after the boundary, and a new resubmission of the same faskes (Kanwil A, cabang A2)
        cls.draft_lama = buat_pada(cls.rs(cls.rs_2, versi=1), T_LAMA, diubah=T_BARU)
        IdentitasPLKK.objects.create(kredensial=cls.draft_lama, alamat="Diedit sesudah batas")
        cls.ulang_baru = buat_pada(cls.rs(cls.rs_2, versi=2, status=S.IN_PROGRESS), T_BARU)
        # Pratama, Faskes Baru and PLKB (Kanwil B, cabang B1), each old and new
        cls.pr_lama = buat_pada(cls.pratama(cls.klinik, versi=1), T_LAMA)
        cls.pr_baru = buat_pada(cls.pratama(cls.klinik, versi=2), T_BARU)
        cls.fb_lama = buat_pada(cls.faskes_baru(cls.baru, versi=1), T_LAMA)
        cls.fb_baru = buat_pada(cls.faskes_baru(cls.baru, versi=2), T_BARU)
        cls.pl_lama = buat_pada(cls.plkb(cls.w_b, cls.k_b1, "PLKB Sintetis", nomor=1), T_LAMA)
        cls.pl_baru = buat_pada(cls.plkb(cls.w_b, cls.k_b1, "PLKB Sintetis", nomor=2), T_BARU)
        for obj in (cls.r_2359, cls.r_0000):
            data = f"lampiran sintetis {obj.pk}".encode()
            Dokumen.objects.create(kredensial=obj, jenis="SIP", file=f"legalitas/sip/{obj.pk:032x}.pdf", nama_file_asli="uji.pdf",
                                   tipe_file="PDF", ukuran_byte=len(data), sha256=hashlib.sha256(data).hexdigest())
        cls.baru_semua = {("KREDENSIAL", str(o.pk)) for o in (cls.r_0000, cls.r_0001, cls.ulang_baru, cls.pr_baru, cls.fb_baru)}
        cls.baru_semua.add(("PLKB", str(cls.pl_baru.pk)))
        cls.lama_semua = {("KREDENSIAL", str(o.pk)) for o in (cls.r_2359, cls.draft_lama, cls.pr_lama, cls.fb_lama)}
        cls.lama_semua.add(("PLKB", str(cls.pl_lama.pk)))

    def setUp(self):
        masuk(self.client)

    def mulai(self, **data):
        # Reset the per-account burst and active-inventory limits (covered elsewhere) so many scopes fit in one test.
        LogEksporMonitoring.objects.filter(aksi="PERMOHONAN").delete()
        EksporMonitoring.objects.filter(berakhir__gt=timezone.now()).update(berakhir=timezone.now())
        return self.client.post(reverse("monitoring:ekspor_mulai"), {"lampiran": "on", **data})

    @staticmethod
    def anggota(job):
        return {(row[0], row[1]) for row in job["anggota"]}

    def test_batas_tepat_wib_dan_utc(self):
        self.assertEqual(BATAS_OPERASIONAL, datetime(2026, 11, 10, 17, 0, tzinfo=dt_timezone.utc))
        for tz in ("Asia/Jakarta", "UTC"):
            with self.subTest(TIME_ZONE=tz), self.settings(TIME_ZONE=tz):
                ids = self.anggota(self.mulai(wilayah=self.w_a.pk, kantor=self.k_a1.pk).json())
                self.assertNotIn(("KREDENSIAL", str(self.r_2359.pk)), ids)  # 10 Nov 23.59 WIB
                self.assertIn(("KREDENSIAL", str(self.r_0000.pk)), ids)  # 11 Nov 00.00 WIB, exactly on the boundary
                self.assertIn(("KREDENSIAL", str(self.r_0001.pk)), ids)  # 11 Nov 00.01 WIB

    def test_default_nasional_hanya_operasional_semua_jenis(self):
        job = self.mulai().json()
        self.assertEqual(self.anggota(job), self.baru_semua)
        self.assertEqual(job["jumlah"], 6)
        self.assertEqual(job["pra_operasional"], {"batas": "2026-11-11T00:00:00+07:00", "disertakan": False, "jumlah": 5})
        self.assertEqual(job["filter"]["sertakan_pra_operasional"], False)
        self.assertEqual(job["filter"]["batas_operasional"], "2026-11-11T00:00:00+07:00")
        self.assertEqual(job["jumlah_file"], 1)  # attachments follow membership: only the new submission's file
        kategori = {row[5] for row in job["anggota"]}
        self.assertEqual(kategori, {"RS", "PRATAMA", "FASKES_BARU", "PLKB"})

    def test_draft_lama_diedit_sesudah_batas_tetap_dikecualikan_dan_ulang_baru_ikut(self):
        self.assertGreaterEqual(Kredensial.objects.get(pk=self.draft_lama.pk).updated_at, BATAS_OPERASIONAL)
        ids = self.anggota(self.mulai(wilayah=self.w_a.pk, kantor=self.k_a2.pk).json())
        self.assertEqual(ids, {("KREDENSIAL", str(self.ulang_baru.pk))})

    def test_checkbox_menyertakan_data_lama_di_semua_cakupan(self):
        cakupan = {
            "nasional": {},
            "kanwil": {"wilayah": self.w_a.pk},
            "cabang": {"wilayah": self.w_b.pk, "kantor": self.k_b1.pk},
            "satu_rs_lama": {"sumber": "KREDENSIAL", "objek_id": self.r_2359.pk},
            "satu_plkb_lama": {"sumber": "PLKB", "objek_id": str(self.pl_lama.pk)},
        }
        harapan = {"nasional": (6, 5), "kanwil": (3, 2), "cabang": (3, 3), "satu_rs_lama": (0, 1), "satu_plkb_lama": (0, 1)}
        for nama, data in cakupan.items():
            with self.subTest(cakupan=nama):
                default = self.mulai(**data).json()
                semua = self.mulai(sertakan_pra_operasional="on", **data).json()
                self.assertEqual((default["jumlah"], default["pra_operasional"]["jumlah"]), harapan[nama])
                self.assertEqual(semua["jumlah"], default["jumlah"] + default["pra_operasional"]["jumlah"])
                self.assertEqual(semua["pra_operasional"], {**default["pra_operasional"], "disertakan": True})
                self.assertTrue(self.anggota(default) <= self.anggota(semua))
                self.assertFalse(self.anggota(default) & self.lama_semua)
        self.assertEqual(self.anggota(self.mulai(sertakan_pra_operasional="on").json()), self.baru_semua | self.lama_semua)

    def test_rekonsiliasi_dengan_filter_jenis_status_kanwil_cabang(self):
        lokasi = [{}, {"wilayah": self.w_a.pk}, {"wilayah": self.w_b.pk, "kantor": self.k_b1.pk}]
        jenis = ["", "RS", "PRATAMA", "FASKES_BARU", "PLKB"]
        status = ["", "DRAFT", "IN_PROGRESS", "COMPLETED"]
        for lok, j, s in product(lokasi, jenis, status):
            with self.subTest(lokasi=lok, jenis=j, status=s):
                default = self.mulai(jenis=j, status=s, **lok).json()
                semua = self.mulai(jenis=j, status=s, sertakan_pra_operasional="on", **lok).json()
                self.assertEqual(semua["jumlah"], default["jumlah"] + default["pra_operasional"]["jumlah"])
                self.assertFalse(self.anggota(default) & self.lama_semua)
                self.assertEqual(self.anggota(semua) - self.anggota(default), self.anggota(semua) & self.lama_semua)

    def test_audit_mencatat_pilihan(self):
        self.mulai()
        self.mulai(sertakan_pra_operasional="on")
        log = list(LogEksporMonitoring.objects.filter(aksi="INVENTARIS", hasil="SIAP").order_by("pk").values_list("rincian", flat=True))
        self.assertEqual([r["filter"]["sertakan_pra_operasional"] for r in log], [False, True])
        self.assertEqual([r["pra_operasional"]["disertakan"] for r in log], [False, True])
        self.assertEqual({r["pra_operasional"]["jumlah"] for r in log}, {5})

    def test_nilai_tidak_sah_ditolak_dan_url_tidak_mencentang(self):
        for nilai in ("true", "1", "yes", "on "):
            with self.subTest(nilai=nilai):
                response = self.mulai(sertakan_pra_operasional=nilai)
                self.assertEqual((response.status_code, response.json()["galat"]), (400, "FILTER_TIDAK_VALID"))
        html = self.client.get(reverse("monitoring:ekspor") + "?sertakan_pra_operasional=on&lampiran=on").content.decode()
        self.assertIn("Default: pengajuan yang dibuat mulai 11 November 2026 (00.00 WIB). Data pengujian sebelumnya tidak disertakan.", html)
        self.assertIn("Sertakan pengajuan sebelum 11 November 2026 (data pengujian awal)", html)
        tag = html[html.index('name="sertakan_pra_operasional"'):]
        self.assertNotIn("checked", tag[:tag.index(">")])
        self.assertEqual(self.client.get(reverse("monitoring:ekspor_mulai") + "?sertakan_pra_operasional=on").status_code, 405)

    def test_tanpa_izin_ekspor_tidak_dapat_memakai_opsi(self):
        lain = akun("pemantau-tanpa-ekspor")
        self.client.logout()
        masuk(self.client, "pemantau-tanpa-ekspor")
        self.assertEqual(self.mulai(sertakan_pra_operasional="on").status_code, 403)
        self.assertEqual(self.client.get(reverse("monitoring:ekspor")).status_code, 403)
        self.assertTrue(lain.is_active)

    def test_keanggotaan_dibekukan_dan_dipertahankan_berlapis(self):
        job = self.mulai(wilayah=self.w_a.pk, kantor=self.k_a1.pk).json()
        part = self.client.get(job["bagian"][0]["url"]).json()
        target = next(a for a in part["anggota"] if a["id"] == str(self.r_0000.pk))
        Kredensial.objects.filter(pk=self.r_0000.pk).update(created_at=T_LAMA)  # simulated drift after inventory
        self.assertEqual(self.client.get(target["url"]).status_code, 404)
        ulang = self.client.get(job["bagian"][0]["url"]).json()
        self.assertEqual(next(a for a in ulang["anggota"] if a["id"] == str(self.r_0000.pk))["galat"], "CAKUPAN_BERUBAH")

    def test_monitoring_nasional_tidak_berubah(self):
        semua_k = Kredensial.objects.filter(pk__in=[int(i) for s, i in self.baru_semua | self.lama_semua if s == "KREDENSIAL"])
        response = self.client.get(reverse("monitoring:dashboard"))
        statistik = response.context["statistik"]
        self.assertEqual(statistik["total_pengajuan"], 11)  # old test-period rows still counted nationally
        self.assertEqual(statistik["total_pengajuan"], semua_k.count() + KredensialPLKB.objects.count())
        dasar = queries.statistik(*queries._dasar())
        self.assertEqual({k: statistik[k] for k in dasar}, dasar)
        sebelum = list(Kredensial.objects.order_by("pk").values_list("pk", "created_at", "updated_at", "status"))
        self.mulai()
        self.mulai(sertakan_pra_operasional="on")
        self.assertEqual(list(Kredensial.objects.order_by("pk").values_list("pk", "created_at", "updated_at", "status")), sebelum)
