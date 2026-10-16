from django.http import JsonResponse
from django.views.decorators.http import require_GET

from .models import Faskes, KantorCabang, nama_faskes_ganda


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
    return JsonResponse({"results": [{"id": k.pk, "nama": k.nama} for k in kantor]})


@require_GET
def api_faskes(request):
    """Daftar faskes pada satu wilayah (opsional: satu Kantor Cabang), untuk dropdown "Nama Faskes".

    GET /faskes/api/faskes/?wilayah=<id>[&kantor=<id>]

    Tanpa `kantor`: semua faskes eligible pada wilayah itu yang ada di master aktif.
    Dengan `kantor`: hanya faskes pada kombinasi wilayah + kantor cabang tersebut; kantor yang bukan milik
    wilayah itu menghasilkan daftar kosong.

    Faskes LEGACY (tanpa kantor cabang: tersimpan demi histori kredensial tetapi tidak ada di master terbaru)
    tidak pernah dikembalikan. Hanya faskes yang eligible untuk Kredensial PLKK Rumah Sakit (bukan yang
    ditandai NON_RUMAH_SAKIT). Label dibedakan dengan kode bila nama dipakai lebih dari satu faskes master aktif
    pada wilayah itu (dihitung dari seluruh master aktif wilayah, tanpa faskes legacy yang tersembunyi, agar label
    tidak berubah karena klasifikasi faskes lain).
    """
    wilayah_id = _id_param(request, "wilayah")
    if wilayah_id is None:
        return JsonResponse({"error": "Parameter 'wilayah' wajib berupa id wilayah."}, status=400)

    di_wilayah = Faskes.objects.filter(wilayah_id=wilayah_id, kantor__isnull=False)
    daftar = di_wilayah
    if "kantor" in request.GET:
        kantor_id = _id_param(request, "kantor")
        if kantor_id is None:
            return JsonResponse({"error": "Parameter 'kantor' wajib berupa id kantor cabang."}, status=400)
        daftar = di_wilayah.filter(kantor_id=kantor_id)

    nama_ganda = nama_faskes_ganda(di_wilayah)
    results = [
        {"id": f.pk, "nama": f.nama_faskes, "kode": f.kode_faskes, "label": f.label_pilihan(nama_ganda)}
        for f in daftar.eligible_kredensial_rs().order_by("nama_faskes", "kode_faskes")
    ]
    return JsonResponse({"results": results})
