"""Seed data DEMO SINTETIS (idempotent) untuk deployment demo.

    python manage.py seed_demo [--username ADMIN] [--periode 2026]

Menyiapkan satu wilayah fiktif dan beberapa faskes fiktif ("RS Demo ..."), lalu tiga kredensial:

    A  DEMO-001  belum lengkap (identitas sebagian; DRAFT)
    B  DEMO-002  siap export (semua bagian lengkap, Review FINAL; belum ada export)
    C  DEMO-003  selesai: export v1 + PDF bertanda tangan simulasi, lalu satu revisi data (Aspek Lainnya),
                 export v2 + PDF bertanda tangan simulasi -> COMPLETED, dengan arsip dua versi

Seluruh data fiktif. Perintah ini TIDAK membaca data/raw/DKI JAKARTA.xlsx maupun dataset klaim apa pun, tidak
memakai nama rumah sakit nyata, dan tidak membutuhkan Tesseract (daftar dokter berupa PDF digital dengan text
layer). PDF "bertanda tangan" adalah simulasi yang bertuliskan jelas bukan tanda tangan manusia.

Idempotent: kredensial (faskes + periode) yang sudah ada dilewati, jadi menjalankan dua kali tidak membuat data
ganda. Tiap kredensial dibangun dalam satu transaksi database; file yang sudah terlanjur ditulis ke storage
saat kegagalan di tengah dapat tertinggal (hanya file, tanpa baris) dan aman diabaikan.
"""

import io
import os

from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.aspek_lainnya import katalog as katalog_lainnya
from apps.aspek_lainnya import services as lainnya_services
from apps.export_pdf import services as export_services
from apps.faskes.models import Faskes, ScopeRumahSakit, Wilayah
from apps.kredensial import legalitas
from apps.kredensial import services as kredensial_services
from apps.kredensial.models import ITEM_LEGALITAS, JawabanLegalitas, Kredensial
from apps.sarpras import katalog as katalog_sarpras
from apps.sarpras import services as sarpras_services
from apps.sdm import katalog as katalog_sdm
from apps.sdm import services as sdm_services
from apps.sdm.models import JawabanSDM

NAMA_WILAYAH = "DEMO (Data Fiktif)"
FASKES_DEMO = (
    ("DEMO-001", "RS Demo Alfa (Fiktif)"),
    ("DEMO-002", "RS Demo Beta (Fiktif)"),
    ("DEMO-003", "RS Demo Gamma (Fiktif)"),
    ("DEMO-004", "RS Demo Delta (Fiktif)"),
    ("DEMO-005", "RS Demo Epsilon (Fiktif)"),
)

DAFTAR_DOKTER_DEMO = (
    "DAFTAR DOKTER AKTIF RS DEMO (DATA FIKTIF)",
    "No  Nama Dokter  Keterangan",
    "1 dr. Demo Umum Satu",
    "2 dr. Demo Umum Dua",
    "3 dr. Demo Umum Tiga",
    "4 dr. Demo Penyakit Dalam, Sp.PD",
    "5 dr. Demo Mata, Sp.M",
)


def pdf_digital(baris):
    """PDF dengan text layer (reportlab); dibaca pypdf tanpa Tesseract."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=A4)
    c.setFont("Helvetica", 12)
    y = 800
    for teks in baris:
        c.drawString(50, y, teks)
        y -= 18
    c.save()
    return buffer.getvalue()


def pdf_simulasi_ttd(label):
    """4 halaman A4 bertuliskan simulasi: BUKAN hasil scan maupun tanda tangan manusia."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=A4)
    for halaman in range(1, 5):
        c.setFont("Helvetica-Bold", 16)
        c.drawString(60, 780, "SIMULASI DEMO - BUKAN TANDA TANGAN ASLI")
        c.setFont("Helvetica", 11)
        c.drawString(60, 755, f"{label} - halaman {halaman}/4 (dokumen fiktif untuk demo)")
        c.showPage()
    c.save()
    return buffer.getvalue()


