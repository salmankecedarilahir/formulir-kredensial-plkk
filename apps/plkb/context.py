from django.conf import settings


def navigasi(request):
    return {"nav_plkb": bool(settings.PLKB_AKTIF)}
