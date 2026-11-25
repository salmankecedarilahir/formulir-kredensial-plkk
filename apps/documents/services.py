"""Workflow dokumen legalitas (dipisah dari view agar mudah diuji).

    upload_dokumen      validasi -> simpan file (nama UUID) -> baris Dokumen baru (UPLOADED);
                        upload ulang menandai dokumen lama tidak current, file lama TIDAK dihapus
    proses_ekstraksi    UPLOADED/FAILED -> PROCESSING -> EXTRACTED | FAILED; hasil mentah
                        disimpan sebagai HasilEkstraksi baru (tidak pernah menimpa yang lama)
    konfirmasi_dokumen  data koreksi admin -> VerifikasiDokumen baru; status VERIFIED

Ekstraksi memakai adapter `settings.OCR_EKSTRAKTOR` (default: engine lokal).
Teks dokumen tidak pernah ditulis ke log.
"""

import logging
import os
import tempfile
import time
from contextlib import contextmanager
from datetime import date, timedelta

from django.conf import settings
from django.core.exceptions import SuspiciousFileOperation
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.module_loading import import_string

from apps.kredensial import services as kredensial_services
from apps.ocr import parsers
from apps.ocr.engines import EkstraksiGagal, EngineTidakTersedia
from apps.ocr.pipeline import bersihkan_nul, teks_usable

from .models import (
    EKSTENSI_TIPE_FILE,
    FIELD_DATA,
    JENIS_BUKTI,
    JENIS_LEGALITAS,
    JENIS_SATU_CURRENT,
    SUBFOLDER_JENIS,
    Dokumen,
    HasilEkstraksi,
    JenisDokumen,
    MetodeEkstraksi,
    StatusEkstraksi,
    StatusProses,
    StatusVerifikasi,
    VerifikasiDokumen,
)
from .storage import nama_file_internal, penyimpanan_dokumen
from .validators import periksa_file_upload

logger = logging.getLogger(__name__)

PESAN_OCR_GAGAL = "OCR gagal. Silakan isi data dokumen secara manual."

# Awal pesan HasilEkstraksi GAGAL per penyebab (disimpan di `pesan`, tanpa isi dokumen). Pengguna harus dapat
# membedakan: OCR tidak tersedia di server, proses gagal secara teknis, file valid tetapi teksnya tidak terbaca, dan
# file tidak dapat diambil dari storage. Format file yang tidak didukung sudah ditolak saat upload (validators).
JUDUL_OCR_TIDAK_TERSEDIA = "OCR belum tersedia pada server."
JUDUL_EKSTRAKSI_GAGAL = "Proses baca teks/OCR gagal; silakan coba lagi."
PESAN_TEKS_TIDAK_TERBACA = (
    "File berhasil diunggah, tetapi teks tidak dapat dibaca (halaman kosong, terlalu buram/gelap, atau berisi "
    "gambar tanpa tulisan)."
)
PESAN_FILE_TIDAK_ADA = "File dokumen tidak ditemukan di storage."
# Dokumen yang tertahan PROCESSING lebih lama dari ini dianggap terputus (mis. fungsi server dihentikan paksa) dan
# boleh diproses ulang. Jauh di atas batas durasi fungsi Vercel (60 detik).
PROSES_TERPUTUS_SETELAH = timedelta(minutes=5)


PESAN_STORAGE_UPLOAD_GAGAL = (
    "File belum diupload karena penyimpanan dokumen sedang tidak dapat diakses. Silakan coba lagi beberapa saat lagi."
)


class DokumenError(Exception):
    """Aksi dokumen ditolak oleh aturan workflow (pesan untuk ditampilkan ke admin)."""


def buat_ekstraktor(jenis=None):
    """Adapter ekstraksi dari settings. Daftar dokter boleh lebih banyak halaman (multi-page)."""
    kelas = import_string(settings.OCR_EKSTRAKTOR)
    if jenis in (JenisDokumen.DAFTAR_DOKTER_AKTIF, JenisDokumen.REKAP_SIP_DOKTER):
        return kelas(maks_halaman=settings.OCR_MAKS_HALAMAN_DAFTAR_DOKTER)
    return kelas()


