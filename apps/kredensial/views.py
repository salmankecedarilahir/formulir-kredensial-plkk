import logging
from datetime import date

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.core.paginator import Paginator
from django.db.models import Count, Exists, OuterRef
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View
from django.views.generic import FormView, TemplateView

from apps.accounts import cakupan as cakupan_cabang
from apps.core import kuota
from apps.accounts.aktor import aktor_untuk
from apps.documents.forms import KonfirmasiDokumenForm, UploadDokumenForm
from apps.documents.models import SLUG_BUKTI, Dokumen, JenisDokumen, StatusEkstraksi, VerifikasiDokumen
from apps.documents.services import PESAN_OCR_GAGAL, data_utama_ditemukan, info_durasi_ekstraksi, nilai_awal_koreksi
from apps.faskes import faskes_baru, klasifikasi
from apps.faskes.models import Faskes, ScopeRumahSakit, Wilayah
from apps.ocr.parsers import LABEL_DASAR
from apps.aspek_lainnya import services as aspek_lainnya_services
from apps.aspek_lainnya.models import AspekLainnya
from apps.sarpras import services as sarpras_services
from apps.sarpras.models import AspekSarpras
from apps.sdm import services as sdm_services
from apps.export_pdf import services as export_services
from apps.export_pdf.models import ExportPDF
from apps.monitoring import draft as draft_monitoring

from apps.scoring import kredensial as aturan_kredensial

from . import legalitas, pemilik, pin, review, services
from .forms import ID_FORM_LEGALITAS, AspekLegalitasForm, IdentitasPemilikForm, IdentitasPLKKForm, KredensialBaruForm
from .models import AspekLegalitas, IdentitasPemilik, IdentitasPLKK, JawabanLegalitas, Kredensial, StatusKredensial
from .steps import susun_langkah

JUMLAH_PER_HALAMAN_DASHBOARD = 25  # seluruh kredensial dapat dijangkau lewat halaman berikutnya (bukan hanya 10 terbaru)

logger = logging.getLogger(__name__)

AKSI_DRAFT = "simpan_draft"
AKSI_LANJUT = "simpan_lanjut"
# Satu tombol "Simpan": isian lengkap -> disimpan lengkap lalu lanjut ke tahap berikutnya; belum lengkap -> disimpan
# sebagai draft dan halaman ditampilkan lagi dengan isian yang masih kurang ditandai. AKSI_DRAFT/AKSI_LANJUT tetap
# diterima (simpan otomatis sebelum upload memakai AKSI_DRAFT).
AKSI_SIMPAN = "simpan"
PESAN_BELUM_LENGKAP = "{nama} tersimpan, tetapi belum lengkap. Lengkapi isian yang bertanda merah untuk melanjutkan."
PESAN_PENGAJUAN_ULANG = (
    "Faskes ini sudah pernah diajukan pada periode {periode}. Draft ini adalah pengajuan baru yang terpisah "
    "(pengajuan ke-{nomor}): isian, dokumen, dan nilai pengajuan sebelumnya tidak disalin dan tidak diubah."
)


def simpan_satu_tombol(request, simpan, *, nama, render_halaman):
    """Proses tombol "Simpan". `simpan(lengkap)` menyimpan bila valid dan mengembalikan form (tanpa error = tersimpan).

    Mengembalikan None bila isian lengkap tersimpan (pemanggil lanjut ke tahap berikutnya), atau response halaman.
    """
    form = simpan(True)
    if not form.errors:
        return None
    draft = simpan(False)
    if draft.errors:
        messages.error(request, f"{nama} belum disimpan. Periksa isian yang bertanda salah.")
        return render_halaman(draft)
    messages.warning(request, PESAN_BELUM_LENGKAP.format(nama=nama))
    return render_halaman(form)


def simpan_otomatis(request):
    """True bila POST berasal dari simpan otomatis (sebelum upload/konfirmasi dokumen): tanpa pesan sukses."""
    return request.POST.get("otomatis") == "1"


