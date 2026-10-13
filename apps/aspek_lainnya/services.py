"""Alur Aspek Lainnya (dipisah dari view agar mudah diuji).

    aspek_lainnya            baris AspekLainnya milik kredensial (dibuat bila belum ada)
    validasi_jawaban         pilihan harus kode sah butir tersebut; "lengkap" mewajibkan semua butir
    evaluasi_aspek_lainnya   Nilai Aspek (c) dari jawaban (apps.scoring.aspek_lainnya), selalu dihitung server
    simpan_aspek_lainnya     Simpan Draft / Simpan & Lanjutkan (+ LogAspekLainnya)
    aspek_lainnya_lengkap    untuk stepper

Tidak ada fungsi yang menerima id kredensial dari luar: kredensial selalu objek yang sudah
diambil view dari URL. Nilai/skor dari browser tidak pernah dibaca: hanya kode jawaban.
"""

from django.db import transaction
from django.utils import timezone

from apps.kredensial import services as kredensial_services
from apps.scoring import aspek_lainnya as aturan

from . import katalog
from .models import AksiLogAspekLainnya, AspekLainnya, LogAspekLainnya

PESAN_LANJUT = "Data Aspek Lainnya berhasil disimpan. Lanjutkan ke Review."
PESAN_PILIHAN_TIDAK_VALID = "Pilihan tidak valid."
PESAN_WAJIB = "Pilih salah satu jawaban."


class AspekLainnyaError(Exception):
    """Aksi ditolak oleh aturan alur Aspek Lainnya (pesan untuk ditampilkan ke admin)."""


class AspekLainnyaTidakValid(AspekLainnyaError):
    """Validasi gagal. `errors` = {kode butir atau "__all__": [pesan]}."""

    def __init__(self, errors):
        self.errors = errors
        super().__init__("; ".join(" ".join(v) for v in errors.values()))


def aspek_lainnya(kredensial):
    aspek, _ = AspekLainnya.objects.get_or_create(kredensial=kredensial)
    return aspek


def _pastikan_bisa_diedit(kredensial):
    if not kredensial.formulir_bisa_diedit:
        raise AspekLainnyaError(
            f"Kredensial berstatus {kredensial.get_status_display()}; data Aspek Lainnya tidak dapat diubah."
        )


def _normalisasi(jawaban):
    """Hanya butir katalog yang dibaca; butir yang tidak dikirim = BELUM_DIJAWAB."""
    return {kode: jawaban.get(kode) or katalog.BELUM_DIJAWAB for kode in katalog.ITEM}


def evaluasi_aspek_lainnya(*, aspek=None, jawaban=None):
    """HasilNilaiAspekLainnya dari jawaban tersimpan (`aspek`) atau `jawaban` yang sudah tervalidasi."""
    if jawaban is None:
        jawaban = aspek.jawaban()
    return aturan.hitung_nilai_aspek_lainnya(
        butir=katalog.SEMUA_BUTIR, jawaban=_normalisasi(jawaban), belum_dijawab=katalog.BELUM_DIJAWAB
    )


def validasi_jawaban(jawaban, *, lengkap):
    """{kode butir: [pesan]} (kosong = valid).

    - Simpan Draft (`lengkap=False`): butir boleh belum dijawab; kode di luar pilihan butir ditolak.
    - Simpan & Lanjutkan: semua butir wajib dijawab, dan Nilai Aspek (c) harus dapat difinalisasi
      (tidak ada pilihan yang aturan nilainya masih PERLU KONFIRMASI).
    """
    errors = {}
    jawaban = _normalisasi(jawaban)
    for kode, nilai in jawaban.items():
        if nilai not in katalog.nilai_sah(kode):
            errors[kode] = [PESAN_PILIHAN_TIDAK_VALID]
        elif lengkap and nilai == katalog.BELUM_DIJAWAB:
            errors[kode] = [PESAN_WAJIB]
    if errors or not lengkap:
        return errors

    hasil = evaluasi_aspek_lainnya(jawaban=jawaban)
    for butir in hasil.butir:
        if butir.status == aturan.STATUS_PERLU_KONFIRMASI:
            errors[butir.kode] = [butir.keterangan]
    if not hasil.final and not errors:  # penjaga: status lain yang tidak final
        errors["__all__"] = list(hasil.pesan) or ["Nilai Aspek Lainnya belum dapat difinalisasi."]
    return errors