def dokumen_current(kredensial, jenis):
    return kredensial.dokumen.filter(jenis=jenis, is_current=True)


def _pastikan_bisa_diedit(kredensial):
    if not kredensial.formulir_bisa_diedit:
        raise DokumenError(
            f"Kredensial berstatus {kredensial.get_status_display()}; dokumen tidak dapat diubah."
        )


def upload_dokumen(*, kredensial, jenis, berkas, oleh, menggantikan=None):
    """Simpan file upload sebagai Dokumen current baru untuk `kredensial`.

    - Izin Operasional dan Rekap SIP Dokter: selalu menggantikan dokumen current (paling banyak satu current).
    - SIP: dokumen baru (dokter lain) atau, bila `menggantikan` diisi, upload ulang SIP tersebut.
    Dokumen lama tetap tersimpan (file + data) dengan `is_current=False`.
    """
    _pastikan_bisa_diedit(kredensial)
    if jenis not in JenisDokumen.values:
        raise DokumenError("Jenis dokumen tidak dikenal.")
    if menggantikan is not None and (
        menggantikan.kredensial_id != kredensial.pk or menggantikan.jenis != jenis or not menggantikan.is_current
    ):
        raise DokumenError("Dokumen yang akan diganti tidak ditemukan pada kredensial ini atau sudah tidak aktif.")

    # ValidationError diteruskan ke pemanggil; belum ada yang ditulis. Excel hanya untuk Rekap SIP Dokter.
    info = periksa_file_upload(berkas, izinkan_xlsx=jenis == JenisDokumen.REKAP_SIP_DOKTER)
    penyimpanan = penyimpanan_dokumen()
    berkas.seek(0)
    try:
        nama_tersimpan = penyimpanan.save(
            nama_file_internal(SUBFOLDER_JENIS[jenis], EKSTENSI_TIPE_FILE[info.tipe_file]), berkas
        )
    except OSError as exc:  # storage/SDK gagal menulis (Blob/disk): belum ada file maupun baris; jangan jadi HTTP 500 mentah
        logger.error("Upload dokumen gagal: storage tidak dapat menulis (%s).", type(exc).__name__)
        raise DokumenError(PESAN_STORAGE_UPLOAD_GAGAL) from None
    try:
        with transaction.atomic():
            if jenis in JENIS_SATU_CURRENT:
                lama = list(dokumen_current(kredensial, jenis).select_for_update())
            else:
                lama = [menggantikan] if menggantikan is not None else []
            sekarang = timezone.now()
            for dokumen_lama in lama:
                dokumen_lama.is_current = False
                dokumen_lama.diganti_pada = sekarang
                dokumen_lama.save(update_fields=["is_current", "diganti_pada", "updated_at"])
            dokumen = Dokumen.objects.create(
                kredensial=kredensial,
                jenis=jenis,
                file=nama_tersimpan,
                nama_file_asli=info.nama_asli,
                tipe_file=info.tipe_file,
                ukuran_byte=info.ukuran,
                sha256=info.sha256,
                diupload_oleh=oleh,
                diupload_pada=sekarang,
                menggantikan=lama[0] if lama else None,
            )
            # Dokumen legalitas/bukti baru memengaruhi dukungan jawaban Ya; Rekap SIP memengaruhi kelengkapan SDM.
            # (Daftar dokter lama: tidak.)
            if jenis in JENIS_LEGALITAS or jenis in JENIS_BUKTI or jenis == JenisDokumen.REKAP_SIP_DOKTER:
                kredensial_services.tandai_data_berubah(kredensial)
    except IntegrityError as exc:
        _hapus_file_yatim(penyimpanan, nama_tersimpan)
        raise DokumenError("Dokumen sedang diubah bersamaan oleh admin lain. Silakan muat ulang halaman.") from exc
    except BaseException:
        _hapus_file_yatim(penyimpanan, nama_tersimpan)  # tidak ada file yatim tanpa baris database
        raise
    logger.info("Dokumen %s (%s) diupload untuk kredensial %s.", dokumen.pk, jenis, kredensial.pk)
    return dokumen


