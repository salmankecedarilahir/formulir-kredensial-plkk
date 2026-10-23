from django.conf import settings


def demo_lokal(request):
    return {"demo_pratama_local": bool(getattr(settings, "PRATAMA_LOCAL_ISOLATED", False))}
