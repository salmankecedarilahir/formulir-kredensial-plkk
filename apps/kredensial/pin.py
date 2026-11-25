"""Verifikasi PIN hapus draft (mode tanpa login, AUTH_WAJIB=False) + rate limiting lintas instance.

PIN 10 digit milik pemilik aplikasi HANYA dibaca dari environment `HAPUS_DRAFT_SECRET` (settings); tidak ada nilai
default, dan nilainya tidak pernah ditulis ke log, respons, session, cookie, maupun database. Perbandingan memakai
`hmac.compare_digest` (waktu konstan) terhadap string ASCII 10 digit (angka nol di depan tetap berarti).

Rate limiting memakai tabel `PercobaanPinHapus` (penyimpanan bersama, cocok untuk serverless):
- setiap POST hapus mode PIN DICATAT DULU sebagai percobaan (commit), BARU dihitung -> permintaan paralel ikut
  terhitung, sehingga batas tidak bisa dilewati dengan membanjiri request bersamaan;
- batas per klien (HMAC alamat klien) dan batas GLOBAL (semua klien) per jendela waktu; batas global membuat
  menebak PIN lewat banyak alamat IP tetap tidak praktis (10^10 kemungkinan);
- percobaan yang berhasil dihapus dari hitungan; yang gagal tetap sampai jendela berakhir.
Galat penyimpanan rate limit (mis. tabel belum di-migrate) -> gagal TERTUTUP: penghapusan ditolak.
"""

import hashlib
import hmac
import logging
import re
from dataclasses import dataclass
from datetime import timedelta

from django.conf import settings
from django.db import DatabaseError
from django.utils import timezone

from .models import PercobaanPinHapus

logger = logging.getLogger(__name__)

POLA_PIN = re.compile(r"[0-9]{10}")  # ASCII saja (bukan \d: digit Unicode lain tidak diterima)
JENDELA = timedelta(minutes=15)
MAKS_PERCOBAAN_KLIEN = 5
MAKS_PERCOBAAN_GLOBAL = 20
SIMPAN_JEJAK = timedelta(days=1)

PESAN_FORMAT = "PIN harus tepat 10 digit angka."
PESAN_SALAH = "PIN salah. Draft tidak dihapus."
PESAN_TERLALU_BANYAK = "Terlalu banyak percobaan PIN. Draft tidak dihapus; coba lagi setelah 15 menit."
PESAN_TIDAK_SIAP = "Fitur hapus belum dapat dipakai karena konfigurasi server belum lengkap. Draft tidak dihapus."


def format_valid(nilai):
    return isinstance(nilai, str) and POLA_PIN.fullmatch(nilai) is not None


def pin_terkonfigurasi():
    """HAPUS_DRAFT_SECRET ada dan tepat 10 digit angka (tanpa fallback)."""
    return format_valid(getattr(settings, "HAPUS_DRAFT_SECRET", "") or "")


def cocok(pin):
    """PIN sama dengan HAPUS_DRAFT_SECRET (waktu konstan). False bila format salah atau secret tidak valid."""
    if not (pin_terkonfigurasi() and format_valid(pin)):
        return False
    return hmac.compare_digest(pin.encode("ascii"), settings.HAPUS_DRAFT_SECRET.encode("ascii"))


PROXY_LOKAL = {"", "127.0.0.1", "::1"}  # REMOTE_ADDR kosong = unix socket (Gunicorn di belakang Nginx)


