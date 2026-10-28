"""Filled official Pratama form; all data/scoring remain owned by existing services."""
from datetime import date

from apps.export_pdf.form_layout import FormLayout
from . import katalog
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
    record = kredensial.pratama
    hasil = hitung(record.jawaban)
    if not record.selesai or not hasil["lengkap"]:
        raise PdfTidakBisaDibuat("Isian belum lengkap: nilai akhir belum dapat dicetak.")
    if not jenis_sah(kredensial):
        raise PdfTidakBisaDibuat("Jenis faskes kredensial ini tidak sesuai formulir Pratama.")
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
