import io
import re
from django.test import TestCase, override_settings
from django.urls import reverse
from pypdf import PdfReader
from apps.faskes.models import Faskes, JenisFaskes, KantorCabang, Wilayah
from apps.kredensial.models import Kredensial
from apps.kredensial.services import buat_kredensial
from apps.pratama import katalog
from apps.pratama.models import FormulirPratama
from apps.pratama.scoring import hitung
from .test_pratama import dokumen_lengkap, jawaban_max, jawaban_total


def teks_pdf(isi):
    reader = PdfReader(io.BytesIO(isi))
    return reader, re.sub(r"\s+", " ", " ".join(p.extract_text() for p in reader.pages))


IDENTITAS = dict(alamat="Jl. Sintetis No. 1\nKelurahan Uji, Kota Contoh", kode_pos="00123", nomor_telepon="081200000001",
                 email="klinik@example.test", npwp="01.234.567.8-901.000", status_kepemilikan="Swasta",
                 dokter_penanggung_jawab="dr. Sintetis Ñandú", telepon_dokter="081200000002",
                 nama_pemilik="Pemilik Sintetis", telepon_pemilik="081200000003", email_pemilik="pemilik@example.test",
                 kota_penilaian="Kota Contoh", tanggal_penilaian="2026-03-09", tim_penilai="Tim Sintetis",
                 jabatan_tim="Ketua Tim", kepala_kantor="Kepala Sintetis")


