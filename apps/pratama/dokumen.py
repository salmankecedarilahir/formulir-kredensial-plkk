"""Dokumen pendukung Formulir Pratama (Klinik, Puskesmas, Balai Pengobatan, Praktik Dokter Bersama), sama dengan RS.

    legalitas_28 Surat Izin Operasional   upload + baca teks/OCR + konfirmasi admin; Ya wajib izin terverifikasi berlaku
    legalitas_29 SIP                      SIP (satu PDF boleh berisi banyak SIP) dibaca per halaman -> Rekap SIP Dokter;
                                          Ya wajib rekap dikonfirmasi dengan minimal satu SIP yang masih berlaku
    legalitas_30 NPWP                     file bukti tanpa OCR; Ya wajib ada file
    legalitas_31 BPJS Ketenagakerjaan     file bukti tanpa OCR; Ya wajib ada file
    legalitas_32 Dokter penanggung jawab  tanpa dokumen (formulir sumber tidak memintanya)

Aturan dukungan dokumen memakai fungsi Aspek Legalitas RS (apps/kredensial/legalitas.py). Konfirmasi Rekap SIP Dokter
mengisi butir SDM Dokter umum (1 / > 1) dan Dokter spesialis (Tidak / Ada); jawabannya tetap dapat diubah admin.
"""

from django.db import transaction
from django.utils import timezone

from apps.documents.models import JenisDokumen
from apps.kredensial import legalitas as legalitas_rs
from apps.kredensial import services as kredensial_services

from . import katalog

YA = "YA"
BUTIR_IZIN, BUTIR_SIP, BUTIR_NPWP, BUTIR_BPJS = "legalitas_28", "legalitas_29", "legalitas_30", "legalitas_31"
JENIS_DOKUMEN_BUTIR = {BUTIR_IZIN: JenisDokumen.IZIN_OPERASIONAL, BUTIR_SIP: JenisDokumen.SIP}
JENIS_BUKTI_BUTIR = {BUTIR_NPWP: JenisDokumen.NPWP, BUTIR_BPJS: JenisDokumen.BPJS_KETENAGAKERJAAN}
DOKUMEN_YA = {
    BUTIR_IZIN: legalitas_rs.DOKUMEN_YA[legalitas_rs.BUTIR_IZIN],
    BUTIR_SIP: legalitas_rs.DOKUMEN_YA[legalitas_rs.BUTIR_SIP],
    BUTIR_NPWP: legalitas_rs.DOKUMEN_YA[legalitas_rs.BUTIR_NPWP],
    BUTIR_BPJS: legalitas_rs.DOKUMEN_YA[legalitas_rs.BUTIR_BPJS],
}


def _pilihan(kode_butir, label):
    """Kode pilihan katalog dengan label persis `label` (gagal saat impor bila workbook berubah)."""
    butir = next(i for i in (*katalog.LEGALITAS, *katalog.ITEM_SKOR) if i["kode"] == kode_butir)
    return next(p["kode"] for p in butir["pilihan"] if p["label"] == label)


BUTIR_DOKTER_UMUM, BUTIR_DOKTER_SPESIALIS = "sdm_37", "sdm_39"
UMUM_SATU, UMUM_LEBIH = _pilihan(BUTIR_DOKTER_UMUM, "1"), _pilihan(BUTIR_DOKTER_UMUM, "> 1")
SPESIALIS_TIDAK, SPESIALIS_ADA = _pilihan(BUTIR_DOKTER_SPESIALIS, "Tidak"), _pilihan(BUTIR_DOKTER_SPESIALIS, "Ada")
assert {_pilihan(kode, "Ya") for kode in (*JENIS_DOKUMEN_BUTIR, *JENIS_BUKTI_BUTIR)} == {YA}


def dokumen_current(kredensial):
    """{jenis: [Dokumen current]} untuk keempat jenis dokumen legalitas Pratama."""
    return {
        jenis: legalitas_rs.dokumen_current(kredensial, jenis)
        for jenis in (*JENIS_DOKUMEN_BUTIR.values(), *JENIS_BUKTI_BUTIR.values())
    }


