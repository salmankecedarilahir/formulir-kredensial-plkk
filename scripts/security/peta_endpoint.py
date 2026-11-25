"""Peta SELURUH endpoint Django + matriks akses nyata per identitas (bukti untuk docs/SECURITY-AUDIT.md bagian Peta Endpoint).

    python scripts/security/peta_endpoint.py > docs/security/peta-endpoint.md

Berjalan di database test sementara (data SINTETIS), memakai Django test client (tanpa jaringan). Untuk setiap pola URL di URLconf
(GET; rute POST-saja menghasilkan 405 yang tetap dicatat) diukur kode status untuk identitas:
  ON-anon   pemeliharaan ON, anonim              ON-adm   pemeliharaan ON, plkkmonitor (sesi sah)
  OFF-anon  pemeliharaan OFF, tanpa cookie       OFF-own  pemeliharaan OFF, browser pemilik objek
  OFF-lain  pemeliharaan OFF, browser lain       RBAC-KC  SSO + RBAC, akun KC kantor objek
  RBAC-lain SSO + RBAC, akun KC kantor lain      RBAC-0   SSO + RBAC, akun login tanpa penugasan
"""

import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
os.environ.setdefault("OCR_DINONAKTIFKAN", "1")

import django  # noqa: E402

django.setup()

from django.contrib.auth import get_user_model  # noqa: E402
from django.contrib.auth.models import Permission  # noqa: E402
from django.test import Client, override_settings  # noqa: E402
from django.test.utils import setup_databases, setup_test_environment, teardown_databases  # noqa: E402
from django.urls import URLResolver, get_resolver  # noqa: E402

KEBUTUHAN = {
    "kredensial": "Pengajuan RS/Pratama: per browser (cookie plkk_pemilik) / SSO + RBAC KC", "pratama": "Pengajuan Pratama (sama)",
    "documents": "Dokumen privat pengajuan (sama)", "sdm": "SDM pengajuan (sama)", "sarpras": "Sarpras pengajuan (sama)",
    "aspek_lainnya": "Aspek lain pengajuan (sama)", "export_pdf": "Export/PDF bertanda tangan (sama)",
    "plkb": "PLKB: per browser / SSO + RBAC", "faskes": "API pemilih (publik saat OFF) / klasifikasi: SSO + izin eksplisit",
    "monitoring": "Login Monitoring + izin eksplisit (akses/ekspor/kelola_draft)", "accounts": "Login Google (hanya AUTH_WAJIB)",
    "pemeliharaan": "Publik (hanya saat pemeliharaan)", "": "Publik (health check)",
}
SAMPEL = {}


def rute():
    hasil = []

    def jalan(pola, awalan, ns):
        for p in pola:
            if isinstance(p, URLResolver):
                jalan(p.url_patterns, awalan + str(p.pattern), ns + [p.namespace] if p.namespace else ns)
            else:
                hasil.append((":".join(ns + [p.name or "?"]), awalan + str(p.pattern), ns[0] if ns else ""))

    jalan(get_resolver().url_patterns, "", [])
    return hasil


def isi(route):
    def ganti(m):
        tipe, nama = m.group(1), m.group(2)
        if nama == "pk":
            return SAMPEL["plkb"] if tipe == "uuid" else str(SAMPEL["k"])
        return {"dok": str(SAMPEL["dok"]), "versi": "1", "revisi": "1", "kandidat": "1", "wilayah_id": str(SAMPEL["w"]),
                "kantor_id": str(SAMPEL["kantor"]), "sumber": "KREDENSIAL", "objek_id": str(SAMPEL["k"]),
                "jenis": "sip"}.get(nama, "1")

    return "/" + re.sub(r"<(?:(\w+):)?(\w+)>", ganti, route)


