"""Alur Aspek Sarana dan Prasarana (dipisah dari view agar mudah diuji).

    aspek_sarpras        baris AspekSarpras milik kredensial (dibuat bila belum ada)
    validasi_jawaban     pilihan harus kode sah butir tersebut; "lengkap" mewajibkan semua butir
    evaluasi_sarpras     Nilai Aspek (b) dari jawaban (apps.scoring.sarpras), selalu dihitung server
    simpan_aspek_sarpras Simpan Draft / Simpan & Lanjutkan (+ LogSarpras)
    sarpras_lengkap      untuk stepper

Tidak ada fungsi yang menerima id kredensial dari luar: kredensial selalu objek yang sudah
diambil view dari URL. Nilai/skor dari browser tidak pernah dibaca: hanya kode jawaban.
"""

from django.db import transaction
from django.utils import timezone

from apps.kredensial import services as kredensial_services
from apps.scoring import sarpras as aturan

from . import katalog
from .models import AksiLogSarpras, AspekSarpras, LogSarpras

PESAN_SARPRAS_LANJUT = "Data Sarana dan Prasarana berhasil disimpan. Lanjutkan pengisian Aspek Lainnya."
PESAN_PILIHAN_TIDAK_VALID = "Pilihan tidak valid."
PESAN_WAJIB = "Pilih salah satu jawaban."


class SarprasError(Exception):
    """Aksi ditolak oleh aturan alur Sarpras (pesan untuk ditampilkan ke admin)."""


class SarprasTidakValid(SarprasError):
    """Validasi gagal. `errors` = {kode butir atau "__all__": [pesan]}."""

    def __init__(self, errors):
        self.errors = errors
        super().__init__("; ".join(" ".join(v) for v in errors.values()))


def aspek_sarpras(kredensial):
    aspek, _ = AspekSarpras.objects.get_or_create(kredensial=kredensial)
    return aspek


def _pastikan_bisa_diedit(kredensial):
    if not kredensial.formulir_bisa_diedit:
        raise SarprasError(
            f"Kredensial berstatus {kredensial.get_status_display()}; data Sarana dan Prasarana tidak dapat diubah."
        )


def _normalisasi(jawaban):
    """Hanya butir katalog yang dibaca; butir yang tidak dikirim = BELUM_DIJAWAB."""
    return {kode: jawaban.get(kode) or katalog.BELUM_DIJAWAB for kode in katalog.ITEM}


def evaluasi_sarpras(*, aspek=None, jawaban=None):
    """HasilNilaiSarpras dari jawaban tersimpan (`aspek`) atau `jawaban` yang sudah tervalidasi."""
    if jawaban is None:
        jawaban = aspek.jawaban()
    return aturan.hitung_nilai_aspek_sarpras(
        kelompok=katalog.KELOMPOK, jawaban=_normalisasi(jawaban), belum_dijawab=katalog.BELUM_DIJAWAB
    )


def validasi_jawaban(jawaban, *, lengkap):
    """{kode butir: [pesan]} (kosong = valid).

    - Simpan Draft (`lengkap=False`): butir boleh belum dijawab; kode di luar pilihan butir ditolak.
    - Simpan & Lanjutkan: semua butir wajib dijawab, dan Nilai Aspek (b) harus dapat difinalisasi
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

    hasil = evaluasi_sarpras(jawaban=jawaban)
    for butir in hasil.butir:
        if butir.status == aturan.STATUS_PERLU_KONFIRMASI:
            errors[butir.kode] = [butir.keterangan]
    if not hasil.final and not errors:  # penjaga: status lain yang tidak final
        errors["__all__"] = list(hasil.pesan) or ["Nilai Aspek Sarana dan Prasarana belum dapat difinalisasi."]
    return errors


def sarpras_lengkap(kredensial):
    """True bila semua butir Sarpras terjawab dan Nilai Aspek (b) dapat difinalisasi."""
    aspek = AspekSarpras.objects.filter(kredensial=kredensial).first()
    if aspek is None:
        return False
    return not validasi_jawaban(aspek.jawaban(), lengkap=True)


def _rincian(hasil):
    return {
        "status": hasil.status,
        "nilai_aspek": hasil.nilai_aspek,
        "nilai_maks": hasil.nilai_maks,
        "kelompok": [
            {"kode": k.kode, "label": k.label, "nilai": k.nilai, "nilai_maks": k.nilai_maks} for k in hasil.kelompok
        ],
        "butir": [
            {"kode": b.kode, "label": b.label, "nilai": b.nilai, "status": b.status, "keterangan": b.keterangan}
            for b in hasil.butir
        ],
    }


def simpan_aspek_sarpras(kredensial, jawaban, *, oleh, lengkap):
    """Simpan jawaban Sarpras.

    - lengkap=False (Simpan Draft): boleh belum lengkap; catatan nilai b yang tercatat dikosongkan.
    - lengkap=True (Simpan & Lanjutkan): semua butir wajib; Nilai Aspek (b) dihitung ulang di server
      dan dicatat. Status kredensial TIDAK diubah.
    Setiap penyimpanan yang mengubah sesuatu dicatat di LogSarpras. Perubahan jawaban/nilai tercatat pada kredensial yang
    sudah punya dokumen akhir mengembalikan status ke IN_PROGRESS (kredensial.services.tandai_data_berubah).
    """
    _pastikan_bisa_diedit(kredensial)
    jawaban = _normalisasi(jawaban)
    with transaction.atomic():
        aspek_sarpras(kredensial)  # pastikan baris ada sebelum dikunci
        aspek = AspekSarpras.objects.select_for_update().get(kredensial=kredensial)
        errors = validasi_jawaban(jawaban, lengkap=lengkap)
        if errors:
            raise SarprasTidakValid(errors)

        lama = aspek.jawaban()
        nilai_sebelumnya = aspek.nilai_aspek_b
        perubahan = {kode: [lama[kode], jawaban[kode]] for kode in katalog.ITEM if lama[kode] != jawaban[kode]}
        for kode in katalog.ITEM:
            setattr(aspek, kode, jawaban[kode])
        aspek.diperbarui_oleh = oleh
        if lengkap:
            hasil = evaluasi_sarpras(aspek=aspek)
            if not hasil.final:  # penjaga terakhir: nilai b tidak pernah dicatat bila belum final
                raise SarprasTidakValid({"__all__": list(hasil.pesan) or ["Nilai Aspek Sarana dan Prasarana belum final."]})
            aspek.nilai_aspek_b = hasil.nilai_aspek
            aspek.rincian_nilai = _rincian(hasil)
            aspek.dinilai_pada = timezone.now()
            aspek.dinilai_oleh = oleh
        else:
            aspek.nilai_aspek_b = None
            aspek.rincian_nilai = {}
            aspek.dinilai_pada = None
            aspek.dinilai_oleh = None
        aspek.save()
        if perubahan or nilai_sebelumnya != aspek.nilai_aspek_b:  # jawaban berubah, atau nilai tercatat berubah/ter-reset
            kredensial_services.tandai_data_berubah(kredensial)

        if perubahan or lengkap or nilai_sebelumnya is not None:
            LogSarpras.objects.create(
                kredensial=kredensial,
                aksi=AksiLogSarpras.SIMPAN_LANJUT if lengkap else AksiLogSarpras.SIMPAN_DRAFT,
                perubahan=perubahan,
                nilai_aspek_b=aspek.nilai_aspek_b,
                nilai_sebelumnya=nilai_sebelumnya,
                oleh=oleh,
                pada=timezone.now(),
            )
    return aspek
