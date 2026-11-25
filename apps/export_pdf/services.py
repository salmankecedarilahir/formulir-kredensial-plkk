"""Workflow dokumen akhir (Tahap 8), dipisah dari view agar mudah diuji.

    buat_export(kredensial, oleh)
        kunci baris Kredensial -> hitung ulang Review (Tahap 7) -> tolak bila belum FINAL (alasan = alasan
        Review) -> snapshot -> baca template (cek SHA-256) -> overlay -> gabung Daftar Lampiran + seluruh dokumen
        asli current (lampiran.py) -> SATU PDF baru di storage privat -> baris ExportPDF versi berikutnya.
        Gagal di langkah mana pun (termasuk satu lampiran yang tidak dapat dibaca): tidak ada baris dan tidak ada file.
        `jumlah_halaman` = halaman formulir resmi (pembanding scan bertanda tangan); total halaman file dan rincian
        lampiran ada di snapshot["lampiran"].
        Formulir Pratama memakai alur yang sama: isian tersimpan harus lengkap (nilai dihitung ulang di server),
        lalu formulir Pratama + lampiran (apps/pratama/pdf.py) menjadi versi export berikutnya (_bahan_pratama).
    upload_pdf_bertanda_tangan(export, berkas, oleh)
        validasi PDF -> file baru di storage privat -> PDFBertandaTangan revisi berikutnya untuk VERSI
        export itu (revisi lama tetap). Jumlah halaman berbeda / file identik dengan PDF export = peringatan.

Tidak ada nilai, total, persentase, maupun kategori yang diterima dari pemanggil/browser: semuanya dari
Review yang dihitung ulang di server pada saat export. Template resmi hanya dibuka dengan mode "rb".

Status Kredensial ikut ditetapkan SETELAH operasi berhasil, di dalam transaksi yang sama dengan baris barunya
(kredensial.services.tetapkan_status_dokumen_akhir): export berhasil -> "Menunggu PDF bertanda tangan"; upload
PDF bertanda tangan berhasil untuk versi export terbaru -> "Selesai". Operasi yang gagal tidak mengubah status.
"""

import hashlib
import logging
import re
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace

from django.conf import settings
from django.core.files.base import ContentFile
from django.db import IntegrityError, transaction
from django.db.models import Max
from django.utils import timezone

from apps.core import kuota
from apps.accounts.aktor import nama_tampil
from apps.documents import masa_berlaku
from apps.documents.storage import nama_file_internal, penyimpanan_dokumen
from apps.faskes import klasifikasi
from apps.kredensial import review
from apps.kredensial import services as kredensial_services
from apps.kredensial.models import Kredensial

from . import lampiran, mapping, overlay, snapshot, validators
from .models import SUBFOLDER_GENERATED, SUBFOLDER_SIGNED, ExportPDF, PDFBertandaTangan

logger = logging.getLogger(__name__)


class ExportError(Exception):
    """Aksi dokumen akhir ditolak/gagal (pesan untuk ditampilkan ke admin)."""


class ExportDitolak(ExportError):
    """Review belum FINAL (RS) / isian belum siap (Pratama): export resmi tidak boleh dibuat. `alasan` = alasannya."""

    def __init__(self, alasan, pesan="PDF resmi belum dapat dibuat karena Review belum siap dinilai."):
        self.alasan = list(alasan)
        super().__init__(pesan)


class TemplateTidakValid(ExportError):
    pass


class LampiranTidakDapatDiproses(ExportError):
    """Satu atau lebih dokumen asli tidak dapat digabung (rusak, hilang, terlalu besar, ...): export dibatalkan."""


class KredensialSudahDihapus(ExportError):
    """Kredensial terhapus (mis. dihapus bersamaan) sebelum export memperoleh kuncinya: tidak ada PDF yang dibuat."""


def _nama_user(user):
    return nama_tampil(user)


def baca_template():
    """(bytes, sha256) template resmi. Hanya dibaca ("rb"); hash wajib sama dengan settings."""
    path = Path(settings.OFFICIAL_PDF_TEMPLATE_PATH)
    try:
        with open(path, "rb") as berkas:
            data = berkas.read()
    except OSError as exc:
        raise TemplateTidakValid("Template PDF resmi tidak ditemukan; export dibatalkan.") from exc
    sha = hashlib.sha256(data).hexdigest()
    diharapkan = (settings.OFFICIAL_PDF_TEMPLATE_SHA256 or "").strip().lower()
    if not diharapkan or sha != diharapkan:
        raise TemplateTidakValid(
            "Template PDF resmi berbeda dari versi yang tercatat (SHA-256 tidak cocok); export dibatalkan."
        )
    return data, sha


