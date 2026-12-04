"""Salin dokumen dari Vercel Blob (private) ke folder filesystem VPS dan verifikasi integritasnya (SHA-256).

    # 1) Dry-run: hanya daftar dan hitung (tanpa mengunduh isi, tanpa menulis apa pun); berguna untuk menghitung kebutuhan disk.
    BLOB_READ_WRITE_TOKEN=... python manage.py salin_blob_ke_filesystem --tujuan /var/lib/plkk/storage --dry-run --izinkan-baca-blob
    # 2) Salin + verifikasi + manifest (JSON Lines, mode 0600, tidak boleh menimpa manifest lama):
    BLOB_READ_WRITE_TOKEN=... python manage.py salin_blob_ke_filesystem --tujuan /var/lib/plkk/storage \
        --manifest /var/backups/plkk/blob-manifest-AAAAMMDD.jsonl --izinkan-baca-blob
    # 3) Verifikasi ulang kapan saja (tanpa Blob, tanpa token): rujukan database + manifest vs isi folder:
    python manage.py salin_blob_ke_filesystem --mode verifikasi --tujuan /var/lib/plkk/storage --manifest <manifest>

Terhadap Blob perintah ini HANYA MEMBACA (list/head/get); terhadap database hanya SELECT. Tidak pernah menimpa berkas tujuan
yang berbeda isinya dan tidak menghapus apa pun. JANGAN dijalankan terhadap Production tanpa persetujuan terpisah; prosedur
lengkap dan urutannya ada di docs/MIGRASI-DATA-VPS.md. Token diberikan lewat environment shell yang sama, bukan file .env.
"""

import os
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from apps.documents import migrasi_blob as mb

MAKS_BARIS_MASALAH = 40


def buat_klien_blob():
    """Klien Vercel Blob (SDK membaca BLOB_READ_WRITE_TOKEN dari environment). Test mengganti fungsi ini dengan klien palsu."""
    if not os.environ.get("BLOB_READ_WRITE_TOKEN"):
        raise CommandError("BLOB_READ_WRITE_TOKEN tidak ada di environment shell ini (nilai tidak pernah dicetak).")
    from vercel.blob import BlobClient  # impor malas: SDK hanya dibutuhkan untuk perintah ini

    return BlobClient()


