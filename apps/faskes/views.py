from urllib.parse import urlencode

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View
from django.views.decorators.http import require_GET

from apps.accounts import cakupan as cakupan_cabang

from . import klasifikasi
from .forms import KlasifikasiFaskesForm
from .models import Faskes, JenisFaskes, KantorCabang, Wilayah, nama_faskes_ganda


def _id_param(request, nama):
    """Nilai parameter query berupa id positif (int64), atau None bila kosong/tidak valid."""
    try:
        nilai = int(request.GET.get(nama, ""))
    except ValueError:
        return None
    return nilai if 0 < nilai < 2**63 else None


@require_GET
def api_kantor(request):
    """Daftar Kantor Cabang pada satu wilayah, untuk dropdown "Kantor Cabang".

    GET /faskes/api/kantor/?wilayah=<id>

    Hanya `id` dan `nama` yang dikembalikan. Wilayah yang tidak ada menghasilkan daftar kosong.
    """
    wilayah_id = _id_param(request, "wilayah")
    if wilayah_id is None:
        return JsonResponse({"error": "Parameter 'wilayah' wajib berupa id wilayah."}, status=400)
    kantor = KantorCabang.objects.filter(wilayah_id=wilayah_id).order_by("nama")
    if cakupan_cabang.fitur_aktif():  # RBAC: hanya kantor dalam cakupan penugasan
        c = cakupan_cabang.untuk_request(request)
        kantor = c.saring_kantor(kantor) if c else kantor.none()
    return JsonResponse({"results": [{"id": k.pk, "nama": k.nama} for k in kantor]})


@require_GET
def api_faskes(request):
    """Daftar faskes pada satu wilayah (opsional: satu Kantor Cabang), untuk dropdown "Nama Faskes".

    GET /faskes/api/faskes/?wilayah=<id>[&kantor=<id>]

    Tanpa `kantor`: semua faskes eligible pada wilayah itu yang ada di master aktif.
    Dengan `kantor`: hanya faskes pada kombinasi wilayah + kantor cabang tersebut; kantor yang bukan milik
    wilayah itu menghasilkan daftar kosong.

    Faskes LEGACY (tanpa kantor cabang: tersimpan demi histori kredensial tetapi tidak ada di master terbaru)
    tidak pernah dikembalikan, begitu pula entri faskes baru (sumber FASKES_BARU). Hanya faskes yang eligible untuk Kredensial PLKK Rumah Sakit (bukan yang
    ditandai NON_RUMAH_SAKIT). Saklar KLASIFIKASI_FASKES_AKTIF hidup: semua faskes dikembalikan beserta jenisnya
    (`jenis`, `jenis_label`, `terverifikasi`, `formulir`, `bisa_dibuat`, `keterangan`) dan, HANYA untuk petugas berwenang,
    `url_klasifikasi`; saat saklar mati bentuk respons sama persis dengan sebelumnya. Label dibedakan dengan kode bila nama dipakai lebih dari satu faskes master aktif
    pada wilayah itu (dihitung dari seluruh master aktif wilayah, tanpa faskes legacy yang tersembunyi, agar label
    tidak berubah karena klasifikasi faskes lain).
    """
    wilayah_id = _id_param(request, "wilayah")
    if wilayah_id is None:
        return JsonResponse({"error": "Parameter 'wilayah' wajib berupa id wilayah."}, status=400)

    di_wilayah = Faskes.objects.master().filter(wilayah_id=wilayah_id, kantor__isnull=False)
    daftar = di_wilayah
    if cakupan_cabang.fitur_aktif():  # RBAC: hanya faskes pada kantor dalam cakupan penugasan
        c = cakupan_cabang.untuk_request(request)
        daftar = daftar.filter(kantor__in=c.saring_kantor(KantorCabang.objects.all())) if c else daftar.none()
    if "kantor" in request.GET:
        kantor_id = _id_param(request, "kantor")
        if kantor_id is None:
            return JsonResponse({"error": "Parameter 'kantor' wajib berupa id kantor cabang."}, status=400)
        daftar = di_wilayah.filter(kantor_id=kantor_id)

    nama_ganda = nama_faskes_ganda(di_wilayah)
    tampil_jenis = klasifikasi.fitur_aktif()
    boleh_klasifikasi = klasifikasi.boleh_mengklasifikasi(request.user)
    results = []
    for f in daftar.pilihan_kredensial().order_by("nama_faskes", "kode_faskes"):
        baris = {"id": f.pk, "nama": f.nama_faskes, "kode": f.kode_faskes, "label": f.label_pilihan(nama_ganda)}
        if tampil_jenis:
            baris.update(klasifikasi.info_jenis(f))
            if boleh_klasifikasi:
                baris["url_klasifikasi"] = reverse("faskes:klasifikasi", args=[f.pk])
        results.append(baris)
    return JsonResponse({"results": results})


