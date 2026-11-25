"""Pembatasan sumber daya (audit keamanan 2026-11-25, kontrol #12 "spending cap / resource abuse").

Temuan: setiap upload ulang menyimpan file baru (versi lama tetap ada) dan setiap Generate PDF menyimpan versi baru, tanpa batas
jumlah/ukuran per pengajuan, serta pembuatan pengajuan tanpa batas -> kuota Vercel Blob (1 GB) dapat dihabiskan satu pengguna
(DoS penyimpanan untuk seluruh kantor cabang). Batas dihitung dari kolom yang SUDAH ada (tanpa migrasi):

- kuota penyimpanan per pengajuan = jumlah `ukuran_byte` Dokumen + ExportPDF + PDFBertandaTangan pengajuan itu (termasuk versi lama);
- batas pengajuan baru per pembuat per 24 jam: akun login (dibuat_oleh) atau, pada mode tanpa login, identitas browser
  (pemilik_browser). Mode tanpa login tidak dapat dibatasi per orang (cookie dapat dihapus) -> alasan tambahan wajib SSO.
"""

from datetime import timedelta

from django.conf import settings
from django.db.models import Sum
from django.utils import timezone

MIB = 1024 * 1024


class KuotaHabis(Exception):
    """Batas sumber daya tercapai; pesan aman ditampilkan ke pengguna."""


def pemakaian_byte(kredensial_id):
    from apps.documents.models import Dokumen
    from apps.export_pdf.models import ExportPDF, PDFBertandaTangan

    total = 0
    for qs in (Dokumen.objects.filter(kredensial_id=kredensial_id), ExportPDF.objects.filter(kredensial_id=kredensial_id),
               PDFBertandaTangan.objects.filter(export__kredensial_id=kredensial_id)):
        total += qs.aggregate(n=Sum("ukuran_byte"))["n"] or 0
    return total


def pastikan_kuota_penyimpanan(kredensial_id, tambahan_byte):
    batas = settings.KREDENSIAL_KUOTA_PENYIMPANAN_MB * MIB
    if batas <= 0:
        return
    if pemakaian_byte(kredensial_id) + int(tambahan_byte or 0) > batas:
        raise KuotaHabis(
            f"Kuota penyimpanan pengajuan ini ({settings.KREDENSIAL_KUOTA_PENYIMPANAN_MB} MB, termasuk file versi lama dan PDF "
            "export) sudah tercapai. File tidak disimpan. Hubungi administrator bila memang perlu menambah dokumen.")


def pastikan_batas_pengajuan(request):
    """Tolak pembuatan pengajuan baru bila pembuat ini sudah mencapai batas per 24 jam (RS/Pratama/Faskes Baru + PLKB)."""
    batas = settings.KREDENSIAL_MAKS_PENGAJUAN_PER_HARI
    if batas <= 0:
        return
    from apps.kredensial import pemilik
    from apps.kredensial.models import Kredensial
    from apps.plkb.models import KredensialPLKB

    sejak = timezone.now() - timedelta(hours=24)
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        saring = {"dibuat_oleh": user}
    elif pemilik.fitur_aktif() and pemilik.pemilik(request):
        saring = {"pemilik_browser": pemilik.pemilik(request)}
    else:
        return  # mode lokal/tanpa identitas: tidak ada pembeda pembuat
    jumlah = Kredensial.objects.filter(created_at__gte=sejak, **saring).count()
    if settings.PLKB_AKTIF:
        jumlah += KredensialPLKB.objects.filter(created_at__gte=sejak, **saring).count()
    if jumlah >= batas:
        raise KuotaHabis(f"Batas {batas} pengajuan baru per 24 jam untuk pembuat ini tercapai. Coba lagi besok atau hubungi "
                         "administrator.")
