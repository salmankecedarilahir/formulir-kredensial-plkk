import hashlib
import unicodedata

from django.core.exceptions import ValidationError


def nama_bersih(value):
    # Validate before whitespace normalization: control/directional characters must not disappear silently.
    if not isinstance(value, str) or any(unicodedata.category(c).startswith("C") for c in value) or any(c in "<>" for c in value):
        raise ValidationError("Nama tidak boleh mengandung markup atau karakter kontrol.")
    value = " ".join(unicodedata.normalize("NFKC", value).split())
    if not 3 <= len(value) <= 255 or not any(c.isalpha() for c in value):
        raise ValidationError("Nama PLKB harus 3–255 karakter dan mengandung huruf.")
    return value


def kunci_nama(value):
    return hashlib.sha256(nama_bersih(value).casefold().encode("utf-8")).hexdigest()


def teks_aman(value):
    if any(unicodedata.category(c).startswith("C") and c not in "\n\r\t" for c in value):
        raise ValidationError("Isian tidak boleh mengandung karakter kontrol.")