def nama_file_export(kredensial, versi):
    """Nama file untuk TAMPILAN/unduhan, mis. Formulir_Kredensial_K001_2026_v1.pdf (bukan nama di disk)."""
    kode = re.sub(r"[^A-Za-z0-9-]+", "-", kredensial.kode_faskes_snapshot).strip("-") or "faskes"
    return f"Formulir_Kredensial_{kode}_{kredensial.periode}_v{versi}.pdf"


def teks_footer(kredensial, versi, waktu):
    """Footer setiap halaman formulir: hanya nomor halaman (versi/waktu export tetap di metadata dan arsip)."""
    return "Halaman {halaman} dari {jumlah}"


def _versi_terakhir(kredensial_id):
    return ExportPDF.objects.filter(kredensial_id=kredensial_id).aggregate(m=Max("versi"))["m"] or 0


def buat_export(kredensial, *, oleh):
    """Buat export PDF resmi versi berikutnya. Lempar ExportDitolak / ExportError; tidak ada efek bila gagal."""
    penyimpanan = penyimpanan_dokumen()
    nama_tersimpan = None
    try:
        with transaction.atomic():
            # Kunci baris kredensial: export bersamaan untuk kredensial yang sama diserialkan (nomor versi), dan export
            # vs hapus kredensial juga diserialkan. Bila hapus menang, baris sudah tidak ada: belum ada file maupun baris
            # yang ditulis (storage baru disentuh setelah kunci diperoleh).
            try:
                kredensial = Kredensial.objects.select_for_update().get(pk=kredensial.pk)
            except Kredensial.DoesNotExist:
                raise KredensialSudahDihapus("Kredensial sudah dihapus sehingga PDF resmi tidak dibuat.") from None
            versi = _versi_terakhir(kredensial.pk) + 1
            sekarang = timezone.now()
            # Dokumen dibaca DI DALAM kunci baris kredensial: upload/hapus bersamaan menunggu export selesai, jadi
            # lampiran = dokumen current yang sudah commit saat export ini memperoleh kunci (snapshot konsisten).
            if kredensial.jenis_formulir == klasifikasi.FORMULIR_PRATAMA:
                bahan = _bahan_pratama(kredensial, versi)
            else:
                bahan = _bahan_rs(kredensial, versi, sekarang)

            try:  # kuota penyimpanan per pengajuan (setiap Generate menyimpan versi baru)
                kuota.pastikan_kuota_penyimpanan(kredensial.pk, len(bahan.data))
            except kuota.KuotaHabis as exc:
                raise ExportError(str(exc)) from None
            try:
                # Catat tujuan sebelum save: disk penuh dapat menyisakan file parsial.
                nama_tersimpan = penyimpanan.get_available_name(nama_file_internal(SUBFOLDER_GENERATED, "pdf"))
                nama_tersimpan = penyimpanan.save(nama_tersimpan, ContentFile(bahan.data))
            except OSError as exc:
                raise ExportError("PDF resmi gagal disimpan ke storage; tidak ada versi yang dibuat.") from exc

            data_snapshot = bahan.snapshot
            nilai = data_snapshot["nilai"]
            export = ExportPDF.objects.create(
                kredensial=kredensial,
                versi=versi,
                dibuat_oleh=oleh,
                dibuat_oleh_nama=_nama_user(oleh),
                dibuat_pada=sekarang,
                nilai_a=nilai["a"],
                nilai_b=nilai["b"],
                nilai_c=nilai["c"],
                nilai_berbobot_a=nilai["nilai_berbobot_a"],
                nilai_berbobot_b=nilai["nilai_berbobot_b"],
                nilai_berbobot_c=nilai["nilai_berbobot_c"],
                total_nilai_akhir=nilai["total"],
                nilai_maksimum=nilai["maksimum"],
                persentase_exact=nilai["persentase_exact"],
                persentase_tampil=nilai["persentase_tampil"],
                kategori=nilai["kategori"],
                snapshot=data_snapshot,
                file=nama_tersimpan,
                nama_file=bahan.nama_file,
                ukuran_byte=len(bahan.data),
                sha256=hashlib.sha256(bahan.data).hexdigest(),
                jumlah_halaman=bahan.jumlah_halaman,  # halaman formulir resmi; total file di snapshot["lampiran"]
                template_sha256=bahan.template_sha256,
                versi_mapping=bahan.versi_mapping,
                peringatan=bahan.peringatan,
            )
            # Versi baru = versi terbaru dan belum bertanda tangan -> kredensial menunggu PDF bertanda tangan.
            kredensial_services.tetapkan_status_dokumen_akhir(kredensial, terbaru_bertanda_tangan=False)
    except IntegrityError as exc:
        _hapus_file(penyimpanan, nama_tersimpan)
        raise ExportError("Export sedang dibuat bersamaan oleh admin lain. Silakan muat ulang halaman.") from exc
    except BaseException:
        _hapus_file(penyimpanan, nama_tersimpan)  # tidak ada file yatim tanpa baris database
        raise
    logger.info(
        "Export PDF resmi dibuat: kredensial=%s versi=%s oleh=%s sha256=%s peringatan=%s",
        kredensial.pk, export.versi, export.dibuat_oleh_nama, export.sha256, len(export.peringatan),
    )
    return export


