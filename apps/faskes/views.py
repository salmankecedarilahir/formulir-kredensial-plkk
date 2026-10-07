from django.http import JsonResponse
from django.views.decorators.http import require_GET

from .models import Faskes, nama_faskes_ganda


@require_GET
def api_faskes(request):
    """Daftar faskes pada satu wilayah, untuk dropdown "Nama Faskes".

    GET /faskes/api/faskes/?wilayah=<id>

    Hanya faskes yang eligible untuk Kredensial PLKK Rumah Sakit (bukan yang
    ditandai NON_RUMAH_SAKIT). Label dibedakan dengan kode bila nama dipakai
    lebih dari satu faskes pada wilayah itu (dihitung dari seluruh master wilayah
    agar label tidak berubah karena klasifikasi faskes lain).
    """
    try:
        wilayah_id = int(request.GET.get("wilayah", ""))
    except ValueError:
        wilayah_id = None
    if wilayah_id is None or not 0 < wilayah_id < 2**63:
        return JsonResponse({"error": "Parameter 'wilayah' wajib berupa id wilayah."}, status=400)

    di_wilayah = Faskes.objects.filter(wilayah_id=wilayah_id)
    nama_ganda = nama_faskes_ganda(di_wilayah)
    results = [
        {"id": f.pk, "nama": f.nama_faskes, "kode": f.kode_faskes, "label": f.label_pilihan(nama_ganda)}
        for f in di_wilayah.eligible_kredensial_rs().order_by("nama_faskes", "kode_faskes")
    ]
    return JsonResponse({"results": results})