class DashboardView(TemplateView):
    template_name = "kredensial/dashboard.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        pernah_export = Exists(ExportPDF.objects.filter(kredensial=OuterRef("pk")))
        per_browser = pemilik.fitur_aktif()
        # Mode per browser: HANYA kredensial milik browser ini (filter query server), termasuk hitungan status.
        daftar = pemilik.milik(Kredensial.objects.all(), self.request) if per_browser else Kredensial.objects.all()
        rbac = cakupan_cabang.untuk_request(self.request)
        if cakupan_cabang.fitur_aktif():  # RBAC: hanya pengajuan dalam cakupan Kanwil/KC (tanpa penugasan: kosong)
            daftar = rbac.saring_kredensial(daftar) if rbac else daftar.none()
        # Draft yang dihapus (soft delete) dari dashboard monitoring tidak tampil dan tidak dihitung sampai dipulihkan.
        daftar = draft_monitoring.kredensial_aktif(daftar)
        halaman = Paginator(daftar.annotate(pernah_export=pernah_export), JUMLAH_PER_HALAMAN_DASHBOARD).get_page(
            self.request.GET.get("page")
        )
        boleh_hapus = services.boleh_menghapus(self.request.user)
        for k in halaman:
            k.bisa_dihapus = k.jenis_formulir == "RS" and boleh_hapus and k.status in services.STATUS_BISA_DIHAPUS and not k.pernah_export
        jumlah_per_status = dict(
            daftar.values_list("status").annotate(jumlah=Count("pk")).order_by()
        )
        # PLKB OFF performs no PLKB SQL: safe before its additive migration.
        if settings.PLKB_AKTIF:
            from apps.plkb.services import dashboard as dashboard_plkb

            context["plkb_halaman"], plkb_counts = dashboard_plkb(self.request)
            for status, jumlah in plkb_counts.items():
                jumlah_per_status[status] = jumlah_per_status.get(status, 0) + jumlah
        context.update(
            # Statistik hanya Kanwil nyata: wilayah demo fiktif (Wilayah.objects.pilihan) dan faskesnya tidak dihitung.
            jumlah_wilayah=Wilayah.objects.pilihan().count(),
            jumlah_faskes=Faskes.objects.master().filter(wilayah__in=Wilayah.objects.pilihan()).count(),  # tanpa faskes baru
            jumlah_kredensial=sum(jumlah_per_status.values()),
            ringkasan_status=[
                (label, jumlah_per_status.get(value, 0)) for value, label in StatusKredensial.choices
            ],
            # Nama/kode yang ditampilkan berasal dari snapshot saat kredensial dibuat.
            kredensial_terbaru=halaman,
            per_browser=per_browser,
        )
        return context


class HapusKredensialView(View):
    """Hapus permanen kredensial yang belum final: GET = halaman konfirmasi, POST = hapus lalu kembali ke dashboard.

    Mode tanpa login (AUTH_WAJIB=False): POST wajib membawa PIN 10 digit yang benar (apps.kredensial.pin, dengan
    rate limit); PIN salah / format salah / batas tercapai -> halaman konfirmasi lagi dengan pesan, data tidak berubah.
    """

    template_name = "kredensial/hapus_konfirmasi.html"

    def dispatch(self, request, *args, **kwargs):
        # Diperiksa di server untuk GET dan POST (bukan sekadar menyembunyikan tombol). Saklar efektif mati (default,
        # atau tanpa login) -> 404; login tetapi tanpa izin hapus -> 403.
        if not services.hapus_aktif():
            if settings.HAPUS_KREDENSIAL_AKTIF and services.mode_pin():  # nilai secret TIDAK pernah dicatat
                logger.error("HAPUS_KREDENSIAL_AKTIF menyala tetapi HAPUS_DRAFT_SECRET kosong/tidak valid (harus 10 digit); hapus ditolak.")
            raise Http404("Fitur hapus kredensial tidak aktif.")
        if not services.boleh_menghapus(request.user):
            raise PermissionDenied("Tidak memiliki izin menghapus kredensial.")
        return super().dispatch(request, *args, **kwargs)

    def _konfirmasi(self, request, kredensial, *, galat_pin="", status=200):
        return render(
            request,
            self.template_name,
            {
                "kredensial": kredensial,
                "alasan_tolak": services.alasan_tidak_bisa_dihapus(kredensial),
                "jumlah_dokumen": Dokumen.objects.filter(kredensial=kredensial).count(),
                "mode_pin": services.mode_pin(),
                "galat_pin": galat_pin,
            },
            status=status,
        )

    def get(self, request, pk):
        return self._konfirmasi(request, _ambil_kredensial(pk))

    def post(self, request, pk):
        kredensial = _ambil_kredensial(pk)  # 404 bila tidak ada
        klien = None
        if services.mode_pin():
            hasil = pin.verifikasi(request, request.POST.get("pin", ""), kredensial_id=pk)
            if not hasil.ok:
                return self._konfirmasi(request, kredensial, galat_pin=hasil.pesan, status=hasil.status)
            klien = hasil.kunci
        try:
            ringkasan = services.hapus_kredensial(pk, oleh=request.user, klien=klien)
        except services.KredensialTidakBisaDihapus as exc:
            messages.error(request, str(exc))
            return redirect("kredensial:detail", pk=pk)
        except services.KredensialError as exc:
            messages.warning(request, str(exc))
            return redirect("kredensial:dashboard")
        messages.success(request, f"Kredensial {ringkasan['nama']} periode {ringkasan['periode']} berhasil dihapus.")
        return redirect("kredensial:dashboard")


