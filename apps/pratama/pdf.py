"""Filled official Pratama form; all data/scoring remain owned by existing services."""
import io
from types import SimpleNamespace

from apps.export_pdf import lampiran
from apps.export_pdf.form_layout import FormLayout, tanggal_panjang
from apps.sdm.models import DokterRekapSIP
from . import dokumen, katalog
from .scoring import hitung
from .services import jenis_sah, label_jenis

class PdfTidakBisaDibuat(Exception):
    """Isian belum lengkap atau jenis tidak sesuai."""


def periksa(kredensial):
    """(record, hasil) bila PDF dapat dibuat; selain itu PdfTidakBisaDibuat berisi alasannya."""
    record = kredensial.pratama
    if record.versi_katalog != katalog.VERSI:
        raise PdfTidakBisaDibuat("Versi katalog Pratama berbeda; hasil tidak dinilai ulang otomatis.")
    hasil = hitung(record.jawaban)
    if not record.selesai or not hasil["lengkap"]:
        raise PdfTidakBisaDibuat("Isian belum lengkap: nilai akhir belum dapat dicetak. Lengkapi isian lalu tekan Simpan.")
    if not jenis_sah(kredensial):
        raise PdfTidakBisaDibuat("Jenis faskes kredensial ini tidak sesuai formulir Pratama.")
    masalah = dokumen.masalah_tersimpan(record)
    if masalah:
        butir = ", ".join(i["label"] for i in katalog.LEGALITAS if i["kode"] in masalah)
        raise PdfTidakBisaDibuat(f"Jawaban Ya untuk {butir} belum didukung dokumen. Periksa Aspek Legalitas lalu tekan "
                                 "Simpan.")
    return record, hasil


def bangun_pdf(kredensial):
    """PDF formulir terisi; bila ada dokumen pendukung atau Rekap SIP Dokter, diikuti Daftar Lampiran dan lampirannya
    (susunan sama dengan export RS, apps/export_pdf/lampiran.py)."""
    return bangun_export(kredensial, versi=kredensial.pratama.revisi).data


def bangun_export(kredensial, *, versi):
    """Bahan export resmi (apps/export_pdf/services.py): `data` (formulir + lampiran), `halaman_formulir` (pembanding
    jumlah halaman scan bertanda tangan), `lampiran` (ringkasan untuk snapshot; None bila tanpa lampiran), `record`,
    dan `hasil` (nilai dihitung ulang di server)."""
    from pypdf import PdfReader

    record, hasil = periksa(kredensial)
    data = formulir(kredensial, record, hasil)
    bahan = SimpleNamespace(data=data, halaman_formulir=len(PdfReader(io.BytesIO(data)).pages), lampiran=None,
                            record=record, hasil=hasil)
    if not lampiran.dokumen_lampiran(kredensial) and not DokterRekapSIP.objects.filter(kredensial=kredensial).exists():
        return bahan
    try:
        gabungan = lampiran.gabungkan(kredensial, SimpleNamespace(data=data), versi=versi)
    except lampiran.LampiranGagal as exc:
        raise PdfTidakBisaDibuat(str(exc)) from None
    bahan.data, bahan.lampiran = gabungan.data, gabungan.snapshot()
    return bahan


def formulir(kredensial, record, hasil):
    """Official Pratama form layout. `bangun_export` (completed forms) and the read-only monitoring export
    (apps/export_pdf/baca_saja.py, also unfinished forms) both render through this single function."""
    layout = FormLayout("Formulir Kredensialing PLKK Pratama")
    ident = record.identitas
    fields = [(1, "Nama", kredensial.nama_faskes_snapshot), (2, "Alamat", ident.get("alamat", "")),
              (3, "Kode Pos", ident.get("kode_pos", "")), (4, "Nomor Telepon", ident.get("nomor_telepon", "")),
              (5, "Alamat e-mail", ident.get("email", "")), (6, "NPWP", ident.get("npwp", "")),
              (7, "Jenis", layout.choices(list(katalog.JENIS.values()), label_jenis(kredensial))),
              (8, "Status Kepemilikan", layout.choices(katalog.SUMBER["kepemilikan"], ident.get("status_kepemilikan", ""))),
              (9, "Nama dokter penanggung jawab", ident.get("dokter_penanggung_jawab", "")),
              (10, "Nomor telepon dokter penanggung jawab", ident.get("telepon_dokter", ""))]
    # A confirmed new-facility type outside the printed alternatives must still be visible, never silently relabelled.
    if label_jenis(kredensial) not in katalog.JENIS.values():
        fields[6][2].append(f"(•) {label_jenis(kredensial)}")
    layout.identity("Identitas PLKK", fields)
    layout.identity("Identitas Pemilik", [(1, "Nama Pemilik/Pimpinan", ident.get("nama_pemilik", "")),
                    (2, "Nomor Telepon/Handphone", ident.get("telepon_pemilik", "")),
                    (3, "Alamat e-mail", ident.get("email_pemilik", ""))])
    layout.legal(katalog.LEGALITAS, record.jawaban)
    for aspect, result, letter in zip(katalog.ASPEK, hasil["aspek"], "abc"):
        layout.aspect(aspect, result, record.jawaban, letter)
    layout.recap(hasil)
    layout.approval(ident, tanggal_panjang(ident.get("tanggal_penilaian", "")))
    return layout.build()