def aspek_lainnya_lengkap(kredensial):
    """True bila semua butir Aspek Lainnya terjawab dan Nilai Aspek (c) dapat difinalisasi."""
    aspek = AspekLainnya.objects.filter(kredensial=kredensial).first()
    if aspek is None:
        return False
    return not validasi_jawaban(aspek.jawaban(), lengkap=True)


def _rincian(hasil):
    return {
        "status": hasil.status,
        "nilai_aspek": hasil.nilai_aspek,
        "nilai_maks": hasil.nilai_maks,
        "butir": [
            {"kode": b.kode, "label": b.label, "nilai": b.nilai, "status": b.status, "keterangan": b.keterangan}
            for b in hasil.butir
        ],
    }


def simpan_aspek_lainnya(kredensial, jawaban, *, oleh, lengkap):
    """Simpan jawaban Aspek Lainnya.

    - lengkap=False (Simpan Draft): boleh belum lengkap; catatan nilai c yang tercatat dikosongkan.
    - lengkap=True (Simpan & Lanjutkan): semua butir wajib; Nilai Aspek (c) dihitung ulang di server
      dan dicatat. Status kredensial TIDAK diubah.
    Setiap penyimpanan yang mengubah sesuatu dicatat di LogAspekLainnya. Perubahan jawaban/nilai tercatat pada kredensial
    yang sudah punya dokumen akhir mengembalikan status ke IN_PROGRESS (kredensial.services.tandai_data_berubah).
    """
    _pastikan_bisa_diedit(kredensial)
    jawaban = _normalisasi(jawaban)
    with transaction.atomic():
        aspek_lainnya(kredensial)  # pastikan baris ada sebelum dikunci
        aspek = AspekLainnya.objects.select_for_update().get(kredensial=kredensial)
        errors = validasi_jawaban(jawaban, lengkap=lengkap)
        if errors:
            raise AspekLainnyaTidakValid(errors)

        lama = aspek.jawaban()
        nilai_sebelumnya = aspek.nilai_aspek_c
        perubahan = {kode: [lama[kode], jawaban[kode]] for kode in katalog.ITEM if lama[kode] != jawaban[kode]}
        for kode in katalog.ITEM:
            setattr(aspek, kode, jawaban[kode])
        aspek.diperbarui_oleh = oleh
        if lengkap:
            hasil = evaluasi_aspek_lainnya(aspek=aspek)
            if not hasil.final:  # penjaga terakhir: nilai c tidak pernah dicatat bila belum final
                raise AspekLainnyaTidakValid({"__all__": list(hasil.pesan) or ["Nilai Aspek Lainnya belum final."]})
            aspek.nilai_aspek_c = hasil.nilai_aspek
            aspek.rincian_nilai = _rincian(hasil)
            aspek.dinilai_pada = timezone.now()
            aspek.dinilai_oleh = oleh
        else:
            aspek.nilai_aspek_c = None
            aspek.rincian_nilai = {}
            aspek.dinilai_pada = None
            aspek.dinilai_oleh = None
        aspek.save()
        if perubahan or nilai_sebelumnya != aspek.nilai_aspek_c:  # jawaban berubah, atau nilai tercatat berubah/ter-reset
            kredensial_services.tandai_data_berubah(kredensial)

        if perubahan or lengkap or nilai_sebelumnya is not None:
            LogAspekLainnya.objects.create(
                kredensial=kredensial,
                aksi=AksiLogAspekLainnya.SIMPAN_LANJUT if lengkap else AksiLogAspekLainnya.SIMPAN_DRAFT,
                perubahan=perubahan,
                nilai_aspek_c=aspek.nilai_aspek_c,
                nilai_sebelumnya=nilai_sebelumnya,
                oleh=oleh,
                pada=timezone.now(),
            )
    return aspek