class KredensialBaruView(FormView):
    template_name = "kredensial/kredensial_baru.html"
    form_class = KredensialBaruForm

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        # Hanya menentukan tautan "Klasifikasikan" yang DITAMPILKAN; halaman klasifikasi memeriksa izin sendiri.
        kwargs["boleh_klasifikasi"] = klasifikasi.boleh_mengklasifikasi(self.request.user)
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # Hanya master aktif (punya kantor cabang): faskes legacy tidak dapat dipilih sehingga tidak dihitung.
        master = Faskes.objects.master().filter(kantor__isnull=False)
        per_scope = dict(master.values_list("scope_rumah_sakit").annotate(n=Count("pk")).order_by())
        context.update(
            master_faskes_kosong=not per_scope,
            jumlah_belum_diverifikasi=per_scope.get(ScopeRumahSakit.BELUM_DIVERIFIKASI, 0),
            jumlah_bukan_rs=per_scope.get(ScopeRumahSakit.NON_RUMAH_SAKIT, 0),
            klasifikasi_aktif=klasifikasi.fitur_aktif(),
            faskes_baru_aktif=faskes_baru.fitur_aktif(),
        )
        if context["faskes_baru_aktif"]:
            context.update(
                nilai_faskes_baru=faskes_baru.NILAI_PILIHAN,
                label_faskes_baru=faskes_baru.LABEL_PILIHAN,
                faskes_baru_ui={
                    "rekomendasi": {str(k): v for k, v in faskes_baru.REKOMENDASI.items()},
                    "label_formulir": faskes_baru.LABEL_FORMULIR,
                    "label_jenis": {str(k): v for k, v in faskes_baru.LABEL_JENIS.items()},
                },
            )
        return context

    def form_valid(self, form):
        data = form.cleaned_data
        # RBAC Kanwil/KC: kantor yang dipilih (faskes master maupun faskes baru) wajib kantor KC pengguna (POST manual ikut dicek).
        cakupan_cabang.pastikan_boleh_tulis_kantor(self.request, data["kantor"].pk)
        try:  # batas pengajuan baru per pembuat per 24 jam (resource abuse)
            kuota.pastikan_batas_pengajuan(self.request)
        except kuota.KuotaHabis as exc:
            form.add_error(None, str(exc))
            return self.form_invalid(form)
        milik = {"pemilik_browser": pemilik.pastikan_pemilik(self.request)} if pemilik.fitur_aktif() else {}
        try:
            if data["faskes"] == faskes_baru.NILAI_PILIHAN:
                kredensial = services.buat_kredensial_faskes_baru(
                    kantor=data["kantor"],
                    nama=data["nama_faskes_baru"],
                    jenis=data["jenis_faskes_baru"],
                    formulir=data["formulir_faskes_baru"],
                    periode=data["periode"],
                    dibuat_oleh=aktor_untuk(self.request),
                    **milik,
                )
            else:
                kredensial = services.buat_kredensial(
                    faskes=data["faskes"], periode=data["periode"], dibuat_oleh=aktor_untuk(self.request), **milik
                )
        except services.KredensialError as exc:
            # Mis. klasifikasi faskes berubah, atau nomor pengajuan bentrok berulang kali saat pengiriman bersamaan.
            form.add_error(None, str(exc))
            return self.form_invalid(form)
        if kredensial.versi > 1:
            # Informasi, bukan larangan. Tanpa ID, status, pemilik, maupun tautan ke pengajuan lain.
            messages.info(self.request, PESAN_PENGAJUAN_ULANG.format(periode=kredensial.periode, nomor=kredensial.versi))
        if kredensial.is_faskes_baru:
            messages.success(
                self.request,
                f"Draft {faskes_baru.LABEL_FORMULIR[kredensial.jenis_formulir]} untuk faskes baru berhasil dibuat. "
                f"{faskes_baru.LABEL_PENANDA}: "
                + (
                    f"kode {kredensial.kode_faskes_snapshot} adalah kode sementara, bukan kode faskes resmi."
                    if kredensial.kode_sementara
                    else f"kode {kredensial.kode_faskes_snapshot} tercatat untuk faskes baru ini dan belum diverifikasi."
                ),
            )
            if kredensial.jenis_formulir == klasifikasi.FORMULIR_PRATAMA:
                return redirect("pratama:formulir", pk=kredensial.pk)
            return redirect("kredensial:identitas", pk=kredensial.pk)
        if kredensial.jenis_formulir == klasifikasi.FORMULIR_PRATAMA:
            if kredensial.dasar_formulir == klasifikasi.DASAR_NAMA:
                messages.success(
                    self.request,
                    "Draft Pratama berhasil dibuat. Formulir diarahkan dari penanda pada nama faskes (bukan klasifikasi resmi).",
                )
            else:
                messages.success(self.request, "Draft Pratama berhasil dibuat berdasarkan klasifikasi faskes terverifikasi.")
            return redirect("pratama:formulir", pk=kredensial.pk)
        messages.success(self.request, "Draft kredensial berhasil dibuat. Lengkapi Identitas PLKK.")
        if kredensial.dasar_formulir == klasifikasi.DASAR_DEFAULT_RS:
            messages.warning(
                self.request,
                "Nama faskes tanpa penanda jenis: formulir rumah sakit dipakai sebagai routing bawaan; jenis faskes belum diverifikasi.",
            )
        return redirect("kredensial:identitas", pk=kredensial.pk)


