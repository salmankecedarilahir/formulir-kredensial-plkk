from . import klasifikasi


def pengelolaan_klasifikasi(request):
    """Tautan navigasi "Klasifikasi Faskes" hanya untuk petugas berwenang. Halaman tetap memeriksa izin sendiri."""
    user = getattr(request, "user", None)
    return {"nav_klasifikasi": bool(user is not None and klasifikasi.boleh_mengklasifikasi(user))}
