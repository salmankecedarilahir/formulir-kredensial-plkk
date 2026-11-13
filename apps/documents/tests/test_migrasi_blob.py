"""Salin Blob -> filesystem untuk migrasi ke VPS (apps.documents.migrasi_blob + perintah salin_blob_ke_filesystem).

Seluruhnya memakai Blob PALSU di memori dan folder sementara: tidak ada token, jaringan, store, maupun database Production.
Yang dibuktikan: (1) Blob hanya dibaca, (2) tidak pernah menimpa/menghapus berkas tujuan, (3) SHA-256 dan ukuran dicocokkan
dengan database dan daftar Blob, (4) nama berkas berbahaya ditolak, (5) hasil dapat diverifikasi ulang tanpa Blob.
"""

import hashlib
import json
import os
import re
import tempfile
from io import StringIO
from pathlib import Path
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase

from apps.documents import migrasi_blob as mb
from apps.documents.management.commands import salin_blob_ke_filesystem as perintah
from apps.documents.models import Dokumen

from .blob_palsu import BlobError, PenyimpananPalsu
from .fixtures import pdf_teks, teks_izin, unggah
from .test_workflow import WorkflowTestBase


def sha(data):
    return hashlib.sha256(data).hexdigest()


class FolderSementaraMixin:
    def folder(self):
        tmp = tempfile.TemporaryDirectory(prefix="plkk-uji-migrasi-")
        self.addCleanup(tmp.cleanup)
        return Path(tmp.name)