def _ambil_kredensial(pk, *, semua_formulir=False):
    # Semua view RS (dokumen, SDM, sarpras, export termasuk POST langsung) memakai helper ini.
    qs = Kredensial.objects.select_related("faskes__wilayah", "dibuat_oleh")
    if not semua_formulir:
        qs = qs.filter(jenis_formulir=klasifikasi.FORMULIR_RS)
    return get_object_or_404(qs, pk=pk)


class KredensialDetailView(View):
    """Ringkasan kredensial: info faskes/periode/status, stepper, identitas, legalitas, SDM, Sarpras, dan Aspek Lainnya tersimpan."""

    def get(self, request, pk):
        kredensial = _ambil_kredensial(pk, semua_formulir=True)
        if kredensial.jenis_formulir == klasifikasi.FORMULIR_PRATAMA:
            return redirect("pratama:hasil", pk=pk)
        # Baris identitas/legalitas seharusnya selalu ada; bila belum, tampilkan kosong tanpa menulis ke DB.
        aspek = getattr(kredensial, "aspek_legalitas", None) or AspekLegalitas(kredensial=kredensial)
        evaluasi = legalitas.evaluasi_dokumen(kredensial)
        masalah = legalitas.masalah_jawaban_tersimpan(kredensial, evaluasi=evaluasi)
        aspek_sdm = sdm_services.aspek_sdm(kredensial)
        ringkasan_sdm = sdm_services.ringkasan_final(aspek_sdm)
        aspek_sarpras = getattr(kredensial, "aspek_sarpras", None) or AspekSarpras(kredensial=kredensial)
        aspek_lainnya = getattr(kredensial, "aspek_lainnya", None) or AspekLainnya(kredensial=kredensial)
        context = {
            "kredensial": kredensial,
            "langkah": susun_langkah(kredensial),
            "plkk": getattr(kredensial, "identitas_plkk", None) or IdentitasPLKK(kredensial=kredensial),
            "pemilik": getattr(kredensial, "identitas_pemilik", None) or IdentitasPemilik(kredensial=kredensial),
            "legalitas": [
                {
                    "nomor": nomor,
                    "label": AspekLegalitas.label_item(nama),
                    "jawaban": getattr(aspek, f"get_{nama}_display")(),
                    "dijawab": getattr(aspek, nama) != JawabanLegalitas.BELUM_DIJAWAB,
                    "evaluasi": evaluasi.get(nama),
                    "masalah": masalah.get(nama),
                    "sementara": _jawaban_sementara(aspek, nama, evaluasi, masalah),
                }
                for nomor, nama in enumerate(AspekLegalitas.ITEM, start=1)
            ],
            "aspek_sdm": aspek_sdm,
            "sdm_baru": not aspek_sdm.memakai_daftar_dokter,
            "rekap_sip": sdm_services.rekap_sip_current(kredensial),
            "jumlah_rekap": kredensial.rekap_sip.count(),
            "ringkasan_sdm": ringkasan_sdm,
            "nilai_sdm": sdm_services.evaluasi_sdm(kredensial, aspek=aspek_sdm, ringkasan=ringkasan_sdm),
            "PESAN_UMUM_KONFIRMASI": sdm_services.PESAN_JUMLAH_UMUM_KONFIRMASI,
            "aspek_sarpras": aspek_sarpras,
            "nilai_sarpras": sarpras_services.evaluasi_sarpras(aspek=aspek_sarpras),
            "aspek_lainnya": aspek_lainnya,
            "nilai_lainnya": aspek_lainnya_services.evaluasi_aspek_lainnya(aspek=aspek_lainnya),
            "arsip": export_services.konteks_arsip(kredensial, kembali="detail"),
        }
        return render(request, "kredensial/kredensial_detail.html", context)


