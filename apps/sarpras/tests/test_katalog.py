"""Katalog Sarpras = isi formulir resmi (urutan, redaksi, pilihan, nilai, maksimum b)."""

import re
from pathlib import Path
from unittest import skipUnless

from django.conf import settings
from django.test import SimpleTestCase
from pypdf import PdfReader

from apps.sarpras import katalog

from .base import ISI_PDF


def _katalog_sebagai_isi_pdf():
    return [
        (k.label, [(b.nomor, b.label_pdf, [(p.label, p.nilai) for p in b.pilihan]) for b in k.butir])
        for k in katalog.KELOMPOK
    ]


def baca_bagian_sarpras_pdf(teks):
    """Parse teks bagian C dari PDF resmi -> struktur seperti ISI_PDF.

    Baris PDF (pypdf): judul kelompok; "N Label : Pilihan Nilai"; ": Pilihan Nilai"; "N Label" lalu baris
    lanjutan label (sel dua baris); di batas halaman butir dapat tertulis ulang ("6 Koran ...").
    """
    awal = teks.index("C. ASPEK SARANA DAN PRASARANA")
    bagian = teks[awal : teks.index("Nilai Aspek (b)", awal)]
    # pypdf >= 6.20 menulis beberapa pilihan dalam satu baris ("Tidak 0: Ya 2"); pecah sebelum setiap ":" setelah angka.
    bagian = re.sub(r"(?<=\d):", "\n:", bagian)
    hasil = []
    butir = None
    for baris in bagian.splitlines()[2:]:  # lewati judul bagian dan header tabel
        baris = " ".join(baris.split())
        if not baris:
            continue
        m = re.fullmatch(r"(?:(\d+) (.+?) )?: (.+) (\d+)", baris)
        if m:
            nomor, label, pilihan, nilai = m.groups()
            if nomor and not (butir and butir[0] == int(nomor) and butir[1] == label):
                butir = (int(nomor), label, [])
                hasil[-1][1].append(butir)
            butir[2].append((pilihan, int(nilai)))
            continue
        m = re.fullmatch(r"(\d+) (.+)", baris)
        if m:
            butir = (int(m.group(1)), m.group(2), [])
            hasil[-1][1].append(butir)
        elif butir is not None and not butir[2]:  # lanjutan label dua baris
            lengkap = (butir[0], f"{butir[1]} {baris}", butir[2])
            hasil[-1][1][-1] = butir = lengkap
        else:
            hasil.append((baris, []))
            butir = None
    return hasil


class KatalogSarprasTests(SimpleTestCase):
    def test_katalog_sama_dengan_isi_formulir(self):
        self.assertEqual(_katalog_sebagai_isi_pdf(), ISI_PDF)

    def test_jumlah_kelompok_butir_dan_urutan(self):
        self.assertEqual(
            [k.label for k in katalog.KELOMPOK],
            ["Bangunan", "Ruangan", "Prasarana di ruang tunggu", "Prasarana lainnya", "Layanan tambahan lainnya"],
        )
        self.assertEqual([len(k.butir) for k in katalog.KELOMPOK], [8, 19, 9, 3, 3])
        self.assertEqual(len(katalog.ITEM), 42)
        self.assertEqual(len(set(katalog.ITEM)), 42)
        for k in katalog.KELOMPOK:
            self.assertEqual([b.nomor for b in k.butir], list(range(1, len(k.butir) + 1)))

    def test_maksimum_subtotal_b_dari_formulir(self):
        self.assertEqual([k.nilai_maks for k in katalog.KELOMPOK], [10, 27, 10, 6, 4])
        self.assertEqual(katalog.NILAI_MAKS, 57)
        self.assertEqual(katalog.NILAI_MIN, 0)
        # Cek silang dengan pembagi 319 pada formulir: a maks 33 (Tahap 4), b maks 57, c maks 4 x 2 = 8
        # (bagian D formulir), bobot 4/3/2 -> 132 + 171 + 16 = 319.
        self.assertEqual(33 * 4 + katalog.NILAI_MAKS * 3 + 8 * 2, 319)

    def test_setiap_pilihan_unik_dan_bernilai(self):
        for b in katalog.SEMUA_BUTIR:
            with self.subTest(butir=b.kode):
                self.assertEqual(len(set(b.kode_pilihan)), len(b.pilihan))
                self.assertNotIn(katalog.BELUM_DIJAWAB, b.kode_pilihan)
                self.assertTrue(all(isinstance(p.nilai, int) for p in b.pilihan))  # tidak ada PERLU KONFIRMASI
                self.assertEqual(katalog.nilai_sah(b.kode), [katalog.BELUM_DIJAWAB, *b.kode_pilihan])

    def test_tempat_parkir_satu_pilihan_dari_empat(self):
        parkir = katalog.BUTIR["tempat_parkir"]
        self.assertEqual(
            [(p.kode, p.nilai) for p in parkir.pilihan],
            [("TIDAK_ADA", 0), ("RODA_DUA", 1), ("RODA_EMPAT", 1), ("RODA_DUA_DAN_EMPAT", 2)],
        )
        self.assertEqual(parkir.nilai_maks, 2)  # bukan 1 + 1 + 2

    def test_salah_ketik_formulir_dibetulkan_hanya_di_label_ui(self):
        berbeda = {b.kode: (b.label_pdf, b.label) for b in katalog.SEMUA_BUTIR if b.label != b.label_pdf}
        self.assertEqual(
            berbeda,
            {
                "dilewati_kendaraan_umum": ("Dilewati kendaran umum", "Dilewati kendaraan umum"),
                "ruang_administrasi_manajemen": ("Ruang adminitrasi dan manajemen", "Ruang administrasi dan manajemen"),
                "sistem_kepuasan_pelayanan": ("Sistem kepuasaan pelayanan", "Sistem kepuasan pelayanan"),
            },
        )


@skipUnless(Path(settings.OFFICIAL_PDF_TEMPLATE_PATH).is_file(), "template PDF resmi belum tersedia")
class KatalogTerhadapPdfResmiTests(SimpleTestCase):
    """Membaca PDF resmi (hanya baca) dan membandingkan bagian C dengan katalog."""

    def test_bagian_sarpras_pdf_sama_dengan_katalog(self):
        reader = PdfReader(settings.OFFICIAL_PDF_TEMPLATE_PATH, strict=True)
        teks = "\n".join(halaman.extract_text() for halaman in reader.pages)
        dari_pdf = baca_bagian_sarpras_pdf(teks)
        self.assertEqual(dari_pdf, ISI_PDF)
        self.assertEqual(dari_pdf, _katalog_sebagai_isi_pdf())