class PengelolaanKlasifikasiMixin:
    """Penjaga SEMUA halaman pengelolaan klasifikasi, untuk setiap metode HTTP (bukan sekadar menyembunyikan tautan).

    Saklar pengelolaan mati atau mode tanpa login -> 404. Pengguna anonim sudah dialihkan ke halaman masuk oleh
    LoginDiperlukanMiddleware (AUTH_WAJIB=True); bila tetap sampai di sini -> 403. Selain petugas login aktif dengan
    izin eksplisit `faskes.klasifikasi_jenis_faskes` -> 403. Saklar routing tidak berpengaruh di sini.
    """

    def dispatch(self, request, *args, **kwargs):
        if not klasifikasi.pengelolaan_aktif():
            raise Http404("Pengelolaan klasifikasi jenis faskes tidak aktif.")
        if not klasifikasi.boleh_mengklasifikasi(request.user):
            raise PermissionDenied("Tidak memiliki izin mengklasifikasikan jenis faskes.")
        return super().dispatch(request, *args, **kwargs)


class DaftarKlasifikasiView(PengelolaanKlasifikasiMixin, View):
    """Daftar faskes master aktif untuk diklasifikasikan bertahap (Kanwil -> Kantor Cabang -> faskes). Hanya GET, baca saja.

    Filter: wilayah, kantor, jenis (default: Belum diverifikasi), dan pencarian kode (persis) atau nama (memuat). Pencarian
    hanya untuk menemukan baris; tidak ada saran atau penetapan jenis dari nama. Faskes legacy (tanpa kantor) tidak tampil.
    """

    template_name = "faskes/daftar_klasifikasi.html"
    http_method_names = ["get", "head", "options"]
    PER_HALAMAN = 50

    def get(self, request):
        master = Faskes.objects.master().filter(kantor__isnull=False)
        wilayah_id, kantor_id = _id_param(request, "wilayah"), _id_param(request, "kantor")
        jenis = request.GET.get("jenis", JenisFaskes.BELUM_DIVERIFIKASI)
        if jenis not in JenisFaskes.values and jenis != "SEMUA":
            jenis = JenisFaskes.BELUM_DIVERIFIKASI
        cari = request.GET.get("q", "").strip()[:100]

        daftar = master
        if wilayah_id:
            daftar = daftar.filter(wilayah_id=wilayah_id)
        if kantor_id:
            daftar = daftar.filter(kantor_id=kantor_id)
        if jenis != "SEMUA":
            daftar = daftar.filter(jenis_faskes=jenis)
        if cari:
            daftar = daftar.filter(Q(kode_faskes=cari) | Q(nama_faskes__icontains=cari))
        halaman = Paginator(
            daftar.select_related("wilayah", "kantor").order_by("wilayah__nama", "kantor__nama", "nama_faskes", "kode_faskes"),
            self.PER_HALAMAN,
        ).get_page(request.GET.get("hal"))

        per_jenis = dict(master.values_list("jenis_faskes").annotate(n=Count("pk")).order_by())
        filter_aktif = {"wilayah": wilayah_id or "", "kantor": kantor_id or "", "jenis": jenis, "q": cari}
        konteks = {
            "halaman": halaman,
            "ringkasan": [(nilai, label, per_jenis.get(nilai, 0)) for nilai, label in JenisFaskes.choices],
            "total_master": sum(per_jenis.values()),
            "daftar_wilayah": Wilayah.objects.pilihan().order_by("nama"),
            "daftar_kantor": KantorCabang.objects.filter(wilayah_id=wilayah_id).order_by("nama") if wilayah_id else [],
            "pilihan_jenis": [("SEMUA", "Semua jenis"), *JenisFaskes.choices],
            "filter": filter_aktif,
            "query_filter": urlencode({k: v for k, v in filter_aktif.items() if v}),
            "routing_aktif": klasifikasi.fitur_aktif(),
            "asal": klasifikasi.ASAL_PENGELOLAAN,
        }
        return render(request, self.template_name, konteks)