class IdentitasView(View):
    """Isi Identitas PLKK dan Identitas Pemilik.

    Dua tombol submit:
      - "Simpan Draft"        : menyimpan tanpa mewajibkan isian; tetap di halaman ini.
      - "Simpan & Lanjutkan"  : mewajibkan isian wajib; bila lolos, status DRAFT -> IN_PROGRESS
                                lalu menuju halaman Aspek Legalitas.
    Nama dan kode faskes tidak dapat diubah dari sini: keduanya dari snapshot kredensial.
    """

    template_name = "kredensial/identitas.html"

    def _forms(self, kredensial, data=None, lengkap=False):
        plkk, _ = IdentitasPLKK.objects.get_or_create(kredensial=kredensial)
        pemilik, _ = IdentitasPemilik.objects.get_or_create(kredensial=kredensial)
        return (
            IdentitasPLKKForm(data, instance=plkk, prefix="plkk", lengkap=lengkap),
            IdentitasPemilikForm(data, instance=pemilik, prefix="pemilik", lengkap=lengkap),
        )

    def _tolak_bila_terkunci(self, request, kredensial):
        if kredensial.identitas_bisa_diedit:
            return None
        messages.warning(
            request,
            f"Kredensial berstatus {kredensial.get_status_display()}; identitas tidak dapat diubah.",
        )
        return redirect("kredensial:detail", pk=kredensial.pk)

    def _render(self, request, kredensial, form_plkk, form_pemilik, status=200):
        context = {
            "kredensial": kredensial,
            "langkah": susun_langkah(kredensial, aktif="identitas"),
            "form_plkk": form_plkk,
            "form_pemilik": form_pemilik,
            "AKSI_SIMPAN": AKSI_SIMPAN,
        }
        return render(request, self.template_name, context, status=status)

    def get(self, request, pk):
        kredensial = _ambil_kredensial(pk)
        terkunci = self._tolak_bila_terkunci(request, kredensial)
        if terkunci:
            return terkunci
        return self._render(request, kredensial, *self._forms(kredensial))

    def _simpan(self, request, kredensial, lengkap):
        """Validasi lalu simpan kedua form bila valid. Tersimpan bila hasil tanpa error."""
        hasil = _FormGanda(*self._forms(kredensial, data=request.POST, lengkap=lengkap))
        form_plkk, form_pemilik = hasil.forms
        if not (form_plkk.is_valid() and form_pemilik.is_valid()):
            return hasil
        with transaction.atomic():
            berubah = form_plkk.has_changed() or form_pemilik.has_changed()
            form_plkk.save()
            form_pemilik.save()
            if berubah:  # isian benar-benar berbeda: dokumen akhir lama tidak lagi mewakili data terkini
                services.tandai_data_berubah(kredensial)
            if lengkap:
                services.tandai_identitas_selesai(kredensial)
        return hasil

    def post(self, request, pk):
        kredensial = _ambil_kredensial(pk)
        terkunci = self._tolak_bila_terkunci(request, kredensial)
        if terkunci:
            return terkunci

        aksi = request.POST.get("aksi")
        if aksi == AKSI_SIMPAN:
            halaman = simpan_satu_tombol(
                request,
                lambda lengkap: self._simpan(request, kredensial, lengkap),
                nama="Identitas",
                render_halaman=lambda hasil: self._render(request, kredensial, *hasil.forms),
            )
            if halaman is not None:
                return halaman
            messages.success(request, "Identitas berhasil disimpan. Lanjutkan pengisian Aspek Legalitas.")
            return redirect("kredensial:legalitas", pk=kredensial.pk)

        lanjut = aksi == AKSI_LANJUT
        hasil = self._simpan(request, kredensial, lanjut)
        if hasil.errors:
            messages.error(
                request,
                "Identitas belum disimpan. Lengkapi isian yang wajib dan periksa kolom yang bertanda salah."
                if lanjut
                else "Draft belum disimpan. Periksa kolom yang bertanda salah.",
            )
            return self._render(request, kredensial, *hasil.forms, status=200)

        if lanjut:
            messages.success(request, "Identitas berhasil disimpan. Lanjutkan pengisian Aspek Legalitas.")
            return redirect("kredensial:legalitas", pk=kredensial.pk)
        messages.success(request, "Draft identitas berhasil disimpan.")
        return redirect("kredensial:identitas", pk=kredensial.pk)


class _FormGanda:
    """Dua form yang divalidasi/disimpan bersama (Identitas PLKK + Pemilik); `errors` benar bila salah satu error."""

    def __init__(self, *forms):
        self.forms = forms

    @property
    def errors(self):
        return any(form.errors for form in self.forms)


# ---------------------------------------------------------------------------
# Aspek Legalitas (Tahap 3)
# ---------------------------------------------------------------------------

PESAN_LEGALITAS_LANJUT = "Data Legalitas berhasil disimpan. Lanjutkan pengisian Aspek SDM."


def tolak_bila_formulir_terkunci(request, kredensial):
    """Redirect ke detail bila kredensial sudah melewati tahap pengisian (identitas/legalitas/dokumen)."""
    if kredensial.formulir_bisa_diedit:
        return None
    messages.warning(
        request,
        f"Kredensial berstatus {kredensial.get_status_display()}; data formulir tidak dapat diubah.",
    )
    return redirect("kredensial:detail", pk=kredensial.pk)


