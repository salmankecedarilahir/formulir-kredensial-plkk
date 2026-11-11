"""Katalog Aspek Lainnya = isi formulir resmi (urutan, redaksi, pilihan, nilai, maksimum c)."""

import re
from pathlib import Path
from unittest import skipUnless

from django.conf import settings
from django.test import SimpleTestCase
from pypdf import PdfReader

from apps.aspek_lainnya import katalog
from apps.sarpras import katalog as katalog_sarpras

from .base import ISI_PDF


def _katalog_sebagai_isi_pdf():
    return [(b.nomor, b.label_pdf, [(p.label, p.nilai) for p in b.pilihan]) for b in katalog.SEMUA_BUTIR]


def baca_bagian_aspek_lainnya_pdf(teks):
    """Parse teks bagian D dari PDF resmi -> struktur seperti ISI_PDF.

    Baris PDF (pypdf): "N Label : Pilihan Nilai"; ": Pilihan Nilai"; atau "N Label" lalu baris lanjutan label
    (sel dua baris) sebelum pilihan pertama. Bagian D tidak memiliki baris judul tabel maupun kelompok.
    """
    awal = teks.index("D. ASPEK LAINNYA")
    bagian = teks[awal : teks.index("Nilai Aspek (c)", awal)]
    # pypdf >= 6.20 menulis beberapa pilihan dalam satu baris ("Tidak 0: Ya 2"); pecah sebelum setiap ":" setelah angka.
    bagian = re.sub(r"(?<=\d):", "\n:", bagian)
    hasil = []
    for baris in bagian.splitlines()[1:]:  # lewati judul bagian
        baris = " ".join(baris.split())
        if not baris:
            continue
        m = re.fullmatch(r"(?:(\d+) (.+?) )?: (.+) (\d+)", baris)
        if m:
            nomor, label, pilihan, nilai = m.groups()
            if nomor:
                hasil.append((int(nomor), label, []))
            hasil[-1][2].append((pilihan, int(nilai)))
            continue
        m = re.fullmatch(r"(\d+) (.+)", baris)
        if m:
            hasil.append((int(m.group(1)), m.group(2), []))
        elif hasil and not hasil[-1][2]:  # lanjutan label dua baris
            nomor, label, pilihan = hasil[-1]
            hasil[-1] = (nomor, f"{label} {baris}", pilihan)
        else:
            raise AssertionError(f"Baris bagian D tidak dikenali: {baris!r}")
    return hasil


class KatalogAspekLainnyaTests(SimpleTestCase):
    def test_katalog_sama_dengan_isi_formulir(self):
        self.assertEqual(_katalog_sebagai_isi_pdf(), ISI_PDF)

    def test_jumlah_dan_urutan_butir(self):
        self.assertEqual(len(katalog.ITEM), 4)
        self.assertEqual(len(set(katalog.ITEM)), 4)
        self.assertEqual([b.nomor for b in katalog.SEMUA_BUTIR], [1, 2, 3, 4])
        self.assertEqual(
            [b.label for b in katalog.SEMUA_BUTIR],
            [
                "Standar pelayanan",
                "Prosedur administrasi dan pelaporan",
                "Kesediaan menggunakan aplikasi PLKK",
                "Kesediaan memasang logo PLKK dan media informasi",
            ],
        )

    def test_pilihan_tidak_0_ya_2_dan_unik(self):
        for b in katalog.SEMUA_BUTIR:
            with self.subTest(butir=b.kode):
                self.assertEqual([(p.kode, p.label, p.nilai) for p in b.pilihan], [("TIDAK", "Tidak", 0), ("YA", "Ya", 2)])
                self.assertNotIn(katalog.BELUM_DIJAWAB, b.kode_pilihan)
                self.assertEqual(katalog.nilai_sah(b.kode), [katalog.BELUM_DIJAWAB, "TIDAK", "YA"])
                self.assertEqual(b.label, b.label_pdf)  # tidak ada salah ketik pada bagian D

    def test_maksimum_dan_minimum_c_dari_formulir(self):
        self.assertEqual(katalog.NILAI_MAKS, 8)
        self.assertEqual(katalog.NILAI_MIN, 0)

    def test_cek_silang_pembagi_319(self):
        # HANYA cek konsistensi dengan pembagi formulir; pembobotan tidak diimplementasikan di Tahap 6.
        # a maks 33 (Tahap 4, diuji di apps/sdm), b maks 57 (katalog Sarpras), c maks 8 (katalog ini).
        self.assertEqual(33 * 4 + katalog_sarpras.NILAI_MAKS * 3 + katalog.NILAI_MAKS * 2, 319)

    def test_belum_dijawab_sama_dengan_sarpras(self):
        # Kode bersama dipakai `nilai_butir` (apps.scoring.sarpras) untuk membedakan belum dijawab dari Tidak.
        self.assertEqual(katalog.BELUM_DIJAWAB, katalog_sarpras.BELUM_DIJAWAB)


@skipUnless(Path(settings.OFFICIAL_PDF_TEMPLATE_PATH).is_file(), "template PDF resmi belum tersedia")
class KatalogTerhadapPdfResmiTests(SimpleTestCase):
    """Membaca PDF resmi (hanya baca) dan membandingkan bagian D dengan katalog."""

    def test_bagian_aspek_lainnya_pdf_sama_dengan_katalog(self):
        reader = PdfReader(settings.OFFICIAL_PDF_TEMPLATE_PATH, strict=True)
        teks = "\n".join(halaman.extract_text() for halaman in reader.pages)
        dari_pdf = baca_bagian_aspek_lainnya_pdf(teks)
        self.assertEqual(dari_pdf, ISI_PDF)
        self.assertEqual(dari_pdf, _katalog_sebagai_isi_pdf())