class SalinInti(FolderSementaraMixin, SimpleTestCase):
    def setUp(self):
        self.store = PenyimpananPalsu()
        self.a = b"%PDF-1.4 isi dokumen A"
        self.b = b"%PDF-1.4 isi dokumen B, lebih panjang sedikit"
        self.store.objek.update({"legalitas/aaa.pdf": self.a, "generated_pdf/bbb.pdf": self.b})
        self.tujuan = self.folder() / "storage"
        self.rujukan = {
            "legalitas/aaa.pdf": [mb.Rujukan("documents.Dokumen", 1, len(self.a), sha(self.a))],
            "generated_pdf/bbb.pdf": [mb.Rujukan("export_pdf.ExportPDF", 2, len(self.b), sha(self.b))],
        }

    def jalankan(self, **kw):
        with self.store.klien() as klien:
            return mb.salin_semua(klien, self.tujuan, kw.pop("rujukan", self.rujukan), **kw)

    def operasi(self):
        return {op for op, _ in self.store.panggilan}

    # --- salin dan verifikasi -------------------------------------------------

    def test_salin_dan_hash_cocok(self):
        r = self.jalankan()
        self.assertEqual({h.status for h in r.hasil}, {mb.DISALIN})
        self.assertEqual((self.tujuan / "legalitas/aaa.pdf").read_bytes(), self.a)
        self.assertEqual((self.tujuan / "generated_pdf/bbb.pdf").read_bytes(), self.b)
        self.assertEqual({h.pathname: h.sha256 for h in r.hasil}, {"legalitas/aaa.pdf": sha(self.a), "generated_pdf/bbb.pdf": sha(self.b)})
        self.assertEqual(r.masalah, [])
        self.assertEqual([p.name for p in self.tujuan.rglob(".tmp-*")], [])  # tidak ada sisa berkas sementara

    def test_izin_berkas_hanya_pemilik(self):
        if os.name == "nt":
            self.skipTest("izin POSIX tidak berlaku di Windows")
        self.jalankan()
        self.assertEqual((self.tujuan / "legalitas/aaa.pdf").stat().st_mode & 0o777, 0o600)

    def test_hanya_membaca_blob(self):
        self.jalankan()
        self.assertLessEqual(self.operasi(), {"list", "get", "head"})
        self.assertEqual(set(self.store.objek), {"legalitas/aaa.pdf", "generated_pdf/bbb.pdf"})  # isi Blob tidak berubah
        self.assertEqual(self.store.objek["legalitas/aaa.pdf"], self.a)
        for op, kw in self.store.panggilan:
            if op == "get":
                self.assertEqual((kw["access"], kw["use_cache"]), ("private", False))

    def test_kode_tidak_memuat_operasi_tulis_blob(self):
        sumber = (Path(mb.__file__).read_text(encoding="utf-8") + Path(perintah.__file__).read_text(encoding="utf-8"))
        kode = re.sub(r'""".*?"""', "", sumber, flags=re.S)  # abaikan docstring
        for terlarang in (".put(", "klien.delete", ".copy(", "upload_file", "create_folder", "create_multipart", "BlobClient().delete"):
            self.assertNotIn(terlarang, kode, terlarang)

    def test_dapat_diulang_tanpa_menimpa(self):
        self.jalankan()
        waktu = (self.tujuan / "legalitas/aaa.pdf").stat().st_mtime_ns
        r2 = self.jalankan()
        self.assertEqual({h.status for h in r2.hasil}, {mb.SUDAH_ADA_SAMA})
        self.assertEqual((self.tujuan / "legalitas/aaa.pdf").stat().st_mtime_ns, waktu)  # tidak ditulis ulang

    def test_berkas_tujuan_berbeda_tidak_pernah_ditimpa(self):
        ada = self.tujuan / "legalitas/aaa.pdf"
        ada.parent.mkdir(parents=True)
        ada.write_bytes(b"isi lain milik tujuan")
        r = self.jalankan()
        status = {h.pathname: h.status for h in r.hasil}
        self.assertEqual(status["legalitas/aaa.pdf"], mb.KONFLIK)
        self.assertEqual(ada.read_bytes(), b"isi lain milik tujuan")  # tidak berubah
        self.assertEqual(len(r.masalah), 1)

    # --- tanpa menimpa saat balapan (race) ---------------------------------------

    def _muncul_lalu(self, galat):
        """os.link palsu: proses lain menulis tujuan TEPAT sebelum link (setelah cek awal 'belum ada')."""

        def link(src, dst):
            Path(dst).write_bytes(b"ditulis proses lain")
            raise galat

        return link

    def test_race_saat_link_tidak_menimpa(self):
        with mock.patch.object(mb.os, "link", side_effect=self._muncul_lalu(FileExistsError())):
            r = self.jalankan(rujukan={k: v for k, v in self.rujukan.items() if k == "legalitas/aaa.pdf"}, prefiks=["legalitas/"])
        self.assertEqual([h.status for h in r.hasil], [mb.KONFLIK])
        self.assertEqual((self.tujuan / "legalitas/aaa.pdf").read_bytes(), b"ditulis proses lain")

    def test_tanpa_hard_link_memakai_tulis_eksklusif(self):
        with mock.patch.object(mb.os, "link", side_effect=PermissionError("hard link tidak didukung")):
            r = self.jalankan()
        self.assertEqual({h.status for h in r.hasil}, {mb.DISALIN})
        self.assertEqual((self.tujuan / "legalitas/aaa.pdf").read_bytes(), self.a)
        self.assertEqual([p.name for p in self.tujuan.rglob(".tmp-*")], [])

    def test_tanpa_hard_link_dan_race_tetap_tidak_menimpa(self):
        """Regresi: fallback lama (cek exists lalu os.replace) menimpa berkas yang muncul di antara keduanya."""
        with mock.patch.object(mb.os, "link", side_effect=self._muncul_lalu(PermissionError("hard link tidak didukung"))):
            r = self.jalankan(rujukan={k: v for k, v in self.rujukan.items() if k == "legalitas/aaa.pdf"}, prefiks=["legalitas/"])
        self.assertEqual([h.status for h in r.hasil], [mb.KONFLIK])
        self.assertEqual((self.tujuan / "legalitas/aaa.pdf").read_bytes(), b"ditulis proses lain")

    def test_modul_tidak_memakai_rename_yang_menimpa(self):
        kode = re.sub(r'""".*?"""', "", Path(mb.__file__).read_text(encoding="utf-8"), flags=re.S)
        self.assertNotIn("os.replace", kode)
        self.assertNotIn("os.rename", kode)
        self.assertNotIn(".rename(", kode)

    def test_tulis_eksklusif_gagal_verifikasi_membersihkan_berkasnya_sendiri(self):
        with mock.patch.object(mb.os, "link", side_effect=PermissionError("x")), \
                mock.patch.object(mb, "sha256_berkas", side_effect=[(sha(self.a), len(self.a)), ("0" * 64, len(self.a))]):
            r = self.jalankan(rujukan={k: v for k, v in self.rujukan.items() if k == "legalitas/aaa.pdf"}, prefiks=["legalitas/"])
        self.assertEqual([h.status for h in r.hasil], [mb.GAGAL_TULIS])
        self.assertEqual([p for p in self.tujuan.rglob("*") if p.is_file()], [])

    # --- ketidakcocokan --------------------------------------------------------

    def test_hash_database_tidak_cocok_tidak_disalin(self):
        self.rujukan["legalitas/aaa.pdf"] = [mb.Rujukan("documents.Dokumen", 1, len(self.a), sha(b"lain"))]
        r = self.jalankan()
        hasil = {h.pathname: h for h in r.hasil}
        self.assertEqual(hasil["legalitas/aaa.pdf"].status, mb.TIDAK_COCOK_DB)
        self.assertIn("sha256 berbeda", hasil["legalitas/aaa.pdf"].catatan)
        self.assertFalse((self.tujuan / "legalitas/aaa.pdf").exists())  # berkas yang diragukan tidak dipasang
        self.assertEqual(hasil["generated_pdf/bbb.pdf"].status, mb.DISALIN)  # yang lain tetap diproses

    def test_ukuran_database_tidak_cocok(self):
        self.rujukan["legalitas/aaa.pdf"] = [mb.Rujukan("documents.Dokumen", 1, len(self.a) + 5, sha(self.a))]
        self.assertEqual({h.pathname: h.status for h in self.jalankan().hasil}["legalitas/aaa.pdf"], mb.TIDAK_COCOK_DB)

    def test_ukuran_daftar_blob_berbeda_dari_unduhan(self):
        salah = {"legalitas/aaa.pdf": len(self.a) + 1, "generated_pdf/bbb.pdf": len(self.b) + 1}
        with mock.patch.object(mb, "daftar_blob", return_value=salah):
            r = self.jalankan()
        self.assertEqual({h.status for h in r.hasil}, {mb.UKURAN_BLOB_BEDA})
        self.assertFalse(self.tujuan.exists())  # tidak ada yang dipasang

    def test_rujukan_database_tanpa_blob_dilaporkan(self):
        self.rujukan["legalitas/hilang.pdf"] = [mb.Rujukan("documents.Dokumen", 9, 3, sha(b"xyz"))]
        r = self.jalankan()
        status = {h.pathname: h.status for h in r.hasil}
        self.assertEqual(status["legalitas/hilang.pdf"], mb.TIDAK_ADA_DI_BLOB)
        self.assertEqual([h.pathname for h in r.masalah], ["legalitas/hilang.pdf"])

    def test_blob_tanpa_rujukan_database_disalin_dan_ditandai_yatim(self):
        self.store.objek["legalitas/yatim.pdf"] = b"tanpa baris database"
        r = self.jalankan()
        yatim = [h for h in r.hasil if h.yatim_blob]
        self.assertEqual([h.pathname for h in yatim], ["legalitas/yatim.pdf"])
        self.assertEqual(yatim[0].status, mb.DISALIN)
        self.assertEqual(r.masalah, [])  # yatim hanya catatan, bukan kegagalan

    def test_galat_baca_blob_hanya_menyebut_nama_kelas(self):
        self.store.gagal["get"] = BlobError("token=RAHASIA-123 url-berotorisasi")
        r = self.jalankan()
        self.assertEqual({h.status for h in r.hasil}, {mb.GAGAL_BACA})
        self.assertNotIn("RAHASIA-123", json.dumps([h.sebagai_dict() for h in r.hasil]))
        self.assertEqual({h.catatan for h in r.hasil}, {"BlobError"})

    # --- nama berbahaya -------------------------------------------------------

    NAMA_BERBAHAYA = ("../luar.txt", "legalitas/../../luar.txt", "/etc/passwd", "a//b.pdf", "a/./b.pdf", "legalitas/\x00x.pdf", "nama dengan spasi.pdf", "C:/x.pdf")

    def test_nama_berbahaya_ditolak_dan_tidak_menulis_di_luar_folder(self):
        luar = self.tujuan.parent / "luar.txt"
        for nama in self.NAMA_BERBAHAYA:
            self.store.objek[nama] = b"jahat"
        r = self.jalankan(rujukan={})
        status = {h.pathname: h.status for h in r.hasil}
        for nama in self.NAMA_BERBAHAYA:
            self.assertEqual(status[nama], mb.NAMA_TIDAK_AMAN, nama)
        self.assertFalse(luar.exists())
        self.assertFalse([p for p in self.tujuan.rglob("*") if p.is_file() and p.name == "luar.txt"])
        diunduh = {kw["path"] for op, kw in self.store.panggilan if op == "get"}
        self.assertFalse(diunduh & set(self.NAMA_BERBAHAYA))  # nama berbahaya bahkan tidak pernah diunduh

    def test_backslash_dinormalisasi_seperti_storage_aplikasi(self):
        self.assertEqual(mb.normalisasi("legalitas\\aaa.pdf"), "legalitas/aaa.pdf")

    # --- gagal tulis -----------------------------------------------------------

    def test_gagal_tulis_tidak_meninggalkan_berkas_setengah_jadi(self):
        with mock.patch.object(mb.os, "fsync", side_effect=OSError("disk penuh")):
            r = self.jalankan()
        self.assertEqual({h.status for h in r.hasil}, {mb.GAGAL_TULIS})
        self.assertEqual([p for p in self.tujuan.rglob("*") if p.is_file()], [])  # tidak ada sisa, tidak ada berkas final

    # --- dry-run -------------------------------------------------------------

    def test_dry_run_tidak_mengunduh_dan_tidak_menulis(self):
        r = self.jalankan(dry_run=True)
        self.assertEqual({h.status for h in r.hasil}, {mb.DIPERIKSA})
        self.assertNotIn("get", self.operasi())
        self.assertFalse(self.tujuan.exists())
        self.assertEqual(sum(h.ukuran for h in r.hasil), len(self.a) + len(self.b))

    def test_dry_run_melaporkan_rujukan_yang_hilang(self):
        self.rujukan["legalitas/hilang.pdf"] = [mb.Rujukan("documents.Dokumen", 9)]
        r = self.jalankan(dry_run=True)
        self.assertEqual({h.pathname: h.status for h in r.hasil}["legalitas/hilang.pdf"], mb.TIDAK_ADA_DI_BLOB)

    def test_batas_dan_prefiks(self):
        r = self.jalankan(batas=1)
        self.assertEqual(len(r.hasil), 1)
        r2 = self.jalankan(prefiks=["generated_pdf/"], rujukan={})
        self.assertEqual([h.pathname for h in r2.hasil], ["generated_pdf/bbb.pdf"])

    # --- verifikasi ulang tanpa Blob -------------------------------------------

    def test_verifikasi_tujuan_utuh_lalu_terdeteksi_kerusakan(self):
        self.jalankan()
        manifest = [h.sebagai_dict() for h in self.jalankan().hasil]
        ok = mb.verifikasi_tujuan(self.tujuan, self.rujukan, manifest)
        self.assertEqual(ok.masalah, [])

        (self.tujuan / "legalitas/aaa.pdf").write_bytes(b"dirusak")
        (self.tujuan / "generated_pdf/bbb.pdf").unlink()
        (self.tujuan / "legalitas/asing.pdf").write_bytes(b"tidak dikenal")
        r = mb.verifikasi_tujuan(self.tujuan, self.rujukan, manifest)
        status = {h.pathname: h.status for h in r.hasil}
        self.assertEqual(status["legalitas/aaa.pdf"], mb.BERBEDA_DI_TUJUAN)
        self.assertEqual(status["generated_pdf/bbb.pdf"], mb.HILANG)
        self.assertEqual(status["legalitas/asing.pdf"], mb.TIDAK_DIKENAL)
        self.assertEqual({h.pathname for h in r.masalah}, {"legalitas/aaa.pdf", "generated_pdf/bbb.pdf"})  # yang asing hanya peringatan

    def test_manifest_ditulis_baru_dan_tidak_menimpa(self):
        manifest = self.folder() / "m.jsonl"
        mb.tulis_manifest(manifest, self.jalankan())
        baris = mb.baca_manifest(manifest)
        self.assertEqual({b["pathname"] for b in baris}, set(self.rujukan))
        self.assertTrue(all(len(b["sha256"]) == 64 for b in baris))
        with self.assertRaises(FileExistsError):
            mb.tulis_manifest(manifest, self.jalankan())  # O_EXCL: tidak menimpa