def _jawaban_sementara(aspek, nama, evaluasi, masalah):
    """True bila YA tersimpan (draft) belum didukung dokumen terverifikasi tetapi juga belum diketahui kedaluwarsa.

    Jawaban seperti ini hanya sementara: bukan legalitas yang valid, dan akan ditolak
    oleh Simpan & Lanjutkan.
    """
    hasil = evaluasi.get(nama)
    return bool(getattr(aspek, nama) == JawabanLegalitas.YA and masalah.get(nama) and hasil and not hasil.ya_dilarang)


def _info_durasi(dokumen):
    """Durasi + tanggal dasar yang terdeteksi (bukan tanggal berakhir, belum terverifikasi)."""
    info = info_durasi_ekstraksi(dokumen.ekstraksi_berhasil_terakhir)
    durasi = info.get("durasi_terdeteksi")
    if not info.get("tanggal_dasar_terdeteksi") or not isinstance(durasi, dict) or not durasi.get("nilai"):
        return None
    try:
        tanggal_dasar = date.fromisoformat(info["tanggal_dasar_terdeteksi"])
    except (TypeError, ValueError):
        return None
    return {
        "tanggal_dasar": tanggal_dasar,
        "durasi": f"{durasi['nilai']} {durasi.get('satuan', 'tahun')}",
        "dasar": LABEL_DASAR.get(info.get("dasar"), "tanggal dasar"),
    }


def _panel_dokumen(dokumen, form_konfirmasi, form_upload):
    hasil = dokumen.ekstraksi_terakhir
    verifikasi = dokumen.verifikasi_terakhir
    return {
        "dokumen": dokumen,
        "status": dokumen.status_dokumen(),
        "berlaku": dokumen.status_berlaku(),
        "ekstraksi": hasil,
        "ekstraksi_gagal": hasil is not None and hasil.status == StatusEkstraksi.GAGAL,
        # Teks terbaca, tetapi nomor/tanggal berakhir tidak ditemukan (mis. file bukan dokumen jenis ini).
        "data_utama_kosong": hasil is not None
        and hasil.status == StatusEkstraksi.BERHASIL
        and not data_utama_ditemukan(hasil),
        "catatan_parser": (hasil.field_terparsing.get("catatan") or [])
        if hasil and hasil.status == StatusEkstraksi.BERHASIL
        else [],
        "verifikasi": verifikasi,
        "info_durasi": _info_durasi(dokumen),
        "field_dikoreksi": [
            VerifikasiDokumen._meta.get_field(nama).verbose_name for nama in (verifikasi.field_dikoreksi if verifikasi else [])
        ],
        "form_konfirmasi": form_konfirmasi.get(dokumen.pk)
        or KonfirmasiDokumenForm(initial=nilai_awal_koreksi(dokumen), jenis=dokumen.jenis, prefix=f"dok{dokumen.pk}"),
        "form_ganti": form_upload.get(f"ganti{dokumen.pk}") or UploadDokumenForm(prefix=f"ganti{dokumen.pk}"),
    }


