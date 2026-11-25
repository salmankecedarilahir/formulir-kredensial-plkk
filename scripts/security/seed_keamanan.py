"""Isi database uji keamanan lokal dengan data SINTETIS lalu tulis ringkasan (ID, token cookie, sandi acak) ke berkas JSON.

    python scripts/security/seed_keamanan.py <berkas_keluaran.json>

Dijalankan oleh jalankan_postman.py dengan DJANGO_SETTINGS_MODULE=postman_settings (database & MEDIA_ROOT sementara). Semua nama,
akun, sandi, dan dokumen fiktif; sandi dibangkitkan acak setiap run dan TIDAK pernah ditulis ke repository.
"""

import json
import secrets
import sys
import time

import django

django.setup()

from django.contrib.auth import get_user_model  # noqa: E402
from django.contrib.auth.models import Permission  # noqa: E402
from django.contrib.sessions.backends.db import SessionStore  # noqa: E402
from django.core.files.base import ContentFile  # noqa: E402

from apps.documents.models import Dokumen, JenisDokumen  # noqa: E402
from apps.documents.storage import nama_file_internal, penyimpanan_dokumen  # noqa: E402
from apps.faskes.models import Faskes, KantorCabang, Wilayah  # noqa: E402
from apps.kredensial import pemilik  # noqa: E402
from apps.kredensial.models import Kredensial  # noqa: E402
from apps.plkb.models import KredensialPLKB  # noqa: E402


def pdf():
    import io

    from pypdf import PdfWriter

    w = PdfWriter()
    w.add_blank_page(width=200, height=200)
    b = io.BytesIO()
    w.write(b)
    return b.getvalue()


def dokumen(kredensial, nama):
    data = pdf()
    import hashlib

    nama_simpan = penyimpanan_dokumen().save(nama_file_internal("legalitas", "pdf"), ContentFile(data))
    return Dokumen.objects.create(kredensial=kredensial, jenis=JenisDokumen.SIP, file=nama_simpan, nama_file_asli=nama,
                                  tipe_file="PDF", ukuran_byte=len(data), sha256=hashlib.sha256(data).hexdigest())


def akun(username, *izin, superuser=False):
    sandi = "Uji-" + secrets.token_urlsafe(18)
    User = get_user_model()
    if superuser:
        user = User.objects.create_superuser(username=username, password=sandi)
    else:
        user = User.objects.create_user(username=username, password=sandi)
    for kode in izin:
        user.user_permissions.add(Permission.objects.get(content_type__app_label="monitoring", codename=kode))
    return user, sandi


def main(keluaran):
    w_a, w_b = Wilayah.objects.create(nama="KANWIL SINTETIS A"), Wilayah.objects.create(nama="KANWIL SINTETIS B")
    k_a1 = KantorCabang.objects.create(wilayah=w_a, nama="KC SINTETIS A1")
    k_a2 = KantorCabang.objects.create(wilayah=w_a, nama="KC SINTETIS A2")
    k_b1 = KantorCabang.objects.create(wilayah=w_b, nama="KC SINTETIS B1")
    f_a1 = Faskes.objects.create(wilayah=w_a, kantor=k_a1, kode_faskes="UJI-A1", nama_faskes="RS Sintetis A1")
    f_a2 = Faskes.objects.create(wilayah=w_a, kantor=k_a2, kode_faskes="UJI-A2", nama_faskes="RS Sintetis A2")
    Faskes.objects.create(wilayah=w_b, kantor=k_b1, kode_faskes="UJI-B1", nama_faskes="Klinik Sintetis B1")
    token_a, token_b = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    k_a = Kredensial.objects.create(faskes=f_a1, periode=2027, pemilik_browser=pemilik.hash_token(token_a))
    k_b = Kredensial.objects.create(faskes=f_a2, periode=2027, pemilik_browser=pemilik.hash_token(token_b))
    k_tanpa = Kredensial.objects.create(faskes=f_a2, periode=2027, versi=2)  # kredensial lama tanpa pemilik
    dok_a, dok_b = dokumen(k_a, "sip-a.pdf"), dokumen(k_b, "sip-b.pdf")
    plkb_a = KredensialPLKB.objects.create(wilayah=w_a, kantor=k_a1, nama="PLKB Sintetis A", periode=2027,
                                           pemilik_browser=pemilik.hash_token(token_a))
    plkb_b = KredensialPLKB.objects.create(wilayah=w_b, kantor=k_b1, nama="PLKB Sintetis B", periode=2027,
                                           pemilik_browser=pemilik.hash_token(token_b))
    admin, sandi_admin = akun("plkkmonitor", "akses_monitoring", "kelola_draft", "ekspor_nasional")
    _, sandi_pemantau = akun("pemantau-uji", "akses_monitoring")
    _, sandi_super = akun("superadmin-uji", superuser=True)
    _, sandi_korban = akun("korban-uji", "akses_monitoring")
    # Sesi plkkmonitor yang sudah lewat batas diam (uji sesi kedaluwarsa tanpa menunggu 30 menit).
    lama = SessionStore()
    lama.update({"_auth_user_id": str(admin.pk), "_auth_user_backend": "django.contrib.auth.backends.ModelBackend",
                 "_auth_user_hash": admin.get_session_auth_hash(), "monitoring_masuk_pada": time.time() - 7200,
                 "monitoring_aktivitas_terakhir": time.time() - 7200})
    lama.create()
    data = {
        "kA": k_a.pk, "kB": k_b.pk, "kTanpaPemilik": k_tanpa.pk, "dokA": dok_a.pk, "dokB": dok_b.pk,
        "plkbA": str(plkb_a.pk), "plkbB": str(plkb_b.pk), "wilayahA": w_a.pk, "kantorA1": k_a1.pk, "kantorA2": k_a2.pk,
        "faskesA1": f_a1.pk, "faskesA2": f_a2.pk,
        "tokenA": token_a, "tokenB": token_b,
        "adminUser": "plkkmonitor", "adminPass": sandi_admin, "pemantauUser": "pemantau-uji", "pemantauPass": sandi_pemantau,
        "superUser": "superadmin-uji", "superPass": sandi_super, "korbanUser": "korban-uji", "korbanPass": sandi_korban,
        "sesiKedaluwarsa": lama.session_key,
    }
    with open(keluaran, "w", encoding="utf-8") as f:
        json.dump(data, f)


if __name__ == "__main__":
    main(sys.argv[1])
