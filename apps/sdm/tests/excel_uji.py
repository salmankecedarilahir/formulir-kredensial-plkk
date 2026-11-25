"""Pembuat file Excel uji (data FIKTIF) dari Template Rekap SIP Dokter yang sama dengan yang diunduh pengguna."""

import io
import zipfile
from datetime import date, timedelta

from apps.documents.tests.fixtures import unggah

MIME_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

DOKTER_STANDAR = (
    ("dr. Andi Fiktif", "Dokter umum", "446/0001/SIP/UJI/2024", "30/06/2029"),
    ("dr. Budi Contoh, Sp.PD", "Spesialis penyakit dalam", "446/0002/SIP/UJI/2024", date(2029, 6, 30)),
    ("drg. Citra Uji", "Dokter gigi / lainnya", "446/0003/SIP/UJI/2024", "01/01/2020"),
)


def workbook_template():
    from openpyxl import load_workbook

    from apps.sdm import excel_rekap

    return load_workbook(io.BytesIO(excel_rekap.buat_template()))


def isi_template(baris, *, mulai=2, wb=None):
    """Workbook template berisi `baris` [(nama, jenis, nomor, berlaku)] mulai baris Excel `mulai`."""
    wb = wb or workbook_template()
    ws = wb["Rekap SIP Dokter"]
    for i, isi in enumerate(baris):
        for kolom, nilai in enumerate(isi, start=1):
            ws.cell(row=mulai + i, column=kolom, value=nilai)
    return wb


def simpan(wb):
    keluaran = io.BytesIO()
    wb.save(keluaran)
    return keluaran.getvalue()


def file_template(baris=DOKTER_STANDAR, *, nama="rekap-sip.xlsx", **kwargs):
    return unggah(nama, simpan(isi_template(baris, **kwargs)), MIME_XLSX)


def dokter_sintetis(n, *, awal=1, berlaku=None):
    """n dokter fiktif bervariasi jenis; nomor SIP unik dengan nol di depan."""
    from apps.sdm import katalog

    jenis = ["Dokter umum", *(f"Spesialis {l[0].lower()}{l[1:]}" for _, l in katalog.SPESIALISASI_RESMI),
             "Spesialis lain: Anak", "Dokter gigi / lainnya"]
    berlaku = berlaku or (date.today() + timedelta(days=400))
    return [(f"dr. Fiktif Uji {i:05d}", jenis[i % len(jenis)], f"0{i:05d}/SIP/UJI/{2020 + i % 7}",
             berlaku.strftime("%d/%m/%Y") if i % 2 else berlaku) for i in range(awal, awal + n)]


def tambah_bagian_zip(isi_xlsx, bagian):
    """Salinan arsip .xlsx dengan bagian tambahan {nama: bytes} (mis. vbaProject.bin) untuk uji file berbahaya."""
    asal = zipfile.ZipFile(io.BytesIO(isi_xlsx))
    keluaran = io.BytesIO()
    with zipfile.ZipFile(keluaran, "w", zipfile.ZIP_DEFLATED) as baru:
        for info in asal.infolist():
            baru.writestr(info, asal.read(info.filename))
        for nama, data in bagian.items():
            baru.writestr(nama, data)
    return keluaran.getvalue()


def ganti_bagian_zip(isi_xlsx, nama, fungsi):
    asal = zipfile.ZipFile(io.BytesIO(isi_xlsx))
    keluaran = io.BytesIO()
    with zipfile.ZipFile(keluaran, "w", zipfile.ZIP_DEFLATED) as baru:
        for info in asal.infolist():
            data = asal.read(info.filename)
            baru.writestr(info, fungsi(data) if info.filename == nama else data)
    return keluaran.getvalue()