def render_legalitas(request, kredensial, *, form=None, form_upload=None, form_konfirmasi=None, status=200):
    """Render halaman Aspek Legalitas.

    Dipakai juga oleh view dokumen (upload/konfirmasi) agar error validasi tampil di
    kartu dokumen terkait tanpa kehilangan isian yang sudah diketik.
    """
    from apps.sdm import rekap as rekap_sip

    form_upload = form_upload or {}
    form_konfirmasi = form_konfirmasi or {}
    aspek, _ = AspekLegalitas.objects.get_or_create(kredensial=kredensial)
    dokumen = {jenis: legalitas.dokumen_current(kredensial, jenis) for jenis in JenisDokumen.values}
    evaluasi = {
        legalitas.BUTIR_IZIN: legalitas.evaluasi_izin_operasional(
            kredensial, dokumen=dokumen[JenisDokumen.IZIN_OPERASIONAL]
        ),
        legalitas.BUTIR_SIP: legalitas.evaluasi_sip(kredensial, dokumen=dokumen[JenisDokumen.SIP]),
        **{
            nama: legalitas.evaluasi_bukti(kredensial, jenis, dokumen=dokumen[jenis])
            for nama, jenis in legalitas.JENIS_BUKTI_BUTIR.items()
        },
    }
    if form is None:
        form = AspekLegalitasForm(kredensial=kredensial, aspek=aspek, evaluasi=evaluasi)
    masalah = legalitas.masalah_jawaban_tersimpan(kredensial, evaluasi=evaluasi)
    histori = list(
        Dokumen.objects.filter(kredensial=kredensial, is_current=False)
        .select_related("diupload_oleh")
        .order_by("-diganti_pada", "-pk")
    )
    sip_rekap = legalitas.memakai_rekap_sip(kredensial)
    baca_otomatis = request.GET.get("baca")

    butir = []
    for nomor, nama in enumerate(AspekLegalitas.ITEM, start=1):
        item = {
            "nomor": nomor,
            "nama": nama,
            "field": form[nama],
            "evaluasi": evaluasi.get(nama),
            "masalah": masalah.get(nama),
            "sementara": _jawaban_sementara(aspek, nama, evaluasi, masalah),
        }
        jenis = legalitas.JENIS_DOKUMEN_BUTIR.get(nama)
        if jenis:
            slug = "izin-operasional" if jenis == JenisDokumen.IZIN_OPERASIONAL else "sip"
            prefix = "izin" if jenis == JenisDokumen.IZIN_OPERASIONAL else "sip"
            rekap = sip_rekap and jenis == JenisDokumen.SIP
            item.update(
                jenis_dokumen=jenis,
                mode_rekap=rekap,
                panel=[
                    _panel_sip_rekap(d, form_upload, baca_otomatis) if rekap else _panel_dokumen(d, form_konfirmasi, form_upload)
                    for d in dokumen[jenis]
                ],
                histori=[h for h in histori if h.jenis == jenis],
                form_upload=form_upload.get(prefix) or UploadDokumenForm(prefix=prefix),
                url_upload=reverse("documents:upload", args=[kredensial.pk, slug]),
            )
            if rekap:
                item["rekap"] = rekap_sip.evaluasi_legalitas(kredensial)
        jenis_bukti = legalitas.JENIS_BUKTI_BUTIR.get(nama)
        if jenis_bukti:
            item["bukti"] = _panel_bukti(kredensial, jenis_bukti, dokumen[jenis_bukti], tampil=aspek_ya(form, aspek, nama))
        butir.append(item)

    context = {
        "kredensial": kredensial,
        "langkah": susun_langkah(kredensial, aktif="legalitas"),
        "form": form,
        "butir": butir,
        "ID_FORM_LEGALITAS": ID_FORM_LEGALITAS,
        "AKSI_SIMPAN": AKSI_SIMPAN,
        "AKSI_DRAFT": AKSI_DRAFT,
        "PESAN_OCR_GAGAL": PESAN_OCR_GAGAL,
        "maks_byte": settings.DOKUMEN_UKURAN_MAKS_BYTE,
    }
    return render(request, "kredensial/legalitas.html", context, status=status)


def aspek_ya(form, aspek, nama, nilai_ya=JawabanLegalitas.YA):
    """True bila butir `nama` sedang bernilai Ya (isian form yang dikirim, atau jawaban tersimpan)."""
    if form.is_bound:
        return form.data.get(form.add_prefix(nama)) == nilai_ya
    return getattr(aspek, nama) == nilai_ya


def _panel_bukti(kredensial, jenis, dokumen, *, tampil):
    """Upload bukti jawaban Ya (tanpa OCR). `tampil` = blok terlihat sejak awal (JS menampilkan saat Ya dipilih)."""
    return {
        "jenis": jenis,
        "label": JenisDokumen(jenis).label,
        "dokumen": dokumen[0] if dokumen else None,
        "slug": SLUG_BUKTI[jenis],
        "url_upload": reverse("documents:upload_bukti", args=[kredensial.pk, SLUG_BUKTI[jenis]]),
        "tampil": tampil or bool(dokumen),
    }


def _panel_sip_rekap(dokumen, form_upload, baca_otomatis):
    """SIP alur rekap: kemajuan baca per halaman; data dokter diperiksa pada tabel Rekap SIP Dokter (Aspek SDM)."""
    from apps.sdm import rekap as rekap_sip

    info = rekap_sip.info_baca(dokumen)
    return {
        "dokumen": dokumen,
        "info": info,
        "jumlah_baris": dokumen.baris_rekap_sip.count(),
        "lanjut_otomatis": baca_otomatis == str(dokumen.pk) and info["sisa"],
        "form_ganti": form_upload.get(f"ganti{dokumen.pk}") or UploadDokumenForm(prefix=f"ganti{dokumen.pk}"),
    }