def sha256_berkas(berkas):
    """SHA-256 isi file upload (posisi baca dikembalikan ke awal)."""
    from .validators import _sha256

    return _sha256(berkas)


def hapus_file_yatim(nama):
    """Hapus file storage milik baris Dokumen yang dibatalkan transaksi pemanggil (import Rekap SIP gagal di tengah)."""
    _hapus_file_yatim(penyimpanan_dokumen(), nama)


def _hapus_file_yatim(penyimpanan, nama):
    """Hapus file yang baru ditulis bila baris database gagal dibuat. Gagal menghapus TIDAK boleh menutupi galat asli."""
    try:
        penyimpanan.delete(nama)
    except OSError as exc:
        logger.error("File dokumen yatim tidak dapat dihapus dari storage (%s): %s", type(exc).__name__, nama)


@contextmanager
def berkas_lokal(field_file):
    """Path file LOKAL untuk `field_file` di storage mana pun (OCR/ekstraksi membutuhkan path).

    - Storage yang punya path nyata (FileSystemStorage: localhost) dipakai langsung, tanpa salinan.
    - Storage tanpa `.path` (mis. Vercel Blob private): isi file disalin ke file sementara di direktori temp OS,
      dan SELALU dihapus saat keluar (sukses maupun gagal; `finally`).
    Galat membaca storage: FileNotFoundError bila file tidak ada, OSError untuk kegagalan lain.
    """
    try:
        path_lokal = field_file.path
    except NotImplementedError:
        path_lokal = None  # storage tanpa path (mis. Blob): salin ke file sementara di bawah
    except (SuspiciousFileOperation, ValueError) as exc:
        raise EkstraksiGagal("Lokasi file dokumen tidak valid.") from exc
    if path_lokal is not None:
        yield path_lokal
        return
    ekstensi = os.path.splitext(field_file.name or "")[1]
    fd, path = tempfile.mkstemp(prefix="plkk-berkas-", suffix=ekstensi)
    try:
        with os.fdopen(fd, "wb") as keluar:
            with field_file.storage.open(field_file.name, "rb") as sumber:
                for potongan in iter(lambda: sumber.read(1024 * 1024), b""):
                    keluar.write(potongan)
        yield path
    finally:
        try:
            os.remove(path)
        except OSError:  # pragma: no cover - sementara; tidak boleh menutupi galat asli
            logger.warning("File sementara tidak dapat dihapus: %s", os.path.basename(path))


def _simpan_hasil(dokumen, mulai, **kwargs):
    return HasilEkstraksi.objects.create(
        dokumen=dokumen, durasi_ms=int((time.monotonic() - mulai) * 1000), **kwargs
    )


PESAN_SIP_TANPA_OCR = (
    "SIP hanya disimpan sebagai lampiran bukti; pembacaan otomatis (OCR) SIP tidak dipakai lagi. "
    "Isi data dokter pada Rekap SIP Dokter (Template Excel atau manual)."
)


