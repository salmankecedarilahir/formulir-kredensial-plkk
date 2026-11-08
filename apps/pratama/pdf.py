"""Filled official Pratama form; all data/scoring remain owned by existing services."""
from datetime import date
from types import SimpleNamespace

from apps.export_pdf import lampiran
from apps.export_pdf.form_layout import FormLayout
from apps.sdm.models import DokterRekapSIP
from . import dokumen, katalog
from .scoring import hitung
from .services import jenis_sah, label_jenis

BULAN = ["Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus", "September", "Oktober",
         "November", "Desember"]


class PdfTidakBisaDibuat(Exception):
    """Isian belum lengkap atau jenis tidak sesuai."""


def _tanggal(iso):
    try:
        d = date.fromisoformat(iso)
    except (TypeError, ValueError):
        return iso or ""
    return f"{d.day} {BULAN[d.month - 1]} {d.year}"


def bangun_pdf(kredensial):
    """PDF formulir terisi; bila ada dokumen pendukung atau Rekap SIP Dokter, diikuti Daftar Lampiran dan lampirannya
    (susunan sama dengan export RS, apps/export_pdf/lampiran.py)."""
    record = kredensial.pratama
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
    data = _formulir(kredensial, record, hasil)
    if not lampiran.dokumen_lampiran(kredensial) and not DokterRekapSIP.objects.filter(kredensial=kredensial).exists():
        return data
    try:
        return lampiran.gabungkan(kredensial, SimpleNamespace(data=data), versi=record.revisi).data
    except lampiran.LampiranGagal as exc:
        raise PdfTidakBisaDibuat(str(exc)) from None


def _formulir(kredensial, record, hasil):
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
    layout.approval(ident, _tanggal(ident.get("tanggal_penilaian", "")))
    return layout.build()
