"""Test runner proyek: test tidak boleh bergantung pada isi `.env` lokal.

`.env` developer boleh berisi AUTH_WAJIB=True (uji login Google), tetapi suite test mengasumsikan mode demo (tanpa login)
secara default. Test yang memerlukan login memakai `override_settings(AUTH_WAJIB=True, ...)` secara eksplisit.

Selain itu runner ini menjaga koneksi database milik test pada PostgreSQL (lihat `_close_respons_aman`).
"""

from django.conf import settings
from django.core import signals
from django.db import close_old_connections
from django.http.response import HttpResponseBase
from django.test.runner import DiscoverRunner, ParallelTestSuite, RemoteTestRunner

_close_asli = HttpResponseBase.close


def _close_respons_aman(self):
    """`HttpResponseBase.close()` untuk respons yang ditutup dari LUAR siklus request (mis. `self.addCleanup(response.close)`
    agar handle file unduhan tertutup sebelum folder TEMP dibersihkan di Windows).

    `close()` mengirim `request_finished`, yang memanggil `close_old_connections()`. Di dalam transaksi test
    (`TestCase` membungkus tiap test dengan atomic; autocommit mati) Django menganggap koneksi tidak layak pakai dan
    MENUTUPNYA: pada PostgreSQL test berikutnya gagal di `setUp` dengan "the connection is closed" (SQLite in-memory tidak
    terpengaruh). Django test client menghindarinya untuk respons non-streaming dengan memutus sinyal sementara; respons
    streaming (FileResponse) yang ditutup belakangan tidak dilindungi. Di sini hal yang sama dilakukan. Khusus test: di
    produksi `close_old_connections` memang harus berjalan setelah setiap request.
    """
    signals.request_finished.disconnect(close_old_connections)
    try:
        _close_asli(self)
    finally:
        signals.request_finished.connect(close_old_connections)


def _siapkan_pengaturan_test():
    settings.AUTH_WAJIB = False
    settings.SESSION_EXPIRE_AT_BROWSER_CLOSE = False
    settings.GOOGLE_OAUTH_CLIENT_ID = settings.GOOGLE_OAUTH_CLIENT_SECRET = settings.GOOGLE_OAUTH_REDIRECT_URI = ""
    HttpResponseBase.close = _close_respons_aman


class RunnerWorkerMandiri(RemoteTestRunner):
    def run(self, test):
        # Worker spawn (Windows) tidak mewarisi pengaturan dan patch dari proses induk.
        _siapkan_pengaturan_test()
        return super().run(test)


class SuiteParalelMandiri(ParallelTestSuite):
    runner_class = RunnerWorkerMandiri


class RunnerTestMandiri(DiscoverRunner):
    parallel_test_suite = SuiteParalelMandiri

    def setup_test_environment(self, **kwargs):
        super().setup_test_environment(**kwargs)
        _siapkan_pengaturan_test()

    def teardown_test_environment(self, **kwargs):
        HttpResponseBase.close = _close_asli
        super().teardown_test_environment(**kwargs)