def proses_ekstraksi(dokumen, ekstraktor=None, *, paksa_ocr=False):
    """Jalankan ekstraksi teks/OCR lokal untuk dokumen yang belum terverifikasi.

    Tidak pernah melempar exception engine: kegagalan dicatat sebagai
    HasilEkstraksi GAGAL dan dokumen berstatus FAILED (file tetap ada, admin
    dapat mengisi data secara manual). Mengembalikan HasilEkstraksi baru.
    """
    _pastikan_bisa_diedit(dokumen.kredensial)
    if dokumen.jenis == JenisDokumen.SIP:
        # OCR SIP ditiadakan: SIP hanya lampiran bukti (format tiap rumah sakit berbeda). Hasil baca lama tetap tersimpan.
        raise DokumenError(PESAN_SIP_TANPA_OCR)
    if not dokumen.is_current:
        raise DokumenError("Dokumen ini sudah digantikan; ekstraksi hanya untuk dokumen aktif.")
    if dokumen.status_verifikasi == StatusVerifikasi.VERIFIED:
        raise DokumenError("Dokumen sudah terverifikasi; ekstraksi ulang tidak diperlukan.")

    dokumen.status_proses = StatusProses.PROCESSING
    dokumen.save(update_fields=["status_proses", "updated_at"])
    mulai = time.monotonic()
    try:
        ekstraktor = ekstraktor or buat_ekstraktor(dokumen.jenis)
        with berkas_lokal(dokumen.file) as path:
            mentah = ekstraktor.ekstrak(path, dokumen.tipe_file, paksa_ocr=paksa_ocr)
        # PostgreSQL menolak NUL (0x00) pada teks/JSON: buang HANYA NUL sebelum teks diparse dan disimpan.
        teks = bersihkan_nul(mentah.teks)
        if teks != (mentah.teks or ""):
            logger.info("Ekstraksi dokumen %s: %d karakter NUL dibuang.", dokumen.pk, len(mentah.teks) - len(teks))
        if mentah.metode not in (MetodeEkstraksi.TEXT_LAYER_PDF, MetodeEkstraksi.OCR_LOKAL):
            raise EkstraksiGagal(f"Adapter ekstraksi mengembalikan metode tidak dikenal: {mentah.metode!r}.")
        engine = (mentah.engine or "")[:100]
        if not teks_usable(teks, 1):
            hasil = _simpan_hasil(
                dokumen,
                mulai,
                status=StatusEkstraksi.GAGAL,
                metode=mentah.metode,
                engine=engine,
                teks_mentah=teks,
                confidence=mentah.confidence,
                jumlah_halaman=mentah.jumlah_halaman,
                pesan=PESAN_TEKS_TIDAK_TERBACA,
            )
        else:
            nama_parser, field = parsers.parse(dokumen.jenis, teks)
            hasil = _simpan_hasil(
                dokumen,
                mulai,
                status=StatusEkstraksi.BERHASIL,
                metode=mentah.metode,
                engine=engine,
                teks_mentah=teks,
                confidence=mentah.confidence,
                jumlah_halaman=mentah.jumlah_halaman,
                parser=nama_parser,
                field_terparsing=field,
                pesan=getattr(mentah, "catatan", ""),  # mis. hanya sebagian halaman terbaca (batas waktu server)
            )
    except (EngineTidakTersedia, EkstraksiGagal, FileNotFoundError) as exc:
        if isinstance(exc, FileNotFoundError):
            pesan = PESAN_FILE_TIDAK_ADA
        else:
            judul = JUDUL_OCR_TIDAK_TERSEDIA if isinstance(exc, EngineTidakTersedia) else JUDUL_EKSTRAKSI_GAGAL
            pesan = f"{judul} {exc}"
        hasil = _simpan_hasil(dokumen, mulai, status=StatusEkstraksi.GAGAL, metode=MetodeEkstraksi.TIDAK_ADA, pesan=pesan)
        # Pesan engine tidak memuat isi dokumen (lihat apps.ocr.engines), sehingga aman dicatat untuk diagnosis server.
        logger.warning("Ekstraksi dokumen %s gagal: %s: %s", dokumen.pk, type(exc).__name__, pesan[:300])
    except Exception as exc:  # noqa: BLE001 - kegagalan engine tidak boleh menghilangkan dokumen
        hasil = _simpan_hasil(
            dokumen,
            mulai,
            status=StatusEkstraksi.GAGAL,
            metode=MetodeEkstraksi.TIDAK_ADA,
            pesan=f"{JUDUL_EKSTRAKSI_GAGAL} Terjadi galat tak terduga saat ekstraksi ({type(exc).__name__}).",
        )
        logger.warning("Ekstraksi dokumen %s gagal tak terduga: %s", dokumen.pk, type(exc).__name__, exc_info=True)

    dokumen.status_proses = StatusProses.EXTRACTED if hasil.status == StatusEkstraksi.BERHASIL else StatusProses.FAILED
    dokumen.save(update_fields=["status_proses", "updated_at"])
    # Hanya metadata; isi teks tidak pernah dicatat.
    logger.info(
        "Ekstraksi dokumen %s: status=%s metode=%s engine=%s halaman=%s karakter=%d durasi=%sms",
        dokumen.pk,
        hasil.status,
        hasil.metode,
        hasil.engine or "-",
        hasil.jumlah_halaman,
        len(hasil.teks_mentah),
        hasil.durasi_ms,
    )
    return hasil


