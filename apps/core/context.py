"""Context processor: tandai halaman aplikasi yang dilayani kepada akun allowlist selama mode pemeliharaan."""


def pemeliharaan_admin(request):
    """True hanya bila request ini lolos pemeliharaan sebagai akun allowlist (diset middleware); selain itu False."""
    return {"pemeliharaan_admin": getattr(request, "_pemeliharaan_admin", False)}