class PerintahDenganDatabaseTests(FolderSementaraMixin, WorkflowTestBase):
    """Dokumen sungguhan (baris database + berkas) di Blob palsu -> salin -> cocok dengan sha256/ukuran di database."""

    def setUp(self):
        super().setUp()
        from .blob_palsu import pasang_blob_palsu

        self.store, _ = pasang_blob_palsu(self)
        self.isi = pdf_teks(*teks_izin().splitlines())
        self.dokumen = self.upload(berkas=unggah("izin.pdf", self.isi, "application/pdf"))
        self.tujuan = self.folder() / "storage"
        self.manifest = self.folder() / "manifest.jsonl"
        patch = mock.patch.object(perintah, "buat_klien_blob", side_effect=lambda: self.store.klien())
        patch.start()
        self.addCleanup(patch.stop)

    def panggil(self, *argumen, **kw):
        keluar, galat = StringIO(), StringIO()
        try:
            call_command("salin_blob_ke_filesystem", *argumen, stdout=keluar, stderr=galat, **kw)
        except CommandError as exc:
            return keluar.getvalue(), galat.getvalue(), exc
        return keluar.getvalue(), galat.getvalue(), None

    def test_rujukan_db_membaca_hash_dan_ukuran_dari_database(self):
        rujukan = mb.rujukan_db()
        daftar = rujukan[self.dokumen.file.name]
        self.assertEqual(len(daftar), 1)
        self.assertEqual((daftar[0].model, daftar[0].sha256, daftar[0].ukuran), ("documents.Dokumen", self.dokumen.sha256, self.dokumen.ukuran_byte))

    def test_salin_menghasilkan_berkas_yang_cocok_dengan_database(self):
        keluar, galat, err = self.panggil("--tujuan", str(self.tujuan), "--manifest", str(self.manifest), "--izinkan-baca-blob")
        self.assertIsNone(err, galat)
        salinan = (self.tujuan / self.dokumen.file.name).read_bytes()
        self.assertEqual(salinan, self.isi)
        self.assertEqual(sha(salinan), self.dokumen.sha256)
        self.assertEqual(len(salinan), self.dokumen.ukuran_byte)
        self.assertIn("Selesai tanpa masalah", keluar)
        self.assertNotIn("izin.pdf", keluar + galat)  # nama file asli pengguna tidak dicetak
        baris = mb.baca_manifest(self.manifest)
        self.assertEqual([b["status"] for b in baris], [mb.DISALIN])
        self.assertLessEqual({op for op, _ in self.store.panggilan if op != "put"}, {"list", "get", "head"})  # put hanya dari upload awal

    def test_verifikasi_setelah_salin_lalu_rusak_gagal(self):
        self.panggil("--tujuan", str(self.tujuan), "--manifest", str(self.manifest), "--izinkan-baca-blob")
        keluar, galat, err = self.panggil("--mode", "verifikasi", "--tujuan", str(self.tujuan), "--manifest", str(self.manifest))
        self.assertIsNone(err, galat)
        (self.tujuan / self.dokumen.file.name).write_bytes(b"rusak")
        _, galat, err = self.panggil("--mode", "verifikasi", "--tujuan", str(self.tujuan), "--manifest", str(self.manifest))
        self.assertIsNotNone(err)
        self.assertIn(mb.BERBEDA_DI_TUJUAN, galat)

    def test_blob_dirusak_terdeteksi_lewat_hash_database(self):
        self.store.objek[self.dokumen.file.name] = self.isi + b"x"  # Blob berbeda dari yang dicatat database
        _, galat, err = self.panggil("--tujuan", str(self.tujuan), "--manifest", str(self.manifest), "--izinkan-baca-blob")
        self.assertIsNotNone(err)
        self.assertIn(mb.TIDAK_COCOK_DB, galat)
        self.assertFalse((self.tujuan / self.dokumen.file.name).exists())

    def test_dry_run_tidak_menulis_apa_pun(self):
        keluar, _, err = self.panggil("--tujuan", str(self.tujuan), "--dry-run", "--izinkan-baca-blob")
        self.assertIsNone(err)
        self.assertIn("DRY-RUN", keluar)
        self.assertFalse(self.tujuan.exists())
        self.assertFalse(self.manifest.exists())

    def test_pengaman_argumen(self):
        _, _, err = self.panggil("--tujuan", str(self.tujuan), "--manifest", str(self.manifest))
        self.assertIn("--izinkan-baca-blob", str(err))
        _, _, err = self.panggil("--tujuan", "relatif/storage", "--manifest", str(self.manifest), "--izinkan-baca-blob")
        self.assertIn("absolut", str(err))
        _, _, err = self.panggil("--tujuan", str(self.tujuan), "--izinkan-baca-blob")
        self.assertIn("--manifest wajib", str(err))
        self.manifest.write_text("sudah ada")
        _, _, err = self.panggil("--tujuan", str(self.tujuan), "--manifest", str(self.manifest), "--izinkan-baca-blob")
        self.assertIn("tidak akan ditimpa", str(err))
        self.assertEqual(self.manifest.read_text(), "sudah ada")
        _, _, err = self.panggil("--tujuan", str(self.tujuan), "--manifest", str(self.tujuan / "m.jsonl"), "--izinkan-baca-blob")
        self.assertIsNotNone(err)



class TokenTests(SimpleTestCase):
    def test_tanpa_token_gagal_dengan_pesan_jelas(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("BLOB_READ_WRITE_TOKEN", None)
            with self.assertRaises(CommandError) as ctx:
                perintah.buat_klien_blob()
        self.assertIn("BLOB_READ_WRITE_TOKEN", str(ctx.exception))
