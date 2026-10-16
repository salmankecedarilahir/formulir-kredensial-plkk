"""Test runner proyek: test tidak boleh bergantung pada isi `.env` lokal.

`.env` developer boleh berisi AUTH_WAJIB=True (uji login Google), tetapi suite test mengasumsikan mode demo (tanpa login)
secara default. Test yang memerlukan login memakai `override_settings(AUTH_WAJIB=True, ...)` secara eksplisit.
"""

from django.conf import settings
from django.test.runner import DiscoverRunner


class RunnerTestMandiri(DiscoverRunner):
    def setup_test_environment(self, **kwargs):
        super().setup_test_environment(**kwargs)
        settings.AUTH_WAJIB = False
        settings.SESSION_EXPIRE_AT_BROWSER_CLOSE = False
        settings.GOOGLE_OAUTH_CLIENT_ID = settings.GOOGLE_OAUTH_CLIENT_SECRET = settings.GOOGLE_OAUTH_REDIRECT_URI = ""
