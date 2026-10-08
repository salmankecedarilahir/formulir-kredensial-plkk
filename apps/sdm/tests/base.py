"""Fixture SINTETIS untuk test Aspek SDM.

Semua nama dokter FIKTIF (mis. "dr. Andi Fiktif"). Dokumen daftar dokter dibuat di memori
saat test berjalan, storage memakai folder temporary, dan ekstraksi memakai ekstraktor palsu
(tidak bergantung pada Tesseract). Tidak ada file yang di-commit.
"""

from django.test import TestCase

from apps.documents.tests.fixtures import DokumenTestMixin, _escape_pdf, gambar, unggah
from apps.sdm import katalog, services
from apps.sdm.models import JawabanSDM, KandidatDokter, StatusKandidat

UMUM = katalog.DOKTER_UMUM
SPESIALIS = katalog.DOKTER_SPESIALIS
LAINNYA = katalog.DOKTER_LAINNYA
BELUM = katalog.BELUM_TERKLASIFIKASI


def pdf_halaman(*halaman):
    """PDF digital (text layer Helvetica) dengan satu halaman per item `halaman` (list baris)."""
    objek = [b"<< /Type /Catalog /Pages 2 0 R >>", None, b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"]
    kids = []
    for baris in halaman:
        perintah = ["BT", "/F1 11 Tf", "14 TL", "50 800 Td", *(f"({_escape_pdf(b)}) Tj T*" for b in baris), "ET"]
        stream = "\n".join(perintah).encode("latin-1")
        objek.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
        nomor_isi = len(objek)
        objek.append(
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R >> >> "
            b"/Contents %d 0 R >>" % nomor_isi
        )
        kids.append(len(objek))
    objek[1] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (b" ".join(b"%d 0 R" % k for k in kids), len(kids))
    keluaran = bytearray(b"%PDF-1.4\n")
    posisi = []
    for nomor, isi in enumerate(objek, start=1):
        posisi.append(len(keluaran))
        keluaran += b"%d 0 obj\n" % nomor + isi + b"\nendobj\n"
    awal_xref = len(keluaran)
    keluaran += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objek) + 1)
    keluaran += b"".join(b"%010d 00000 n \n" % p for p in posisi)
    keluaran += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objek) + 1, awal_xref)
    return bytes(keluaran)


def unggah_pdf_daftar(nama="daftar-dokter.pdf", *halaman):
    return unggah(nama, pdf_halaman(*(halaman or (["DAFTAR DOKTER AKTIF (FIKTIF)", "1 dr. Andi Fiktif"],))), "application/pdf")


def unggah_png(nama="daftar-dokter.png"):
    return unggah(nama, gambar("PNG"), "image/png")


def teks_daftar(*baris, judul="DAFTAR DOKTER AKTIF RS ALFA (FIKTIF)"):
    return "\n".join([judul, "No  Nama Dokter  Keterangan", *(f"{i} {b}" for i, b in enumerate(baris, start=1))])


# Daftar fiktif standar: 3 dokter umum, 3 spesialis resmi (PD x2, Mata), 1 spesialis lain (Anak), 1 drg.
TEKS_DAFTAR_STANDAR = teks_daftar(
    "dr. Andi Fiktif",
    "dr. Budi Contoh",
    "dr. Citra Sintetis",
    "dr. Dedi Uji, Sp.PD",
    "dr. Eka Fiktif, Sp.PD-KGEH",
    "dr. Fajar Contoh, Sp.M",
    "dr. Gita Sintetis, Sp.A",
    "drg. Hana Uji",
)


def jawaban_manual(nilai=JawabanSDM.YA, **ubah):
    data = {nama: nilai for nama in katalog.ITEM_MANUAL}
    data.update(ubah)
    return data


class SDMTestMixin(DokumenTestMixin):
    """MEDIA_ROOT temporary + ekstraktor palsu (lihat DokumenTestMixin) + helper alur daftar dokter."""

    def setUp(self):
        super().setUp()
        self.kredensial = self.buat_kredensial()
        self.ekstraktor.teks = TEKS_DAFTAR_STANDAR

    # --- alur -------------------------------------------------------------
    def upload_daftar(self, teks=None, berkas=None, kredensial=None):
        if teks is not None:
            self.ekstraktor.teks = teks
        dokumen = services.upload_daftar_dokter(
            kredensial=kredensial or self.kredensial, berkas=berkas or unggah_pdf_daftar(), oleh=self.admin
        )
        hasil, kandidat = services.proses_daftar_dokter(dokumen, oleh=self.admin)
        return dokumen, hasil, kandidat

    def kandidat(self, kredensial=None, **filter_):
        return list(KandidatDokter.objects.filter(kredensial=kredensial or self.kredensial, **filter_).order_by("pk"))

    def kandidat_nama(self, nama):
        return KandidatDokter.objects.get(kredensial=self.kredensial, nama=nama)

    def dipakai(self):
        return self.kandidat(status=StatusKandidat.DIPAKAI)

    def ubah(self, kandidat, **data):
        nilai = {
            "nama": kandidat.nama,
            "kategori": kandidat.kategori,
            "spesialisasi": kandidat.spesialisasi,
            "spesialisasi_lainnya": kandidat.spesialisasi_lainnya,
            "status_aktif": kandidat.status_aktif,
        }
        nilai.update(data)
        return services.simpan_perubahan_kandidat(self.kredensial, [(kandidat, nilai)], oleh=self.admin)

    def finalkan(self, teks=None, kredensial=None):
        """Upload + OCR palsu + Tahap 1 + Tahap 2. Mengembalikan snapshot FINAL."""
        kredensial = kredensial or self.kredensial
        if teks is not None or not KandidatDokter.objects.filter(kredensial=kredensial).exists():
            self.upload_daftar(teks, kredensial=kredensial)
        tahap_1 = services.konfirmasi_tahap_1(kredensial, oleh=self.admin)
        return services.konfirmasi_final(kredensial, tahap_1=tahap_1.pk, oleh=self.admin)

    def aspek(self, kredensial=None):
        return services.aspek_sdm(kredensial or self.kredensial)


class SDMTestCase(SDMTestMixin, TestCase):
    pass


def daftar_dokter_umum(jumlah, spesialis=("dr. Spesialis Fiktif, Sp.PD",)):
    """Teks daftar fiktif dengan tepat `jumlah` dokter umum (+ spesialis opsional)."""
    return teks_daftar(*(f"dr. Umum Fiktif {chr(65 + i)}{chr(65 + i)}" for i in range(jumlah)), *spesialis)