def main():
    setup_test_environment()
    lama = setup_databases(verbosity=0, interactive=False)
    try:
        from apps.accounts.models import PenugasanAkses
        from apps.documents.models import Dokumen
        from apps.faskes.models import Faskes, KantorCabang, Wilayah
        from apps.kredensial import pemilik
        from apps.kredensial.models import Kredensial
        from apps.plkb.models import KredensialPLKB

        w = Wilayah.objects.create(nama="KANWIL SINTETIS")
        k1, k2 = KantorCabang.objects.create(wilayah=w, nama="KC 1"), KantorCabang.objects.create(wilayah=w, nama="KC 2")
        f = Faskes.objects.create(wilayah=w, kantor=k1, kode_faskes="UJI-1", nama_faskes="RS Sintetis")
        tok, lain = "A" * 43, "B" * 43
        k = Kredensial.objects.create(faskes=f, periode=2027, pemilik_browser=pemilik.hash_token(tok))
        dok = Dokumen.objects.create(kredensial=k, jenis="SIP", file="legalitas/" + "c" * 32 + ".pdf", nama_file_asli="x.pdf",
                                     tipe_file="PDF", ukuran_byte=1, sha256="0" * 64)
        p = KredensialPLKB.objects.create(wilayah=w, kantor=k1, nama="PLKB Sintetis", periode=2027, pemilik_browser=pemilik.hash_token(tok))
        SAMPEL.update(k=k.pk, dok=dok.pk, plkb=str(p.pk), w=w.pk, kantor=k1.pk)
        User = get_user_model()
        adm = User.objects.create_user("plkkmonitor", password="Uji-Peta-Sintetis-91!")
        for c in ("akses_monitoring", "ekspor_nasional", "kelola_draft"):
            adm.user_permissions.add(Permission.objects.get(content_type__app_label="monitoring", codename=c))
        kc, kc_lain, nol = (User.objects.create_user(u) for u in ("kc1@contoh.invalid", "kc2@contoh.invalid", "nol@contoh.invalid"))
        PenugasanAkses.objects.create(user=kc, peran="KC", wilayah=w, kantor=k1)
        PenugasanAkses.objects.create(user=kc_lain, peran="KC", wilayah=w, kantor=k2)

        def klien(cookie=None, user=None):
            c = Client(raise_request_exception=False)
            if cookie:
                c.cookies[pemilik.NAMA_COOKIE] = cookie
            if user:
                c.force_login(user)
            return c

        def admin_sah():
            c = klien()
            c.post("/pemeliharaan/masuk/", {"username": "plkkmonitor", "password": "Uji-Peta-Sintetis-91!"})
            return c

        dasar = dict(KREDENSIAL_PER_BROWSER_AKTIF=True, PLKB_AKTIF=True, FORMULIR_PRATAMA_AKTIF=True, MONITORING_EKSPOR_AKTIF=True,
                     FASKES_BARU_AKTIF=True, DEBUG=False, PLKK_TERTUTUP_TANPA_LOGIN=False)
        profil = [
            ("ON-anon", dict(dasar, PLKK_MAINTENANCE_MODE=True, AUTH_WAJIB=False), lambda: klien()),
            ("ON-adm", dict(dasar, PLKK_MAINTENANCE_MODE=True, AUTH_WAJIB=False), admin_sah),
            ("OFF-anon", dict(dasar, PLKK_MAINTENANCE_MODE=False, AUTH_WAJIB=False), lambda: klien()),
            ("OFF-own", dict(dasar, PLKK_MAINTENANCE_MODE=False, AUTH_WAJIB=False), lambda: klien(tok)),
            ("OFF-lain", dict(dasar, PLKK_MAINTENANCE_MODE=False, AUTH_WAJIB=False), lambda: klien(lain)),
            ("RBAC-KC", dict(dasar, PLKK_MAINTENANCE_MODE=False, AUTH_WAJIB=True, RBAC_CABANG_AKTIF=True), lambda: klien(user=kc)),
            ("RBAC-lain", dict(dasar, PLKK_MAINTENANCE_MODE=False, AUTH_WAJIB=True, RBAC_CABANG_AKTIF=True), lambda: klien(user=kc_lain)),
            ("RBAC-0", dict(dasar, PLKK_MAINTENANCE_MODE=False, AUTH_WAJIB=True, RBAC_CABANG_AKTIF=True), lambda: klien(user=nol)),
        ]
        daftar = rute()
        hasil = {nama: {} for nama, _, _ in daftar}
        for label, flags, buat in profil:
            with override_settings(**flags):
                c = buat()
                for nama, route, _ in daftar:
                    hasil[nama][label] = c.get(isi(route)).status_code
        print("| # | Rute (pola URL) | Nama | Kebutuhan autentikasi / izin | " + " | ".join(p[0] for p in profil) + " |")
        print("|---|---|---|---|" + "---|" * len(profil))
        for i, (nama, route, ns) in enumerate(daftar, 1):
            print(f"| {i} | `/{route}` | `{nama}` | {KEBUTUHAN.get(ns, '?')} | " + " | ".join(str(hasil[nama][p[0]]) for p in profil) + " |")
        print(f"\nTotal pola URL: {len(daftar)}. Kode: 200 OK, 302 alih ke login/halaman lain, 403 ditolak izin, 404 tidak ditemukan/"
              "bukan milik, 405 metode GET tidak diizinkan (rute POST-saja), 503 pemeliharaan.")
    finally:
        teardown_databases(lama, verbosity=0)


if __name__ == "__main__":
    main()
