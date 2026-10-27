"""Faskes baru / tidak ada di daftar master: aturan murni untuk alur "+ Faskes Baru / Tidak Ada di Daftar".

Faskes master (ALUR A) tetap memakai routing otomatis (apps.faskes.klasifikasi.tentukan_routing); modul ini tidak
dipakai untuk master. Pada ALUR B pengguna mengetik nama, memilih JENIS faskes dan JENIS FORMULIR secara terpisah:

- Rekomendasi formulir mengikuti jenis (`REKOMENDASI`, sama dengan klasifikasi.FORMULIR_PER_JENIS), tetapi tidak
  mengunci pilihan. Kombinasi yang berbeda dari rekomendasi = tidak lazim: wajib dikonfirmasi sebelum draft dibuat.
- Nama yang mirip dengan faskes lain pada Kanwil yang sama (master maupun faskes baru lain) diberi peringatan
  kemungkinan duplikat, juga wajib dikonfirmasi. Tidak ada keputusan dari nama: nama hanya dibandingkan, tidak dirutekan.
- KODE FASKES tidak diminta: faskes baru memang belum punya kode resmi. Entri baru diberi kode sementara internal
  "BARU-..." (`kode_sementara`, awalan dicadangkan sehingga tidak bertabrakan dengan kode resmi). Faskes baru yang sama
  (kantor + nama sama) memakai entri dan kodenya yang sudah tercatat untuk periode lain, termasuk entri yang kodenya dulu
  diisi pengguna (versi sebelumnya); kode entri lama tidak diubah.
- Entri disimpan sebagai Faskes bersumber FASKES_BARU (lihat apps.faskes.models): tidak tampil di dropdown master, tidak
  terklasifikasi, tidak menjadi master resmi.

Penyimpanan (kunci, entri, draft) ada di apps.kredensial.services.buat_kredensial_faskes_baru.
"""

import hashlib
import secrets
import unicodedata
from difflib import SequenceMatcher

from django.conf import settings
from django.db.models import Value
from django.db.models.functions import Lower

from . import klasifikasi, routing_nama
from .models import AWALAN_KODE_FASKES_BARU, Faskes, JenisFaskes

NILAI_PILIHAN = "baru"  # nilai opsi "+ Faskes Baru / Tidak Ada di Daftar" pada dropdown Nama Faskes
LABEL_PILIHAN = "+ Faskes Baru / Tidak Ada di Daftar"
LABEL_PENANDA = "Faskes Baru / Belum Diverifikasi"

NAMA_MIN = 3
NAMA_MAKS = 150  # master terpanjang saat ini 90 karakter; kolom database 255

JENIS_PILIHAN = (
    (JenisFaskes.RUMAH_SAKIT, "Rumah Sakit"),
    (JenisFaskes.KLINIK, "Klinik"),
    (JenisFaskes.PUSKESMAS, "Puskesmas"),
    (JenisFaskes.BALAI_PENGOBATAN, "Balai Pengobatan"),
    (JenisFaskes.PRAKTIK_DOKTER_BERSAMA, "Praktik Dokter Bersama"),
)
LABEL_JENIS = dict(JENIS_PILIHAN)
FORMULIR_PILIHAN = (
    (klasifikasi.FORMULIR_PRATAMA, "Formulir Pratama"),
    (klasifikasi.FORMULIR_RS, "Formulir Rumah Sakit"),
)
LABEL_FORMULIR = dict(FORMULIR_PILIHAN)
REKOMENDASI = {jenis: klasifikasi.FORMULIR_PER_JENIS[jenis] for jenis, _ in JENIS_PILIHAN}

# Kemiripan nama (peringatan saja). Kata jenis/umum diabaikan saat membandingkan "inti" nama.
AMBANG_MIRIP = 0.88
BATAS_MIRIP = 5
_KATA_UMUM = frozenset({
    "RS", "RSU", "RSUD", "RSIA", "RSAB", "RSKIA", "RUMAH", "SAKIT", "UMUM", "DAERAH", "KLINIK", "PRATAMA", "UTAMA",
    "PUSKESMAS", "PUSAT", "KESEHATAN", "MASYARAKAT", "BALAI", "PENGOBATAN", "PRAKTIK", "PRAKTEK", "DOKTER", "BERSAMA",
    "DR", "DRG", "PT", "CV", "DAN",
})


def fitur_aktif():
    return bool(settings.FASKES_BARU_AKTIF)


def pratama_tersedia():
    """Formulir Pratama dapat diisi (sama dengan apps.pratama.services.aktif: dua saklar)."""
    return bool(settings.KLASIFIKASI_FASKES_AKTIF and settings.FORMULIR_PRATAMA_AKTIF)


def formulir_tersedia(formulir):
    if formulir == klasifikasi.FORMULIR_RS:
        return True
    return formulir == klasifikasi.FORMULIR_PRATAMA and pratama_tersedia()


def rapikan_nama(nama):
    """Trim + spasi ganda/tab/baris baru menjadi satu spasi."""
    return " ".join(str(nama or "").split())


def galat_nama(nama):
    """Pesan galat untuk nama yang SUDAH dirapikan, atau None bila sah."""
    if not nama:
        return "Nama faskes baru wajib diisi."
    if len(nama) < NAMA_MIN:
        return f"Nama faskes baru minimal {NAMA_MIN} karakter."
    if len(nama) > NAMA_MAKS:
        return f"Nama faskes baru maksimal {NAMA_MAKS} karakter."
    if any(unicodedata.category(c) in ("Cc", "Cf", "Co", "Cs") for c in nama):
        return "Nama faskes baru mengandung karakter yang tidak diizinkan."
    if not any(c.isalpha() for c in nama):
        return "Nama faskes baru harus mengandung huruf."
    return None