class LegalitasView(View):
    """Isi 8 butir Aspek Legalitas + kelola dokumen Izin Operasional dan SIP.

      - "Simpan Draft"       : boleh belum lengkap/belum ada dokumen/belum terverifikasi;
                               YA untuk izin yang sudah kedaluwarsa tetap ditolak.
      - "Simpan & Lanjutkan" : 8 butir wajib dijawab; YA butir 1-2 wajib didukung dokumen
                               terverifikasi yang masih berlaku. Status kredensial tidak berubah;
                               lanjut ke halaman Aspek SDM.
    Upload, ekstraksi, dan konfirmasi dokumen ditangani view di apps/documents/views.py.
    """

    def get(self, request, pk):
        kredensial = _ambil_kredensial(pk)
        terkunci = tolak_bila_formulir_terkunci(request, kredensial)
        if terkunci:
            return terkunci
        return render_legalitas(request, kredensial)

    def _simpan(self, request, kredensial, lengkap):
        """Validasi lalu simpan 8 jawaban bila valid. Tersimpan bila form tanpa error."""
        aspek, _ = AspekLegalitas.objects.get_or_create(kredensial=kredensial)
        evaluasi = legalitas.evaluasi_dokumen(kredensial)
        form = AspekLegalitasForm(request.POST, kredensial=kredensial, aspek=aspek, lengkap=lengkap, evaluasi=evaluasi)
        if form.is_valid():
            try:
                with transaction.atomic():
                    legalitas.simpan_legalitas(kredensial, form.jawaban(), oleh=aktor_untuk(request), lengkap=lengkap)
            except legalitas.LegalitasTidakValid as exc:  # lapis kedua: aturan dicek ulang di service
                for nama, pesan in exc.errors.items():
                    form.add_error(nama if nama in form.fields else None, pesan)
        return form

    def post(self, request, pk):
        kredensial = _ambil_kredensial(pk)
        terkunci = tolak_bila_formulir_terkunci(request, kredensial)
        if terkunci:
            return terkunci

        aksi = request.POST.get("aksi")
        if aksi == AKSI_SIMPAN:
            halaman = simpan_satu_tombol(
                request,
                lambda lengkap: self._simpan(request, kredensial, lengkap),
                nama="Legalitas",
                render_halaman=lambda form: render_legalitas(request, kredensial, form=form),
            )
            if halaman is not None:
                return halaman
            messages.success(request, PESAN_LEGALITAS_LANJUT)
            return redirect("sdm:sdm", pk=kredensial.pk)

        lanjut = aksi == AKSI_LANJUT
        form = self._simpan(request, kredensial, lanjut)
        if form.errors:
            messages.error(
                request,
                "Legalitas belum disimpan. Lengkapi semua butir dan periksa pesan pada butir yang bertanda salah."
                if lanjut
                else "Draft legalitas belum disimpan. Periksa pesan pada butir yang bertanda salah.",
            )
            return render_legalitas(request, kredensial, form=form)

        if lanjut:
            messages.success(request, PESAN_LEGALITAS_LANJUT)
            return redirect("sdm:sdm", pk=kredensial.pk)
        if simpan_otomatis(request):
            return redirect("kredensial:legalitas", pk=kredensial.pk)
        messages.success(request, "Draft legalitas berhasil disimpan.")
        masalah = legalitas.masalah_jawaban_tersimpan(_ambil_kredensial(pk))  # data segar setelah disimpan
        sementara = [AspekLegalitas.label_item(nama) for nama in legalitas.JENIS_DOKUMEN_BUTIR if masalah.get(nama)]
        if sementara:
            messages.warning(
                request,
                "Jawaban Ya untuk " + " dan ".join(sementara) + " masih SEMENTARA (draft): belum didukung "
                "dokumen yang sudah dikonfirmasi dan masih berlaku, sehingga belum lolos legalitas dan akan "
                "belum dapat disimpan lengkap.",
            )
        return redirect("kredensial:legalitas", pk=kredensial.pk)


# ---------------------------------------------------------------------------
# Review keseluruhan + nilai kredensial (Tahap 7)
# ---------------------------------------------------------------------------


class ReviewView(View):
    """Review keseluruhan: ringkasan tiap bagian + nilai kredensial (a x 4 + b x 3 + c x 2) / 319.

    Hanya GET (POST dan metode lain -> 405): tidak ada nilai, total, persentase, atau kategori yang
    diterima dari browser; semuanya dihitung ulang di server dari data tiap bagian setiap kali
    halaman dibuka. Kredensial dari URL (lain -> 404). Halaman tetap dapat dibuka walau data belum
    lengkap; hasil akhir hanya FINAL bila seluruh prasyarat terpenuhi (apps/kredensial/review.py).
    Status kredensial tidak diubah. Section "Dokumen Akhir / Arsip" (Tahap 8) menampilkan tombol Generate PDF
    Resmi (POST ke export_pdf:generate, yang menghitung ulang Review sendiri) hanya bila hasil FINAL.
    """

    http_method_names = ["get", "head", "options"]

    def get(self, request, pk):
        kredensial = _ambil_kredensial(pk)
        hasil_review = review.susun_review(kredensial)
        context = {
            "kredensial": kredensial,
            "langkah": susun_langkah(kredensial, aktif="review", review=hasil_review),
            "review": hasil_review,
            "bagian": hasil_review.per_kode,
            "hasil": hasil_review.hasil,
            "bisa_diedit": kredensial.formulir_bisa_diedit,
            "KRITERIA": aturan_kredensial.KRITERIA,
            "arsip": export_services.konteks_arsip(kredensial, hasil_review=hasil_review.hasil, kembali="review"),
        }
        return render(request, "kredensial/review.html", context)
