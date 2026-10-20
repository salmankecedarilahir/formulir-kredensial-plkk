"""Konflik konkurensi PostgreSQL: deadlock / serialization failure menjadi respons terkendali, bukan HTTP 500.

Hanya SQLSTATE 40P01 (deadlock_detected) dan 40001 (serialization_failure) yang dianggap konflik konkurensi. Pada
keduanya PostgreSQL sudah membatalkan transaksi yang kalah (blok `transaction.atomic` ikut rollback dan file yang
terlanjur ditulis dibersihkan oleh service masing-masing), sehingga pengguna cukup mengulang. Tidak ada retry otomatis.
Galat database lain (tanpa SQLSTATE tersebut) TIDAK diklasifikasikan di sini dan tetap menjadi galat nyata.

Contoh pemicu: hapus kredensial memegang kunci baris kredensial lalu menunggu baris anak (mis. AspekSarpras) yang
sedang dikunci edit/upload, sedangkan edit/upload saat COMMIT memeriksa FK (DEFERRABLE) ke baris kredensial itu.
"""

import logging

from django.db import DatabaseError
from django.shortcuts import render

logger = logging.getLogger(__name__)

SQLSTATE_KONFLIK = frozenset({"40P01", "40001"})
PESAN_KONFLIK = "Data sedang diproses atau diubah oleh permintaan lain. Silakan coba lagi."


def sqlstate(exc):
    """SQLSTATE galat driver PostgreSQL (psycopg 3: atribut `sqlstate`) di balik DatabaseError Django, atau None."""
    for galat in (exc, getattr(exc, "__cause__", None)):
        kode = getattr(galat, "sqlstate", None)
        if kode:
            return kode
    return None


def konflik_konkurensi(exc):
    return isinstance(exc, DatabaseError) and sqlstate(exc) in SQLSTATE_KONFLIK


class KonflikKonkurensiMiddleware:
    """Galat konflik konkurensi yang lolos dari view -> HTTP 409 dengan pesan jelas (galat lain tidak disentuh)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_exception(self, request, exception):
        if not konflik_konkurensi(exception):
            return None
        # Tidak disembunyikan: tercatat dengan SQLSTATE dan rute (tanpa data isian).
        logger.warning(
            "Konflik konkurensi database (SQLSTATE %s) pada %s %s; transaksi dibatalkan, pengguna diminta mengulang.",
            sqlstate(exception), request.method, getattr(request.resolver_match, "view_name", request.path),
        )
        return render(request, "409.html", {"pesan": PESAN_KONFLIK}, status=409)