def _bahan_rs(kredensial, versi, sekarang):
    """Formulir RS: Review dihitung ulang (harus FINAL) -> snapshot -> overlay di atas template resmi -> lampiran."""
    tanggal_acuan = masa_berlaku.hari_ini()
    hasil_review = review.susun_review(kredensial, tanggal_acuan=tanggal_acuan)
    if not hasil_review.hasil.is_final:
        raise ExportDitolak(hasil_review.hasil.alasan_belum_siap)
    try:
        data_snapshot = snapshot.susun_snapshot(kredensial, hasil_review, tanggal_acuan=tanggal_acuan)
    except snapshot.SnapshotTidakValid as exc:
        raise ExportError(f"Data kredensial tidak dapat dijadikan dokumen akhir: {exc}") from exc

    template_bytes, template_sha = baca_template()
    try:
        hasil = overlay.buat_pdf(
            template_bytes,
            snapshot.isian(data_snapshot),
            pengesahan=data_snapshot.get("pengesahan"),
            footer=teks_footer(kredensial, versi, sekarang),
            metadata={
                "/Title": f"Formulir Kredensial PLKK Rumah Sakit - {kredensial.kode_faskes_snapshot} - "
                f"{kredensial.periode} - export v{versi}",
            },
        )
    except overlay.GenerasiPDFGagal as exc:
        raise ExportError(f"PDF resmi gagal dibuat: {exc}") from exc
    try:
        gabungan = lampiran.gabungkan(kredensial, hasil, versi=versi)
    except lampiran.LampiranGagal as exc:
        raise LampiranTidakDapatDiproses(f"PDF export tidak dibuat: {exc}") from exc
    data_snapshot["lampiran"] = gabungan.snapshot()
    return SimpleNamespace(
        data=gabungan.data, snapshot=data_snapshot, nama_file=nama_file_export(kredensial, versi),
        jumlah_halaman=hasil.jumlah_halaman, template_sha256=template_sha, versi_mapping=mapping.VERSI_MAPPING,
        peringatan=hasil.peringatan,
    )


PESAN_PRATAMA_BELUM_SIAP = "PDF resmi belum dapat dibuat karena isian Pratama belum siap."


def alasan_pratama_belum_siap(kredensial):
    """[] bila export Pratama boleh dibuat; selain itu alasannya (sama dengan syarat PDF Pratama + formulir aktif)."""
    from apps.pratama import pdf as pdf_pratama
    from apps.pratama import services as pratama_services

    if not pratama_services.boleh_edit(kredensial):
        return ["Pengisian Formulir Pratama saat ini tidak aktif atau terkunci."]
    try:
        pdf_pratama.periksa(kredensial)
    except pdf_pratama.PdfTidakBisaDibuat as exc:
        return [str(exc)]
    return []