class KlasifikasiFaskesView(PengelolaanKlasifikasiMixin, View):
    """Klasifikasi jenis satu faskes oleh petugas berwenang: GET = halaman + riwayat, POST = simpan.

    Akses: lihat PengelolaanKlasifikasiMixin. Faskes legacy (tanpa kantor cabang) tidak dapat diklasifikasikan di sini
    (404). Form basi / perubahan bersamaan -> 409, data tidak berubah.
    """

    template_name = "faskes/klasifikasi.html"

    @staticmethod
    def _faskes(pk):
        return get_object_or_404(Faskes.objects.master().select_related("wilayah", "kantor"), pk=pk, kantor__isnull=False)

    def _halaman(self, request, faskes, form=None, *, status=200, galat=""):
        if form is None:
            asal = request.GET.get("asal")
            form = KlasifikasiFaskesForm(
                initial={
                    "jenis_diharapkan": faskes.jenis_faskes,
                    "log_diharapkan": klasifikasi.log_terakhir_id(faskes),
                    "asal": asal if asal in klasifikasi.ASAL_HALAMAN else klasifikasi.ASAL_BUAT_KREDENSIAL,
                }
            )
        konteks = {
            "faskes": faskes,
            "info": klasifikasi.info_jenis(faskes),
            "form": form,
            "galat": galat,
            "riwayat": faskes.log_klasifikasi.all()[:20],
            "dari_pengelolaan": (form["asal"].value() == klasifikasi.ASAL_PENGELOLAAN),
        }
        return render(request, self.template_name, konteks, status=status)

    def get(self, request, pk):
        return self._halaman(request, self._faskes(pk))

    def post(self, request, pk):
        faskes = self._faskes(pk)
        form = KlasifikasiFaskesForm(request.POST)
        if not form.is_valid():
            return self._halaman(request, faskes, form, status=400)
        data = form.cleaned_data
        try:
            klasifikasi.klasifikasikan(
                faskes_id=faskes.pk,
                jenis_baru=data["jenis"],
                alasan=data["alasan"],
                dasar_verifikasi=data["dasar_verifikasi"],
                user=request.user,
                jenis_diharapkan=data["jenis_diharapkan"],
                log_diharapkan=data["log_diharapkan"],
                asal=data["asal"],
            )
        except klasifikasi.KlasifikasiDitolak as exc:
            raise PermissionDenied(str(exc)) from None
        except klasifikasi.KlasifikasiKedaluwarsa as exc:
            # Halaman dimuat ulang dengan data terbaru (penanda versi baru) agar petugas memeriksa ulang.
            return self._halaman(request, self._faskes(pk), status=409, galat=str(exc))
        except klasifikasi.KlasifikasiTidakValid as exc:
            return self._halaman(request, faskes, form, status=400, galat=str(exc))
        faskes.refresh_from_db()
        messages.success(request, f"Jenis faskes {faskes.nama_faskes} ditetapkan: {faskes.get_jenis_faskes_display()}.")
        url = reverse("faskes:klasifikasi", args=[faskes.pk])
        if data["asal"] == klasifikasi.ASAL_PENGELOLAAN:
            url += "?" + urlencode({"asal": data["asal"]})
        return redirect(url)
