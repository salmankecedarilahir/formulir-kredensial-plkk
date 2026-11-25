"""RBAC Kanwil / Kantor Cabang (apps.accounts.cakupan). Semua akun dan data FIKTIF.

Skenario uji ulang IT Security: akses lintas KC, lintas Kanwil, manipulasi ID pengajuan, unduh dokumen Kanwil lain, ubah jawaban
pengajuan lain, membuat pengajuan untuk kantor lain, akun login tanpa penugasan, dan saklar mati (perilaku lama).
"""

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import Client, TestCase, override_settings

from apps.accounts.models import PenugasanAkses
from apps.documents.models import Dokumen, JenisDokumen
from apps.kredensial.models import Kredensial
from apps.monitoring.tests.base import DataMonitoring
from apps.plkb.models import KredensialPLKB

RBAC = dict(AUTH_WAJIB=True, RBAC_CABANG_AKTIF=True, KREDENSIAL_PER_BROWSER_AKTIF=True, PLKB_AKTIF=True,
            PLKK_MAINTENANCE_MODE=False, PLKK_TERTUTUP_TANPA_LOGIN=False)


@override_settings(**RBAC)
class CakupanCabangTest(DataMonitoring, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.siapkan_data()
        cls.k_rs_a1 = cls.rs(cls.rs_1)        # KANWIL A, KC A1
        cls.k_rs_a2 = cls.rs(cls.rs_2)        # KANWIL A, KC A2
        cls.k_kl_b1 = cls.pratama(cls.klinik)  # KANWIL B, KC B1
        cls.dok_a2 = Dokumen.objects.create(kredensial=cls.k_rs_a2, jenis=JenisDokumen.SIP, file="legalitas/" + "b" * 32 + ".pdf",
                                            nama_file_asli="sip.pdf", tipe_file="PDF", ukuran_byte=10, sha256="0" * 64)
        cls.plkb_a1 = KredensialPLKB.objects.create(wilayah=cls.w_a, kantor=cls.k_a1, nama="PLKB Sintetis A1", periode=2027)
        cls.plkb_b1 = KredensialPLKB.objects.create(wilayah=cls.w_b, kantor=cls.k_b1, nama="PLKB Sintetis B1", periode=2027)
        User = get_user_model()
        cls.kc_a1 = User.objects.create_user("kc-a1@contoh.invalid")
        cls.kanwil_a = User.objects.create_user("kanwil-a@contoh.invalid")
        cls.pusat = User.objects.create_user("pusat@contoh.invalid")
        cls.tanpa = User.objects.create_user("tanpa-penugasan@contoh.invalid")
        PenugasanAkses.objects.create(user=cls.kc_a1, peran="KC", wilayah=cls.w_a, kantor=cls.k_a1)
        PenugasanAkses.objects.create(user=cls.kanwil_a, peran="KANWIL", wilayah=cls.w_a)
        PenugasanAkses.objects.create(user=cls.pusat, peran="PUSAT")

    def klien(self, user):
        c = Client()
        c.force_login(user)
        return c

    def test_kc_hanya_kantornya_lintas_kc_dan_kanwil_404(self):
        c = self.klien(self.kc_a1)
        self.assertEqual(c.get(f"/kredensial/{self.k_rs_a1.pk}/").status_code, 200)
        for k in (self.k_rs_a2, self.k_kl_b1):  # KC lain satu Kanwil, dan Kanwil lain
            for sufiks in ("", "identitas/", "legalitas/", "review/", "sdm/", "sarana-prasarana/", "aspek-lainnya/", "pratama/",
                           "pratama/hasil/", "dokumen-akhir/v1/unduh/"):
                self.assertEqual(c.get(f"/kredensial/{k.pk}/{sufiks}").status_code, 404, f"{k.pk}/{sufiks}")
        self.assertEqual(c.get(f"/kredensial/{self.k_rs_a2.pk}/legalitas/dokumen/{self.dok_a2.pk}/unduh/").status_code, 404)
        self.assertEqual(c.post(f"/kredensial/{self.k_rs_a2.pk}/identitas/", {"aksi": "simpan"}).status_code, 404)
        self.assertEqual(c.get(f"/plkb/{self.plkb_b1.pk}/hasil/").status_code, 404)
        self.assertEqual(c.get(f"/plkb/{self.plkb_a1.pk}/hasil/").status_code, 200)

    def test_kanwil_lihat_satu_kanwil_tanpa_tulis(self):
        c = self.klien(self.kanwil_a)
        self.assertEqual(c.get(f"/kredensial/{self.k_rs_a1.pk}/").status_code, 200)
        self.assertEqual(c.get(f"/kredensial/{self.k_rs_a2.pk}/").status_code, 200)
        self.assertEqual(c.get(f"/kredensial/{self.k_kl_b1.pk}/pratama/hasil/").status_code, 404)
        self.assertEqual(c.post(f"/kredensial/{self.k_rs_a1.pk}/identitas/", {"aksi": "simpan"}).status_code, 403)
        self.assertEqual(c.post("/kredensial/baru/", {}).status_code, 403)

    def test_pusat_nasional_hanya_baca(self):
        c = self.klien(self.pusat)
        for k in (self.k_rs_a1, self.k_rs_a2):
            self.assertEqual(c.get(f"/kredensial/{k.pk}/").status_code, 200)
        self.assertEqual(c.post(f"/kredensial/{self.k_rs_a2.pk}/identitas/", {"aksi": "simpan"}).status_code, 403)
        self.assertEqual(c.post(f"/plkb/{self.plkb_b1.pk}/formulir/", {"aksi": "draft"}).status_code, 403)

    def test_tanpa_penugasan_403_semua_halaman(self):
        c = self.klien(self.tanpa)
        for url in ("/", "/kredensial/baru/", f"/kredensial/{self.k_rs_a1.pk}/", "/faskes/api/kantor/?wilayah=1", "/plkb/baru/"):
            self.assertEqual(c.get(url).status_code, 403, url)

    def test_dashboard_dan_api_disaring_server(self):
        c = self.klien(self.kc_a1)
        r = c.get("/")
        self.assertEqual(r.status_code, 200)
        pk_tampil = {k.pk for k in r.context["kredensial_terbaru"]}
        self.assertEqual(pk_tampil, {self.k_rs_a1.pk})
        kantor = c.get(f"/faskes/api/kantor/?wilayah={self.w_a.pk}").json()["results"]
        self.assertEqual([k["id"] for k in kantor], [self.k_a1.pk])
        faskes = c.get(f"/faskes/api/faskes/?wilayah={self.w_a.pk}").json()["results"]
        self.assertEqual({f["id"] for f in faskes}, {self.rs_1.pk})

    def test_buat_pengajuan_untuk_kantor_lain_ditolak(self):
        c = self.klien(self.kc_a1)
        sebelum = Kredensial.objects.count()
        r = c.post("/kredensial/baru/", {"wilayah": self.w_a.pk, "kantor": self.k_a2.pk, "faskes": self.rs_2.pk, "periode": 2027})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(Kredensial.objects.count(), sebelum)
        r = c.post("/plkb/baru/", {"wilayah": self.w_b.pk, "kantor": self.k_b1.pk, "nama": "PLKB Titipan", "periode": 2027})
        self.assertIn(r.status_code, (200, 403))
        self.assertFalse(KredensialPLKB.objects.filter(nama="PLKB Titipan").exists())

    def test_saklar_mati_perilaku_lama(self):
        with override_settings(RBAC_CABANG_AKTIF=False):
            c = self.klien(self.tanpa)
            self.assertEqual(c.get(f"/kredensial/{self.k_rs_a2.pk}/").status_code, 200)

    def test_perintah_kelola_penugasan(self):
        call_command("kelola_penugasan", "--tetapkan", "tanpa-penugasan@contoh.invalid", "--peran", "KC", "--kantor", str(self.k_b1.pk))
        p = PenugasanAkses.objects.get(user=self.tanpa)
        self.assertEqual((p.peran, p.wilayah_id, p.kantor_id, p.aktif), ("KC", self.w_b.pk, self.k_b1.pk, True))
        call_command("kelola_penugasan", "--cabut", "tanpa-penugasan@contoh.invalid")
        self.assertFalse(PenugasanAkses.objects.get(user=self.tanpa).aktif)