def _bahan_pratama(kredensial, versi):
    """Formulir Pratama: isian tersimpan harus lengkap (nilai dihitung ulang di server) -> formulir + lampiran.

    Template Pratama dibangun dari katalog workbook (bukan overlay template PDF): `template_sha256` = SHA-256 workbook
    sumber katalog, `versi_mapping` = "pratama-" + awal versi katalog.
    """
    from apps.pratama import katalog as katalog_pratama
    from apps.pratama import pdf as pdf_pratama

    alasan = alasan_pratama_belum_siap(kredensial)
    if alasan:
        raise ExportDitolak(alasan, pesan=PESAN_PRATAMA_BELUM_SIAP)
    try:
        bahan = pdf_pratama.bangun_export(kredensial, versi=versi)
    except pdf_pratama.PdfTidakBisaDibuat as exc:
        raise ExportDitolak([str(exc)], pesan=PESAN_PRATAMA_BELUM_SIAP) from None
    hasil, record = bahan.hasil, bahan.record
    a, b, c = hasil["aspek"]
    persen = Fraction(hasil["total"] * 100, hasil["maksimum"])
    data_snapshot = {
        "jenis_formulir": klasifikasi.FORMULIR_PRATAMA,
        "faskes": {"kode": kredensial.kode_faskes_snapshot, "nama": kredensial.nama_faskes_snapshot,
                   "wilayah": kredensial.wilayah_snapshot, "periode": kredensial.periode},
        "katalog_versi": record.versi_katalog,
        "revisi_formulir": record.revisi,
        "identitas": record.identitas,
        "jawaban": record.jawaban,
        "nilai": {
            "a": a["nilai"], "b": b["nilai"], "c": c["nilai"],
            "bobot": {"a": a["bobot"], "b": b["bobot"], "c": c["bobot"]},
            "nilai_berbobot_a": a["berbobot"], "nilai_berbobot_b": b["berbobot"], "nilai_berbobot_c": c["berbobot"],
            "total": hasil["total"],
            "maksimum": hasil["maksimum"],
            "persentase_exact": str(persen),
            "persentase_tampil": snapshot.format_persentase(hasil["persentase"]),
            "kategori": hasil["kategori"],
        },
        "lampiran": bahan.lampiran,
    }
    kode = re.sub(r"[^A-Za-z0-9-]+", "-", kredensial.kode_faskes_snapshot).strip("-") or "faskes"
    return SimpleNamespace(
        data=bahan.data, snapshot=data_snapshot,
        nama_file=f"Formulir_Kredensial_Pratama_{kode}_{kredensial.periode}_v{versi}.pdf",
        jumlah_halaman=bahan.halaman_formulir, template_sha256=katalog_pratama.SUMBER["workbook_sha256"],
        versi_mapping=f"pratama-{record.versi_katalog[:16]}", peringatan=[],
    )


def _hapus_file(penyimpanan, nama):
    if nama:
        try:
            penyimpanan.delete(nama)
        except OSError:  # pragma: no cover - dicatat saja; kegagalan asli tetap diteruskan
            logger.exception("File sementara export tidak dapat dihapus: %s", nama)