def sedang_diproses(dokumen):
    """True bila ekstraksi dokumen masih berjalan. PROCESSING yang lebih lama dari PROSES_TERPUTUS_SETELAH dianggap
    terputus (fungsi server dihentikan paksa sebelum status diperbarui) sehingga ekstraksi boleh dijalankan ulang."""
    return (
        dokumen.status_proses == StatusProses.PROCESSING
        and dokumen.updated_at is not None
        and timezone.now() - dokumen.updated_at < PROSES_TERPUTUS_SETELAH
    )


def data_utama_ditemukan(hasil):
    """True bila parser menemukan minimal satu data utama dokumen legalitas (nomor / tanggal berakhir).

    Hanya untuk pesan ke pengguna: teks yang terbaca belum tentu berasal dari jenis dokumen yang benar. Sistem tidak
    mengenali jenis dokumen secara otomatis dan tidak pernah memverifikasi tanpa konfirmasi admin.
    """
    if hasil is None or hasil.status != StatusEkstraksi.BERHASIL:
        return False
    return any(hasil.field_terparsing.get(field) for field in ("nomor", "tanggal_berakhir"))


def pesan_hasil_ekstraksi(dokumen, hasil):
    """Pesan setelah ekstraksi yang memisahkan tiga hal: teks terbaca, data dokumen ditemukan, dan verifikasi.

    (level, teks) untuk django.contrib.messages; level "success" / "warning". Tidak pernah memuat isi dokumen.
    """
    if hasil.status != StatusEkstraksi.BERHASIL:
        return "warning", f"{hasil.pesan or PESAN_OCR_GAGAL} Data dokumen dapat diisi secara manual dari dokumen asli."
    tambahan = f" {hasil.pesan}" if hasil.pesan else ""
    if dokumen.jenis in FIELD_DATA and not data_utama_ditemukan(hasil):
        return "warning", (
            f"Teks berhasil dibaca, tetapi data utama {dokumen.get_jenis_display()} (nomor dan tanggal berakhir) tidak "
            "ditemukan otomatis, sehingga dokumen belum dapat diverifikasi. Pastikan file yang diunggah memang "
            f"{dokumen.get_jenis_display()}, lalu isi dan konfirmasi data secara manual.{tambahan}"
        )
    return "success", (
        "Teks berhasil diekstraksi. Dokumen BELUM terverifikasi: periksa hasil sementara terhadap dokumen asli, "
        f"koreksi bila perlu, lalu tekan Konfirmasi hasil dokumen.{tambahan}"
    )


def info_durasi_ekstraksi(hasil):
    """Informasi durasi masa berlaku yang terdeteksi parser: tanggal_dasar_terdeteksi + durasi_terdeteksi.

    Disimpan di HasilEkstraksi.field_terparsing["info_durasi"] (immutable) dan hanya
    ditampilkan sebagai bantuan admin. Sistem TIDAK menghitung tanggal berakhir darinya;
    nilai ini tidak diisikan ke form dan tidak dipakai aturan kedaluwarsa.
    """
    if hasil is None or hasil.status != StatusEkstraksi.BERHASIL:
        return {}
    info = hasil.field_terparsing.get("info_durasi")
    return info if isinstance(info, dict) else {}


def nilai_awal_koreksi(dokumen):
    """Nilai awal form koreksi: data terverifikasi terakhir, atau nilai yang ditemukan parser OCR.

    Informasi durasi sengaja TIDAK dipakai sebagai nilai awal tanggal berakhir.
    """
    if dokumen.jenis not in FIELD_DATA:
        return {}
    data = dokumen.verifikasi_terakhir
    if data is not None:
        return {field: getattr(data, field) for field in FIELD_DATA[dokumen.jenis]}
    hasil = dokumen.ekstraksi_berhasil_terakhir
    if hasil is None:
        return {}
    nilai = {}
    for field in FIELD_DATA[dokumen.jenis]:
        mentah = hasil.field_terparsing.get(field)
        if field.startswith("tanggal_"):
            try:
                nilai[field] = date.fromisoformat(mentah) if mentah else None
            except (TypeError, ValueError):
                nilai[field] = None
        else:
            nilai[field] = mentah or ""
    return nilai