@override_settings(KLASIFIKASI_FASKES_AKTIF=True, FORMULIR_PRATAMA_AKTIF=True, AUTH_WAJIB=False)
class PdfPratamaTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.w = Wilayah.objects.create(nama="KANWIL SINTETIS")
        cls.kantor = KantorCabang.objects.create(wilayah=cls.w, nama="KANTOR SINTETIS")
        cls.fs = {j: Faskes.objects.create(wilayah=cls.w, kantor=cls.kantor, kode_faskes=f"SINT-{i}",
                                           nama_faskes=f"FASKES {j} SINTETIS", jenis_faskes=j)
                  for i, j in enumerate(JenisFaskes.values)}

    def setUp(self):
        dokumen_lengkap(self)

    def alur_dari_halaman_buat_draft(self, jenis):
        """Halaman Buat Draft existing -> formulir Pratama -> simpan lengkap -> hasil -> PDF."""
        f = self.fs[jenis]
        r = self.client.post(reverse("kredensial:baru"), dict(wilayah=self.w.pk, kantor=self.kantor.pk, faskes=f.pk,
                                                              periode=2027, jenis_formulir="RS", jenis="RUMAH_SAKIT"))
        k = Kredensial.objects.get(faskes=f)
        self.assertRedirects(r, reverse("pratama:formulir", args=[k.pk]))
        return k

    def isi(self, k, jawaban=None, **ident):
        legalitas = {i["kode"]: "YA" for i in katalog.LEGALITAS}
        data = {**IDENTITAS, **ident, **legalitas, **(jawaban or jawaban_max()), "revisi": str(k.pratama.revisi), "aksi": "selesai"}
        r = self.client.post(reverse("pratama:formulir", args=[k.pk]), data)
        self.assertRedirects(r, reverse("pratama:hasil", args=[k.pk]))
        k.refresh_from_db()

    def ambil_pdf(self, k):
        r = self.client.get(reverse("pratama:pdf", args=[k.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r["Content-Type"], "application/pdf")
        self.assertIn("no-store", r["Cache-Control"])
        isi = r.content
        self.assertTrue(isi.startswith(b"%PDF-") and isi.rstrip().endswith(b"%%EOF") and len(isi) > 4000)
        return isi

    def test_klinik_dan_puskesmas_alur_lengkap_sampai_pdf(self):
        for jenis, label in (("KLINIK", "Klinik"), ("PUSKESMAS", "Pusat kesehatan masyarakat")):
            with self.subTest(jenis=jenis):
                k = self.alur_dari_halaman_buat_draft(jenis)
                jawaban = jawaban_total(103)  # 73,57% -> B
                self.isi(k, jawaban)
                hasil_web = self.client.get(reverse("pratama:hasil", args=[k.pk])).context["hasil"]
                reader, teks = teks_pdf(self.ambil_pdf(k))
                self.assertEqual(hasil_web["total"], 103)
                self.assertEqual(hasil_web["kategori"], "B")
                for unsur in ("Formulir Kredensialing PLKK Pratama", k.nama_faskes_snapshot, f"(•) {label}",
                              "(•) Swasta", "Ñandú", "Pemilik Sintetis", "A. ASPEK LEGALITAS",
                              "B. ASPEK SUMBER DAYA MANUSIA", "C. ASPEK SARANA DAN PRASARANA", "D. ASPEK LAINNYA",
                              "Nilai Aspek (a)", "Nilai Aspek (b)", "Nilai Aspek (c)", "Total Nilai Akhir",
                              "Total Nilai Akhir/140", "73,57%", "Kategori Kredensial: B", "NILAI KREDENSIALING", "50% - 75%",
                              "Menyetujui,", "Kepala", "Tim Penilai", "Kepala Sintetis", "Tim Sintetis",
                              "Kota Contoh, 9 Maret 2026", "Ketua Tim", "Kelurahan Uji"):
                    self.assertIn(unsur, teks)
                # setiap butir dan skor aspek tercetak
                for item in katalog.ITEM_SKOR:
                    self.assertIn(re.sub(r"\s+", " ", item["label"]), teks)
                for r in hasil_web["aspek"]:
                    self.assertTrue(r["nilai"] is not None)
                self.assertGreaterEqual(len(reader.pages), 2)

    def test_skor_di_pdf_sama_dengan_website_untuk_seluruh_kategori(self):
        for total, kategori in ((140, "A"), (106, "A"), (105, "B"), (70, "B"), (69, "C"), (4, "C")):
            with self.subTest(total=total):
                f = Faskes.objects.create(wilayah=self.w, kantor=self.kantor, kode_faskes=f"T-{total}",
                                          nama_faskes=f"KLINIK UJI {total}", jenis_faskes="KLINIK")
                k = buat_kredensial(faskes=f, periode=2026)
                jawaban = jawaban_total(total)
                for i in katalog.ITEM_SKOR:
                    jawaban.setdefault(i["kode"], i["pilihan"][0]["kode"])
                self.isi(k, jawaban)
                h = hitung(FormulirPratama.objects.get(kredensial=k).jawaban)
                self.assertEqual((h["total"], h["kategori"]), (total, kategori))
                _, teks = teks_pdf(self.ambil_pdf(k))
                self.assertIn("Total Nilai Akhir/140", teks)
                self.assertIn(f"{str(h['persentase']).replace('.', ',')}%", teks)
                self.assertIn(f"Kategori Kredensial: {kategori}", teks)
                self.assertRegex(teks, rf"Total Nilai Akhir {total}\b")

    def test_balai_dan_praktik_bersama_membuka_pratama_dan_rs_tetap_rs(self):
        for jenis in ("BALAI_PENGOBATAN", "PRAKTIK_DOKTER_BERSAMA"):
            k = self.alur_dari_halaman_buat_draft(jenis)
            self.assertEqual(k.jenis_formulir, "PRATAMA")
        f = self.fs["RUMAH_SAKIT"]
        r = self.client.post(reverse("kredensial:baru"), dict(wilayah=self.w.pk, kantor=self.kantor.pk, faskes=f.pk, periode=2027))
        rs = Kredensial.objects.get(faskes=f)
        self.assertRedirects(r, reverse("kredensial:identitas", args=[rs.pk]))
        self.assertEqual(self.client.get(reverse("pratama:pdf", args=[rs.pk])).status_code, 404)

    def test_pdf_ditolak_bila_isian_belum_lengkap(self):
        k = self.alur_dari_halaman_buat_draft("KLINIK")
        url = reverse("pratama:pdf", args=[k.pk])
        self.assertRedirects(self.client.get(url), reverse("pratama:hasil", args=[k.pk]))  # draft kosong
        self.client.post(reverse("pratama:formulir", args=[k.pk]), dict(revisi="0", aksi="draft", alamat="x", sdm_37="r38"))
        r = self.client.get(url)
        self.assertEqual(r.status_code, 302)
        self.assertNotEqual(r.get("Content-Type"), "application/pdf")
        self.assertFalse(FormulirPratama.objects.get(kredensial=k).selesai)

    def test_tidak_ada_kebocoran_antar_faskes_dan_id_tidak_dikenal(self):
        a = self.alur_dari_halaman_buat_draft("KLINIK")
        self.isi(a, alamat="ALAMAT-RAHASIA-A", nama_pemilik="PEMILIK-A")
        b = self.alur_dari_halaman_buat_draft("PUSKESMAS")
        self.isi(b, alamat="ALAMAT-B", nama_pemilik="PEMILIK-B")
        _, teks_a = teks_pdf(self.ambil_pdf(a))
        _, teks_b = teks_pdf(self.ambil_pdf(b))
        self.assertIn("ALAMAT-RAHASIA-A", teks_a)
        self.assertNotIn("ALAMAT-RAHASIA-A", teks_b)
        self.assertNotIn("PEMILIK-A", teks_b)
        self.assertNotIn(a.nama_faskes_snapshot, teks_b)
        self.assertEqual(self.client.get(reverse("pratama:pdf", args=[999999])).status_code, 404)

    def test_karakter_khusus_dan_teks_panjang_tidak_memotong_halaman(self):
        k = self.alur_dari_halaman_buat_draft("KLINIK")
        panjang = " ".join(f"Baris{n} Jalan Panjang & <b>Sintetis</b> “kutip” é ü ñ – —" for n in range(32))
        self.isi(k, alamat=panjang, dokter_penanggung_jawab="Dr. Aña <script>&amp;")
        reader, teks = teks_pdf(self.ambil_pdf(k))
        self.assertIn("Baris31", teks)
        self.assertIn("<b>Sintetis</b>", teks)  # markup pengguna dicetak apa adanya, tidak diproses
        self.assertIn("Aña <script>&amp;", teks)
        for halaman in reader.pages:
            self.assertGreater(len(halaman.extract_text()), 40)

    def test_glyph_tak_tersedia_diganti_tanda_tanya_bukan_gagal(self):
        k = self.alur_dari_halaman_buat_draft("KLINIK")
        self.isi(k, alamat="Alamat 日本語 sintetis")
        _, teks = teks_pdf(self.ambil_pdf(k))
        self.assertIn("Alamat ??? sintetis", teks)

    def test_pengesahan_kosong_tidak_dikarang(self):
        k = self.alur_dari_halaman_buat_draft("KLINIK")
        self.isi(k, kota_penilaian="", tanggal_penilaian="", tim_penilai="", jabatan_tim="", kepala_kantor="")
        _, teks = teks_pdf(self.ambil_pdf(k))
        self.assertNotIn("(Nama Tim Penilai)", teks)  # kosong: dibiarkan kosong untuk ditulis tangan
        self.assertNotIn("(Nama Kepala Kantor Cabang)", teks)
        self.assertIn("Menyetujui,", teks)
        self.assertIn("Kepala", teks)
        self.assertNotIn("Kepala Sintetis", teks)
        self.assertNotIn("Tim Sintetis", teks)

    def test_dasar_nama_tetap_memakai_jenis_snapshot_tanpa_blok_administrasi(self):
        k = self.alur_dari_halaman_buat_draft("KLINIK")
        Kredensial.objects.filter(pk=k.pk).update(dasar_formulir="NAMA")
        k.refresh_from_db()
        Faskes.objects.filter(pk=k.faskes_id).update(jenis_faskes="BELUM_DIVERIFIKASI")
        self.isi(k)
        _, teks = teks_pdf(self.ambil_pdf(k))
        self.assertIn("(•) Klinik", teks)
        self.assertNotIn("Kode Faskes", teks)

    def test_pdf_baca_saja_tidak_mengubah_data(self):
        k = self.alur_dari_halaman_buat_draft("KLINIK")
        self.isi(k)
        sebelum = (FormulirPratama.objects.values().get(kredensial=k), Kredensial.objects.values().get(pk=k.pk))
        self.ambil_pdf(k)
        self.assertEqual(sebelum, (FormulirPratama.objects.values().get(kredensial=k), Kredensial.objects.values().get(pk=k.pk)))

    def test_seluruh_halaman_pdf_monokrom_untuk_cetak_formal(self):
        from apps.export_pdf.tests.design_checks import assert_monochrome
        k = self.alur_dari_halaman_buat_draft("KLINIK")
        self.isi(k)
        assert_monochrome(self, self.ambil_pdf(k))

    def test_alamat_multihalaman_dan_pengesahan_tetap_utuh(self):
        k = self.alur_dari_halaman_buat_draft("KLINIK")
        panjang = "\n".join(f"Lokasi{n:03d} Sintetis" for n in range(95))
        self.isi(k, alamat=panjang)
        reader, teks = teks_pdf(self.ambil_pdf(k))
        for n in range(95):
            self.assertIn(f"Lokasi{n:03d}", teks)
        pengesahan = [p.extract_text() for p in reader.pages if "Menyetujui," in p.extract_text()]
        self.assertEqual(len(pengesahan), 1)
        for unsur in ("Tim Sintetis", "Kepala Sintetis", "Ketua Tim", "Kepala"):
            self.assertIn(unsur, pengesahan[0])

    def test_katalog_berubah_dan_hanya_get(self):
        k = self.alur_dari_halaman_buat_draft("KLINIK")
        self.isi(k)
        self.assertEqual(self.client.post(reverse("pratama:pdf", args=[k.pk])).status_code, 405)
        FormulirPratama.objects.filter(kredensial=k).update(versi_katalog="lain")
        self.assertEqual(self.client.get(reverse("pratama:pdf", args=[k.pk])).status_code, 404)

    def test_generate_pdf_resmi_hanya_pada_isian_lengkap(self):
        # Hasil Pratama memakai Dokumen Akhir / Arsip seperti RS (export berversi), bukan tautan PDF langsung.
        k = self.alur_dari_halaman_buat_draft("KLINIK")
        generate = reverse("export_pdf:generate", args=[k.pk])
        r = self.client.get(reverse("pratama:hasil", args=[k.pk]))
        self.assertNotContains(r, generate)
        self.assertContains(r, "data-generate-nonaktif")
        self.assertNotContains(r, reverse("pratama:pdf", args=[k.pk]))
        self.isi(k)
        r = self.client.get(reverse("pratama:hasil", args=[k.pk]))
        self.assertContains(r, f'action="{generate}"')
        self.assertNotContains(r, reverse("pratama:pdf", args=[k.pk]))

    @override_settings(AUTH_WAJIB=True, GOOGLE_OAUTH_CLIENT_ID="id", GOOGLE_OAUTH_CLIENT_SECRET="rahasia")
    def test_pdf_mengikuti_kebijakan_login_aplikasi(self):
        r = self.client.get(reverse("pratama:pdf", args=[1]))
        self.assertEqual(r.status_code, 302)
        self.assertIn("/akun/", r["Location"])


class PaketDeploymentTests(TestCase):
    def test_pdf_hanya_bergantung_pada_paket_python_dan_katalog_runtime(self):
        """Vercel: tanpa data/raw, openpyxl, atau berkas Excel; font ikut paket reportlab."""
        from pathlib import Path
        from apps.pratama import pdf
        sumber = Path(pdf.__file__).read_text(encoding="utf-8")
        for terlarang in ("data/raw", "openpyxl", ".xlsx", "storage/", "MEDIA_ROOT"):
            self.assertNotIn(terlarang, sumber)
        from apps.export_pdf import form_layout
        import reportlab
        for berkas in ("Vera.ttf", "VeraBd.ttf"):
            self.assertTrue((Path(reportlab.__file__).parent / "fonts" / berkas).is_file(), berkas)
        self.assertNotIn("data/raw", Path(form_layout.__file__).read_text(encoding="utf-8"))
        self.assertTrue((Path(katalog.__file__).with_name("workbook.json")).is_file())