def jawaban_maks(butir):
    """Jawaban dengan nilai pilihan tertinggi untuk tiap butir (katalog Sarpras / Aspek Lainnya)."""
    return {b.kode: max(b.pilihan, key=lambda p: p.nilai).kode for b in butir}


class Command(BaseCommand):
    help = "Seed data demo SINTETIS (tanpa Excel, tanpa data nyata, tanpa Tesseract). Idempotent."

    def add_arguments(self, parser):
        parser.add_argument("--username", default=os.environ.get("DEMO_ADMIN_USERNAME", ""), help="Admin pembuat data (default: DEMO_ADMIN_USERNAME).")
        parser.add_argument("--periode", type=int, default=None, help="Periode (tahun); default tahun berjalan.")

    def handle(self, *args, **options):
        username = (options["username"] or "").strip()
        if not username:
            raise CommandError("Admin belum ditentukan: set DEMO_ADMIN_USERNAME atau gunakan --username (jalankan ensure_demo_admin dahulu).")
        User = get_user_model()
        admin = User.objects.filter(**{User.USERNAME_FIELD: username, "is_staff": True}).first()
        if admin is None:
            raise CommandError(f"Admin '{username}' tidak ditemukan atau bukan staff. Jalankan ensure_demo_admin terlebih dahulu.")
        periode = options["periode"] or timezone.localdate().year

        wilayah, _ = Wilayah.objects.get_or_create(nama=NAMA_WILAYAH)
        faskes = {}
        for kode, nama in FASKES_DEMO:
            faskes[kode], _ = Faskes.objects.get_or_create(
                wilayah=wilayah, kode_faskes=kode, defaults={"nama_faskes": nama, "scope_rumah_sakit": ScopeRumahSakit.RUMAH_SAKIT}
            )

        rencana = (
            ("A", "DEMO-001", self._bangun_a),
            ("B", "DEMO-002", self._bangun_b),
            ("C", "DEMO-003", self._bangun_c),
        )
        for kode_rencana, kode_faskes, bangun in rencana:
            ada = Kredensial.objects.filter(faskes=faskes[kode_faskes], periode=periode).first()
            if ada is not None:
                self.stdout.write(f"[{kode_rencana}] {faskes[kode_faskes].nama_faskes} {periode}: sudah ada ({ada.get_status_display()}); dilewati.")
                continue
            try:
                with transaction.atomic():
                    kredensial = bangun(faskes[kode_faskes], periode, admin)
            except (ImproperlyConfigured, OSError) as exc:
                raise CommandError(f"[{kode_rencana}] gagal dibangun: {exc}") from exc
            self.stdout.write(self.style.SUCCESS(f"[{kode_rencana}] {kredensial.nama_faskes_snapshot} {periode}: dibuat ({kredensial.get_status_display()})."))

    # --- bahan bangunan ----------------------------------------------------------------------------------------
    def _identitas(self, kredensial, lengkap=True):
        plkk, pemilik = kredensial.identitas_plkk, kredensial.identitas_pemilik
        plkk.alamat = "Jl. Demo Fiktif No. 1, Kota Contoh"
        plkk.jenis = "RUMAH_SAKIT_UMUM"
        if lengkap:
            plkk.kode_pos = "00000"
            plkk.nomor_telepon = "(000) 555-0100"
            plkk.email = "demo@example.test"
            plkk.npwp = "00.000.000.0-000.000"
            plkk.status_kepemilikan = "SWASTA"
            plkk.nama_dokter_penanggung_jawab = "dr. Demo Penanggung Jawab"
            plkk.nomor_telepon_dokter_penanggung_jawab = "0800-0000-0001"
            pemilik.nama_pemilik_pimpinan = "Pimpinan Demo (Fiktif)"
            pemilik.nomor_telepon = "0800-0000-0002"
            pemilik.email = "pimpinan@example.test"
            pemilik.save()
        plkk.save()
        if lengkap:
            kredensial_services.tandai_identitas_selesai(kredensial)

    def _lengkapi(self, kredensial, admin):
        """Semua bagian lengkap (Review FINAL): identitas, legalitas (semua Tidak: sah tanpa dokumen), SDM, Sarpras, Lainnya."""
        self._identitas(kredensial, lengkap=True)
        legalitas.simpan_legalitas(kredensial, {nama: JawabanLegalitas.TIDAK for nama in ITEM_LEGALITAS}, oleh=admin, lengkap=True)

        berkas = SimpleUploadedFile("daftar-dokter-demo.pdf", pdf_digital(DAFTAR_DOKTER_DEMO), content_type="application/pdf")
        dokumen = sdm_services.upload_daftar_dokter(kredensial=kredensial, berkas=berkas, oleh=admin)
        hasil, kandidat = sdm_services.proses_daftar_dokter(dokumen, oleh=admin)
        if not kandidat:
            raise CommandError("Daftar dokter demo tidak terbaca (text layer PDF); seed dibatalkan.")
        tahap_1 = sdm_services.konfirmasi_tahap_1(kredensial, oleh=admin)
        sdm_services.konfirmasi_final(kredensial, tahap_1=tahap_1.pk, oleh=admin)
        sdm_services.simpan_aspek_sdm(kredensial, {nama: JawabanSDM.YA for nama in katalog_sdm.ITEM_MANUAL}, oleh=admin, lengkap=True)

        sarpras_services.simpan_aspek_sarpras(kredensial, jawaban_maks(katalog_sarpras.SEMUA_BUTIR), oleh=admin, lengkap=True)
        lainnya_services.simpan_aspek_lainnya(kredensial, jawaban_maks(katalog_lainnya.SEMUA_BUTIR), oleh=admin, lengkap=True)

    def _tanda_tangani(self, export, admin):
        berkas = SimpleUploadedFile(f"simulasi-ttd-v{export.versi}.pdf", pdf_simulasi_ttd(f"Export v{export.versi}"), content_type="application/pdf")
        return export_services.upload_pdf_bertanda_tangan(export, berkas, oleh=admin)

    # --- tiga kredensial demo --------------------------------------------------------------------------------
    def _bangun_a(self, faskes, periode, admin):
        kredensial = kredensial_services.buat_kredensial(faskes=faskes, periode=periode, dibuat_oleh=admin)
        self._identitas(kredensial, lengkap=False)
        return kredensial

    def _bangun_b(self, faskes, periode, admin):
        kredensial = kredensial_services.buat_kredensial(faskes=faskes, periode=periode, dibuat_oleh=admin)
        self._lengkapi(kredensial, admin)
        return Kredensial.objects.get(pk=kredensial.pk)

    def _bangun_c(self, faskes, periode, admin):
        kredensial = kredensial_services.buat_kredensial(faskes=faskes, periode=periode, dibuat_oleh=admin)
        self._lengkapi(kredensial, admin)
        v1 = export_services.buat_export(Kredensial.objects.get(pk=kredensial.pk), oleh=admin)
        self._tanda_tangani(v1, admin)
        # Revisi data yang sah (Standar pelayanan = Tidak -> c = 6), export ulang = versi baru; v1 tetap utuh.
        jawaban = jawaban_maks(katalog_lainnya.SEMUA_BUTIR)
        jawaban[katalog_lainnya.SEMUA_BUTIR[0].kode] = "TIDAK"
        lainnya_services.simpan_aspek_lainnya(Kredensial.objects.get(pk=kredensial.pk), jawaban, oleh=admin, lengkap=True)
        v2 = export_services.buat_export(Kredensial.objects.get(pk=kredensial.pk), oleh=admin)
        self._tanda_tangani(v2, admin)
        return Kredensial.objects.get(pk=kredensial.pk)