def _normal(nilai):
    if isinstance(nilai, date):
        return nilai.isoformat()
    nilai = str(nilai).strip() if nilai is not None else ""
    return nilai or None


def konfirmasi_dokumen(dokumen, data, *, oleh):
    """Simpan data hasil koreksi admin sebagai VERIFIED DATA (baris VerifikasiDokumen baru).

    `data` = cleaned_data form koreksi. Hasil ekstraksi mentah tidak diubah;
    field yang berbeda dari usulan OCR dicatat di `field_dikoreksi`, dan informasi durasi
    yang tampil saat itu disalin ke `nilai_info_durasi` (audit).
    Tanggal berakhir wajib (Izin Operasional dan SIP): tanpa tanggal yang dapat
    dipastikan, dokumen tetap NEEDS_REVIEW.
    """
    _pastikan_bisa_diedit(dokumen.kredensial)
    if dokumen.jenis not in FIELD_DATA:
        raise DokumenError("Dokumen ini diverifikasi lewat halaman Aspek SDM, bukan konfirmasi field dokumen.")
    if not dokumen.is_current:
        raise DokumenError("Dokumen ini sudah digantikan; hanya dokumen aktif yang dapat dikonfirmasi.")

    field_data = FIELD_DATA[dokumen.jenis]
    # Hanya field data jenis ini yang dibaca; kunci lain (mis. "tanpa_tanggal_berakhir") diabaikan.
    nilai = {field: data.get(field) for field in field_data}
    # Penjaga aturan inti (form sudah memvalidasi; ini lapis kedua).
    if not _normal(nilai.get("nomor")):
        raise DokumenError("Nomor dokumen wajib diisi.")
    if not isinstance(nilai.get("tanggal_berakhir"), date):
        raise DokumenError(
            "Tanggal berakhir / berlaku sampai wajib diisi sebelum konfirmasi. Dokumen yang masa "
            "berlakunya belum dapat dipastikan tetap perlu review."
        )
    if dokumen.jenis == JenisDokumen.SIP and not _normal(nilai.get("nama_dokter")):
        raise DokumenError("Nama dokter wajib diisi.")

    hasil = dokumen.ekstraksi_berhasil_terakhir
    nilai_ocr = {field: (hasil.field_terparsing.get(field) if hasil else None) for field in field_data}
    dikoreksi = [field for field in field_data if _normal(nilai[field]) != _normal(nilai_ocr[field])]

    with transaction.atomic():
        sebelumnya = dokumen.verifikasi_terakhir if dokumen.status_verifikasi == StatusVerifikasi.VERIFIED else None
        verifikasi = VerifikasiDokumen.objects.create(
            dokumen=dokumen,
            hasil_ekstraksi=hasil,
            nomor=_normal(nilai.get("nomor")) or "",
            nama_dokter=_normal(nilai.get("nama_dokter")) or "",
            tanggal_terbit=nilai.get("tanggal_terbit"),
            tanggal_mulai_berlaku=nilai.get("tanggal_mulai_berlaku"),
            tanggal_berakhir=nilai.get("tanggal_berakhir"),
            nilai_ekstraksi=nilai_ocr,
            nilai_info_durasi=info_durasi_ekstraksi(hasil),
            field_dikoreksi=dikoreksi,
            berbeda_dari_ekstraksi=bool(dikoreksi),
            diverifikasi_oleh=oleh,
            diverifikasi_pada=timezone.now(),
        )
        dokumen.status_verifikasi = StatusVerifikasi.VERIFIED
        dokumen.save(update_fields=["status_verifikasi", "updated_at"])
        kolom = ("nomor", "nama_dokter", "tanggal_terbit", "tanggal_mulai_berlaku", "tanggal_berakhir")
        if sebelumnya is None or any(getattr(sebelumnya, k) != getattr(verifikasi, k) for k in kolom):
            kredensial_services.tandai_data_berubah(dokumen.kredensial)  # data terverifikasi baru/berbeda
    logger.info("Dokumen %s dikonfirmasi (dikoreksi: %s).", dokumen.pk, ", ".join(dikoreksi) or "-")
    return verifikasi