def galat_pilihan(jenis, formulir):
    """{nama field: pesan} untuk jenis faskes dan jenis formulir yang dipilih."""
    galat = {}
    if not jenis:
        galat["jenis_faskes_baru"] = "Pilih jenis faskes."
    elif jenis not in LABEL_JENIS:
        galat["jenis_faskes_baru"] = "Jenis faskes tidak valid."
    if not formulir:
        galat["formulir_faskes_baru"] = "Pilih jenis formulir kredensial."
    elif formulir not in LABEL_FORMULIR:
        galat["formulir_faskes_baru"] = "Jenis formulir tidak valid."
    elif not formulir_tersedia(formulir):
        galat["formulir_faskes_baru"] = f"{LABEL_FORMULIR[formulir]} belum tersedia saat ini."
    return galat


def kombinasi_tidak_lazim(jenis, formulir):
    return REKOMENDASI.get(jenis) != formulir


def pesan_kombinasi(jenis, formulir):
    return (
        f"Kombinasi tidak lazim: jenis {LABEL_JENIS[jenis]} biasanya memakai {LABEL_FORMULIR[REKOMENDASI[jenis]]}, "
        f"tetapi yang dipilih {LABEL_FORMULIR[formulir]}."
    )


def kode_sementara():
    """Kode internal sementara, bukan kode faskes resmi (awalan dicadangkan, lihat apps.faskes.models)."""
    return f"{AWALAN_KODE_FASKES_BARU}{secrets.token_hex(4).upper()}"


def kunci_nama(nama):
    """Nama tanpa beda huruf besar/kecil, aksen, tanda baca, dan spasi (untuk membandingkan)."""
    return " ".join(routing_nama.kata_nama(nama))


def _inti(nama):
    return " ".join(sorted(k for k in routing_nama.kata_nama(nama) if k not in _KATA_UMUM))


def mirip(a, b):
    """Nama sama setelah normalisasi, inti nama sama (berbeda kata jenis saja), atau sangat mirip (salah ketik)."""
    ka, kb = kunci_nama(a), kunci_nama(b)
    if ka == kb:
        return True
    ia, ib = _inti(a), _inti(b)
    if ia and ia == ib:
        return True
    if SequenceMatcher(None, ka, kb).ratio() >= AMBANG_MIRIP:
        return True
    return len(ia) >= 5 and len(ib) >= 5 and SequenceMatcher(None, ia, ib).ratio() >= AMBANG_MIRIP


def faskes_mirip(nama, *, wilayah, kecuali_pk=None, batas=BATAS_MIRIP):
    """Faskes (master aktif + faskes baru) pada Kanwil yang sama yang namanya mirip. Hanya untuk peringatan."""
    daftar = Faskes.objects.filter(wilayah=wilayah, kantor__isnull=False).select_related("kantor")
    if kecuali_pk:
        daftar = daftar.exclude(pk=kecuali_pk)
    kunci = kunci_nama(nama)
    hasil = [f for f in daftar.only("pk", "nama_faskes", "kode_faskes", "sumber", "kantor__nama") if mirip(nama, f.nama_faskes)]
    hasil.sort(key=lambda f: (kunci_nama(f.nama_faskes) != kunci, f.nama_faskes, f.pk))  # nama sama persis lebih dulu
    return hasil[:batas]


def pesan_mirip(faskes):
    kantor = faskes.kantor.nama if faskes.kantor_id else "-"
    if faskes.is_faskes_baru:
        return (
            f"Kemungkinan duplikat: nama mirip dengan faskes baru yang sudah dicatat “{faskes.nama_faskes}” "
            f"(kode {faskes.kode_faskes}, {kantor}, belum diverifikasi)."
        )
    return (
        f"Kemungkinan duplikat: nama mirip dengan faskes di daftar “{faskes.nama_faskes}” (kode {faskes.kode_faskes}, "
        f"{kantor}). Bila faskes yang sama, pilih faskes tersebut dari daftar."
    )


def entri_untuk(kantor, nama):
    """Entri faskes baru pada Kantor Cabang ini dengan nama sama (tanpa beda huruf besar/kecil), atau None. Baca saja.

    Kuncinya sama dengan constraint `faskes_baru_kantor_nama_unik` (kantor + Lower(nama)), dihitung di database.
    """
    return (
        Faskes.objects.faskes_baru()
        .filter(kantor=kantor)
        .annotate(_nama=Lower("nama_faskes"))
        .filter(_nama=Lower(Value(nama)))
        .order_by("pk")
        .first()
    )


def kode_konfirmasi(*, kantor_id, nama, jenis, formulir, mirip_pk):
    """Penanda isi peringatan yang dikonfirmasi: berubah bila nama/jenis/formulir/kantor atau daftar faskes mirip berubah,
    sehingga konfirmasi lama tidak berlaku untuk peringatan yang belum dilihat."""
    teks = "|".join([str(kantor_id), kunci_nama(nama), jenis, formulir, ",".join(str(pk) for pk in sorted(mirip_pk))])
    return hashlib.sha256(teks.encode()).hexdigest()[:20]