def alamat_klien(request):
    """Alamat klien untuk pembatas percobaan (PIN hapus, login Monitoring/pemeliharaan).

    settings.IP_KLIEN_HEADER kosong (Vercel, default): header `x-real-ip` (ditimpa edge Vercel), lalu entri pertama
    X-Forwarded-For, lalu REMOTE_ADDR. Berisi nama header (VPS: X-Real-IP): hanya header itu yang dibaca, dan hanya bila sambungan
    datang dari proxy lokal (unix socket/loopback); X-Forwarded-For dari klien TIDAK pernah dipakai. `REMOTE_ADDR`: header tidak
    pernah dibaca. Sama dengan branch feat/vps-deploy-prep agar kedua jalur rilis kompatibel.
    """
    sumber = (getattr(settings, "IP_KLIEN_HEADER", "") or "").strip()
    remote = request.META.get("REMOTE_ADDR", "")
    if not sumber:
        alamat = request.headers.get("x-real-ip") or request.headers.get("x-forwarded-for", "").split(",")[0]
    elif sumber.upper() == "REMOTE_ADDR" or remote not in PROXY_LOKAL:
        alamat = ""  # tanpa proxy tepercaya: pakai alamat sambungan apa adanya, jangan percaya header
    else:
        alamat = request.headers.get(sumber, "")
    return alamat.strip() or remote or "tidak-diketahui"


def kunci_klien(request):
    """HMAC-SHA256 alamat klien (alamat mentah tidak disimpan)."""
    return hmac.new(settings.SECRET_KEY.encode(), alamat_klien(request).encode(), hashlib.sha256).hexdigest()


def kunci_akun(username):
    """HMAC-SHA256 username (dinormalisasi) untuk pembatas per akun. Ruang kunci berbeda dari kunci_klien (awalan 'akun|'),
    sehingga dapat disimpan di tabel percobaan yang sama tanpa bertabrakan; username mentah tidak disimpan."""
    nilai = "akun|" + (username or "").strip().casefold()
    return hmac.new(settings.SECRET_KEY.encode(), nilai.encode("utf-8"), hashlib.sha256).hexdigest()


def sidik_agen(request):
    """Sidik pendek User-Agent (SHA-256 16 hex) untuk jejak audit; teks User-Agent tidak disimpan."""
    return hashlib.sha256(request.headers.get("user-agent", "")[:512].encode("utf-8", "replace")).hexdigest()[:16]


@dataclass(frozen=True)
class HasilPin:
    ok: bool
    status: int = 200
    pesan: str = ""
    kunci: str = ""


def verifikasi(request, pin, *, kredensial_id):
    """Catat percobaan -> tolak bila melebihi batas -> periksa format & PIN. Tidak pernah mencatat PIN."""
    kunci = kunci_klien(request)
    jejak = kunci[:12]
    sekarang = timezone.now()
    try:
        percobaan = PercobaanPinHapus.objects.create(waktu=sekarang, kunci=kunci)
        PercobaanPinHapus.objects.filter(waktu__lt=sekarang - SIMPAN_JEJAK).delete()
        sejak = sekarang - JENDELA
        jumlah_klien = PercobaanPinHapus.objects.filter(kunci=kunci, waktu__gte=sejak).count()
        jumlah_global = PercobaanPinHapus.objects.filter(waktu__gte=sejak).count()
    except DatabaseError:
        logger.exception("Rate limit PIN hapus tidak tersedia (tabel percobaan belum siap?); penghapusan ditolak.")
        return HasilPin(False, 503, PESAN_TIDAK_SIAP, kunci)

    if jumlah_klien > MAKS_PERCOBAAN_KLIEN or jumlah_global > MAKS_PERCOBAAN_GLOBAL:
        logger.warning(
            "Percobaan PIN hapus kredensial %s ditolak rate limit (klien %s: %d, global: %d dalam %d menit).",
            kredensial_id, jejak, jumlah_klien, jumlah_global, JENDELA.seconds // 60,
        )
        return HasilPin(False, 429, PESAN_TERLALU_BANYAK, kunci)
    if not format_valid(pin):
        logger.warning("PIN hapus kredensial %s ditolak: format tidak valid (klien %s).", kredensial_id, jejak)
        return HasilPin(False, 400, PESAN_FORMAT, kunci)
    if not cocok(pin):
        logger.warning("PIN hapus kredensial %s salah (klien %s).", kredensial_id, jejak)
        return HasilPin(False, 403, PESAN_SALAH, kunci)

    PercobaanPinHapus.objects.filter(pk=percobaan.pk).delete()  # yang berhasil tidak menghabiskan kuota
    return HasilPin(True, 200, "", kunci)