class Command(BaseCommand):
    help = "Salin dokumen Vercel Blob ke filesystem (hanya-baca terhadap Blob) dan verifikasi SHA-256 terhadap database."

    def add_arguments(self, parser):
        parser.add_argument("--mode", choices=["salin", "verifikasi"], default="salin")
        parser.add_argument("--tujuan", required=True, help="Folder dokumen VPS (path absolut; sama dengan DJANGO_MEDIA_ROOT).")
        parser.add_argument("--manifest", help="salin: berkas manifest BARU (tidak boleh sudah ada). verifikasi: manifest yang dibaca.")
        parser.add_argument("--prefiks", action="append", help="Batasi daftar Blob ke awalan ini (boleh berulang), mis. legalitas/")
        parser.add_argument("--batas", type=int, help="Proses hanya N berkas pertama (untuk uji coba kecil).")
        parser.add_argument("--dry-run", action="store_true", help="Hanya daftar dan hitung; tidak mengunduh isi dan tidak menulis.")
        parser.add_argument(
            "--izinkan-baca-blob", action="store_true",
            help="Pernyataan eksplisit bahwa Anda menyetujui membaca Vercel Blob (wajib untuk mode salin).",
        )

    def handle(self, *args, **opsi):
        tujuan = Path(opsi["tujuan"])
        if not tujuan.is_absolute():
            raise CommandError("--tujuan harus path absolut.")
        if opsi["mode"] == "verifikasi":
            return self._verifikasi(tujuan, opsi)
        return self._salin(tujuan, opsi)

    # ------------------------------------------------------------------ salin

    def _salin(self, tujuan, opsi):
        if not opsi["izinkan_baca_blob"]:
            raise CommandError("Mode salin membaca Vercel Blob. Tambahkan --izinkan-baca-blob bila itu memang disetujui.")
        manifest = Path(opsi["manifest"]) if opsi["manifest"] else None
        if not opsi["dry_run"]:
            if manifest is None:
                raise CommandError("--manifest wajib untuk mode salin (kecuali --dry-run).")
            if manifest.exists():
                raise CommandError("Manifest sudah ada dan tidak akan ditimpa; pilih nama baru.")
            if not manifest.parent.is_dir():
                raise CommandError("Folder manifest tidak ada.")
            if manifest.resolve().is_relative_to(tujuan.resolve()):
                raise CommandError("Manifest tidak boleh berada di dalam folder tujuan.")

        host = str(connection.settings_dict.get("HOST", "")).lower()
        host_lokal = host in {"", "localhost", "127.0.0.1", "::1"} or host.startswith("/")
        self.stdout.write(f"Database: {connection.vendor} ({'host lokal' if host_lokal else 'HOST JAUH'}); hanya SELECT.")
        rujukan = mb.rujukan_db()
        self.stdout.write(f"Rujukan database: {sum(len(v) for v in rujukan.values())} baris -> {len(rujukan)} berkas unik.")

        with buat_klien_blob() as klien:
            ringkasan = mb.salin_semua(
                klien, tujuan, rujukan, prefiks=opsi["prefiks"], batas=opsi["batas"], dry_run=opsi["dry_run"],
                laporkan=lambda h: None if h.baik() else self.stderr.write(f"  ! {h.status}: {h.pathname} {h.catatan}"),
            )
        if not opsi["dry_run"]:
            mb.tulis_manifest(manifest, ringkasan)
        return self._laporan(ringkasan, tujuan, dry_run=opsi["dry_run"], manifest=manifest)

    # -------------------------------------------------------------- verifikasi

    def _verifikasi(self, tujuan, opsi):
        manifest = mb.baca_manifest(Path(opsi["manifest"])) if opsi["manifest"] else None
        rujukan = mb.rujukan_db()
        self.stdout.write(f"Rujukan database: {sum(len(v) for v in rujukan.values())} baris -> {len(rujukan)} berkas unik.")
        ringkasan = mb.verifikasi_tujuan(tujuan, rujukan, manifest)
        return self._laporan(ringkasan, tujuan, dry_run=False, manifest=None, verifikasi=True)

    # ----------------------------------------------------------------- laporan

    def _laporan(self, ringkasan, tujuan, *, dry_run, manifest, verifikasi=False):
        self.stdout.write("")
        self.stdout.write("RINGKASAN" + (" (DRY-RUN: tidak ada yang diunduh atau ditulis)" if dry_run else ""))
        for status, jumlah in sorted(ringkasan.hitung().items()):
            self.stdout.write(f"  {status}: {jumlah}")
        total = sum(h.ukuran or 0 for h in ringkasan.hasil)
        self.stdout.write(f"  total ukuran terlihat: {total} byte ({total / 1024 / 1024:.1f} MiB)")
        if ringkasan.yatim:
            self.stdout.write(f"  catatan: {len(ringkasan.yatim)} berkas ada di Blob tanpa rujukan database (disalin; periksa manual).")
        if manifest and not dry_run and not verifikasi:
            self.stdout.write(f"  manifest: {manifest}")
        if Path(tujuan).resolve() != Path(settings.MEDIA_ROOT).resolve():
            self.stdout.write("  PERINGATAN: --tujuan berbeda dari settings.MEDIA_ROOT; aplikasi tidak akan menemukan berkas ini.")
        masalah = ringkasan.masalah
        if masalah:
            for h in masalah[:MAKS_BARIS_MASALAH]:
                self.stderr.write(f"  MASALAH {h.status}: {h.pathname} {h.catatan}")
            raise CommandError(f"{len(masalah)} berkas bermasalah; migrasi BELUM boleh dianggap lengkap.")
        self.stdout.write(self.style.SUCCESS("Selesai tanpa masalah."))
