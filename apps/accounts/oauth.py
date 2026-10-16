"""Login Google (OpenID Connect) khusus domain email yang diizinkan (default: bpjsketenagakerjaan.go.id).

Pembatasan domain dicek di SERVER dari klaim ID token Google yang sudah diverifikasi Authlib (tanda tangan, issuer,
audience, nonce), bukan dari parameter `hd` pada tombol (itu hanya petunjuk tampilan dan bisa dilewati).
Akun dibuat otomatis pada login pertama, hanya untuk domain yang diizinkan; tanpa password.
"""

import logging

from authlib.integrations.django_client import OAuth
from django.conf import settings
from django.contrib.auth import get_user_model

logger = logging.getLogger(__name__)

URL_METADATA_GOOGLE = "https://accounts.google.com/.well-known/openid-configuration"

_oauth = OAuth()


def klien_google():
    """Klien OAuth Google (didaftarkan sekali, saat pertama dipakai). Diganti palsu pada test."""
    if "google" not in _oauth._registry:
        _oauth.register(
            name="google",
            client_id=settings.GOOGLE_OAUTH_CLIENT_ID,
            client_secret=settings.GOOGLE_OAUTH_CLIENT_SECRET,
            server_metadata_url=URL_METADATA_GOOGLE,
            client_kwargs={"scope": "openid email profile"},
        )
    return _oauth.google


def domain_email(email):
    """Domain (huruf kecil) dari alamat email, atau None bila bentuknya tidak valid."""
    email = (email or "").strip().lower()
    if email.count("@") != 1 or any(c.isspace() for c in email):
        return None
    lokal, domain = email.split("@")
    return domain if lokal and domain else None


def email_diizinkan(userinfo):
    """True hanya bila email terverifikasi Google, domainnya PERSIS domain yang diizinkan, dan akun Workspace (`hd`)
    berasal dari domain yang sama. Kecocokan persis (bukan endswith) agar domain tiruan/subdomain tidak lolos."""
    domain_diizinkan = settings.AUTH_DOMAIN_DIIZINKAN.strip().lower()
    if not domain_diizinkan or not userinfo:
        return False
    if userinfo.get("email_verified") is not True:
        return False
    if domain_email(userinfo.get("email")) != domain_diizinkan:
        return False
    return str(userinfo.get("hd", "")).strip().lower() == domain_diizinkan


def user_untuk_email(userinfo):
    """User aplikasi untuk email ini (dibuat bila belum ada). None bila akun dinonaktifkan."""
    User = get_user_model()
    email = userinfo["email"].strip().lower()
    filter_user = {User.USERNAME_FIELD: email}
    user = User.objects.filter(**filter_user).first()
    if user is None:
        user = User(**filter_user, email=email, is_staff=False, is_superuser=False, is_active=True)
        user.first_name = str(userinfo.get("given_name", ""))[:150]
        user.last_name = str(userinfo.get("family_name", ""))[:150]
        user.set_unusable_password()
        user.save()
        logger.info("Akun baru dibuat lewat login Google (domain %s).", domain_email(email))
    return user if user.is_active else None