def upload_pdf_bertanda_tangan(export, berkas, *, oleh):
    """Simpan PDF bertanda tangan sebagai revisi baru untuk `export`. ValidationError diteruskan ke pemanggil."""
    info = validators.periksa_pdf_bertanda_tangan(berkas)  # belum ada yang ditulis bila gagal
    try:
        kuota.pastikan_kuota_penyimpanan(export.kredensial_id, info.ukuran)
    except kuota.KuotaHabis as exc:
        raise ExportError(str(exc)) from None

    penyimpanan = penyimpanan_dokumen()
    berkas.seek(0)
    nama_tersimpan = None
    try:
        nama_tersimpan = penyimpanan.get_available_name(nama_file_internal(SUBFOLDER_SIGNED, "pdf"))
        nama_tersimpan = penyimpanan.save(nama_tersimpan, berkas)
        with transaction.atomic():
            export = ExportPDF.objects.select_related("kredensial").get(pk=export.pk)
            kredensial = Kredensial.objects.select_for_update().get(pk=export.kredensial_id)  # serialkan nomor revisi
            sebelumnya = PDFBertandaTangan.objects.filter(export=export).order_by("-revisi").first()
            peringatan = _peringatan_upload(export, info, sebelumnya)
            dokumen = PDFBertandaTangan.objects.create(
                export=export,
                revisi=(sebelumnya.revisi if sebelumnya else 0) + 1,
                menggantikan=sebelumnya,
                file=nama_tersimpan,
                nama_file_asli=info.nama_asli,
                ukuran_byte=info.ukuran,
                sha256=info.sha256,
                jumlah_halaman=info.jumlah_halaman,
                jumlah_halaman_sesuai=info.jumlah_halaman == export.jumlah_halaman,
                peringatan=peringatan,
                diupload_oleh=oleh,
                diupload_oleh_nama=_nama_user(oleh),
                diupload_pada=timezone.now(),
            )
            # Selesai hanya bila versi export TERBARU sudah punya PDF bertanda tangan (upload ke versi lama tidak cukup).
            terbaru = ExportPDF.objects.filter(kredensial_id=export.kredensial_id).order_by("-versi").first()
            kredensial_services.tetapkan_status_dokumen_akhir(
                kredensial, terbaru_bertanda_tangan=PDFBertandaTangan.objects.filter(export=terbaru).exists()
            )
    except IntegrityError as exc:
        _hapus_file(penyimpanan, nama_tersimpan)
        raise ExportError("PDF bertanda tangan sedang diupload bersamaan oleh admin lain. Silakan muat ulang halaman.") from exc
    except OSError as exc:
        _hapus_file(penyimpanan, nama_tersimpan)
        raise ExportError("PDF bertanda tangan gagal disimpan ke storage.") from exc
    except BaseException:
        _hapus_file(penyimpanan, nama_tersimpan)
        raise
    logger.info(
        "PDF bertanda tangan diupload: kredensial=%s export=v%s revisi=%s oleh=%s sha256=%s halaman=%s",
        export.kredensial_id, export.versi, dokumen.revisi, dokumen.diupload_oleh_nama, dokumen.sha256, dokumen.jumlah_halaman,
    )
    return dokumen


def _peringatan_upload(export, info, sebelumnya):
    peringatan = []
    if info.jumlah_halaman != export.jumlah_halaman:
        peringatan.append(
            f"Jumlah halaman PDF bertanda tangan ({info.jumlah_halaman}) berbeda dari PDF hasil export v{export.versi} "
            f"({export.jumlah_halaman} halaman). Periksa apakah semua halaman sudah di-scan dan file yang dipilih benar."
        )
    if info.sha256 == export.sha256:
        peringatan.append(
            "File identik dengan PDF hasil export (belum dicetak, ditandatangani, dan di-scan). Periksa file yang dipilih."
        )
    if sebelumnya is not None and info.sha256 == sebelumnya.sha256:
        peringatan.append(f"File identik dengan PDF bertanda tangan revisi {sebelumnya.revisi}.")
    terbaru = _versi_terakhir(export.kredensial_id)
    if export.versi != terbaru:
        peringatan.append(f"Diupload untuk export v{export.versi}, padahal versi export terbaru adalah v{terbaru}.")
    return peringatan


def daftar_export(kredensial):
    """Semua versi export kredensial (terbaru dulu) beserta revisi PDF bertanda tangannya."""
    return list(
        ExportPDF.objects.filter(kredensial=kredensial)
        .select_related("dibuat_oleh")
        .prefetch_related("pdf_bertanda_tangan")
        .order_by("-versi")
    )


def konteks_arsip(kredensial, *, hasil_review=None, kembali="review"):
    """Data section "Dokumen Akhir / Arsip" (dipakai halaman Review dan ringkasan kredensial)."""
    return {
        "export": daftar_export(kredensial),
        "bisa_generate": hasil_review is not None and hasil_review.is_final,
        "dari_review": hasil_review is not None,
        "alasan": list(hasil_review.alasan_belum_siap) if hasil_review is not None else [],
        "kembali": kembali,
    }


def konteks_arsip_pratama(kredensial):
    """Data section "Dokumen Akhir / Arsip" pada halaman Hasil Pratama (Generate langsung dari halaman itu)."""
    alasan = alasan_pratama_belum_siap(kredensial)
    return {
        "export": daftar_export(kredensial),
        "bisa_generate": not alasan,
        "dari_review": True,
        "alasan": alasan,
        "kembali": "pratama",
        "pratama": True,
    }