def evaluasi(kredensial, *, dokumen=None, tanggal_acuan=None):
    """{kode butir: EvaluasiDokumen} apakah dokumen current dapat menjadi dasar jawaban Ya."""
    dokumen = dokumen or dokumen_current(kredensial)
    return {
        BUTIR_IZIN: legalitas_rs.evaluasi_izin_operasional(
            kredensial, dokumen=dokumen[JenisDokumen.IZIN_OPERASIONAL], tanggal_acuan=tanggal_acuan
        ),
        BUTIR_SIP: legalitas_rs.evaluasi_sip(kredensial, dokumen=dokumen[JenisDokumen.SIP], tanggal_acuan=tanggal_acuan),
        **{
            kode: legalitas_rs.evaluasi_bukti(kredensial, jenis, dokumen=dokumen[jenis])
            for kode, jenis in JENIS_BUKTI_BUTIR.items()
        },
    }


def masalah(jawaban, hasil_evaluasi, *, lengkap):
    """{kode butir: [pesan]} untuk jawaban Ya yang tidak didukung dokumen (kosong = valid)."""
    hasil = {}
    for kode, eval_ in hasil_evaluasi.items():
        if jawaban.get(kode) != YA:
            continue
        pesan = legalitas_rs.pesan_jawaban_ya(eval_, DOKUMEN_YA[kode], bukti=kode in JENIS_BUKTI_BUTIR, lengkap=lengkap)
        if pesan:
            hasil[kode] = pesan
    return hasil


def masalah_tersimpan(record, hasil_evaluasi=None):
    """Jawaban Ya tersimpan yang kini tidak (lagi) didukung dokumen, mis. izin kedaluwarsa atau rekap diubah."""
    return masalah(record.jawaban, hasil_evaluasi or evaluasi(record.kredensial), lengkap=True)


def jawaban_sdm(baris):
    """{kode butir: kode pilihan} dari baris rekap: Dokter umum 1 / > 1 dan Dokter spesialis Ada / Tidak.

    Tanpa dokter umum pada rekap, butir Dokter umum tidak diisi: formulir hanya punya pilihan 1 dan > 1.
    Dokter gigi / lainnya tidak dihitung; spesialis lain (di luar 17 kategori resmi) dihitung sebagai dokter spesialis.
    """
    from apps.sdm import katalog as katalog_sdm

    umum = sum(1 for b in baris if b.kategori == katalog_sdm.DOKTER_UMUM)
    spesialis = any(b.kategori == katalog_sdm.DOKTER_SPESIALIS for b in baris)
    hasil = {BUTIR_DOKTER_SPESIALIS: SPESIALIS_ADA if spesialis else SPESIALIS_TIDAK}
    if umum:
        hasil[BUTIR_DOKTER_UMUM] = UMUM_LEBIH if umum > 1 else UMUM_SATU
    return hasil


def konfirmasi_rekap(kredensial, *, oleh=None):
    """Konfirmasi Rekap SIP Dokter Formulir Pratama: isi butir Dokter umum/spesialis, catat waktu konfirmasi.

    Menaikkan revisi formulir (tab lain yang masih terbuka harus dimuat ulang sebelum menyimpan).
    """
    from apps.sdm import rekap
    from apps.sdm.services import SDMTidakValid

    from .models import FormulirPratama

    with transaction.atomic():
        record = FormulirPratama.objects.select_for_update().get(kredensial=kredensial)
        baris = rekap.baris_rekap(kredensial)
        pesan = rekap.masalah_rekap(baris)
        if pesan:
            raise SDMTidakValid({"__all__": pesan})
        record.jawaban = {**record.jawaban, **jawaban_sdm(baris)}
        record.rekap_dikonfirmasi_pada = timezone.now()
        record.rekap_dikonfirmasi_oleh = oleh
        record.revisi += 1
        record.full_clean()
        record.save()
        kredensial_services.tandai_data_berubah(kredensial)
    return record
