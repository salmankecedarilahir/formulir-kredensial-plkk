from unittest import mock

from django.test import SimpleTestCase, override_settings

ENV_PROD = {"VERCEL": "1", "VERCEL_ENV": "production", "VERCEL_PROJECT_PRODUCTION_URL": "kredensialing.okem-bpjstk.tech"}
ALIAS = "formulir-kredensial-demo.vercel.app"
HOSTS = ["kredensialing.okem-bpjstk.tech", "formulir-kredensial-demo-abc123.vercel.app"]


@override_settings(ALLOWED_HOSTS=HOSTS)
class AlihkanHostVercelTests(SimpleTestCase):
    def _minta(self, env, host=ALIAS, path="/kredensial/baru/?a=1", method="get"):
        with mock.patch.dict("os.environ", env, clear=False):
            return getattr(self.client, method)(path, HTTP_HOST=host)

    def setUp(self):
        # lingkungan uji tidak boleh bocor ke asersi "bukan Vercel"
        patch = mock.patch.dict("os.environ", {}, clear=False)
        patch.start()
        self.addCleanup(patch.stop)
        for kunci in ("VERCEL", "VERCEL_ENV", "VERCEL_PROJECT_PRODUCTION_URL"):
            import os
            os.environ.pop(kunci, None)

    def test_alias_vercel_app_production_dialihkan_dengan_path_dan_query(self):
        r = self._minta(ENV_PROD)
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r["Location"], "https://kredensialing.okem-bpjstk.tech/kredensial/baru/?a=1")

    def test_head_juga_dialihkan(self):
        self.assertEqual(self._minta(ENV_PROD, method="head").status_code, 302)

    def test_post_tidak_dialihkan(self):
        self.assertEqual(self._minta(ENV_PROD, method="post").status_code, 400)

    def test_host_sah_tidak_disentuh(self):
        r = self._minta(ENV_PROD, host="kredensialing.okem-bpjstk.tech", path="/plkb/baru/")
        self.assertNotEqual(r.status_code, 302)
        r = self._minta(ENV_PROD, host="formulir-kredensial-demo-abc123.vercel.app", path="/plkb/baru/")
        self.assertNotEqual(r.status_code, 302)

    def test_host_asing_bukan_vercel_app_tetap_400(self):
        self.assertEqual(self._minta(ENV_PROD, host="contoh-asing.example").status_code, 400)

    def test_host_menyerupai_tapi_bukan_vercel_app_tetap_400(self):
        self.assertEqual(self._minta(ENV_PROD, host="evil-vercel.app.example.com").status_code, 400)
        self.assertEqual(self._minta(ENV_PROD, host="vercel.app").status_code, 400)

    def test_tujuan_tidak_pernah_dari_request(self):
        r = self._minta(ENV_PROD, path="//evil.example/x")
        self.assertTrue(r["Location"].startswith("https://kredensialing.okem-bpjstk.tech/"))

    def test_preview_dan_lokal_tidak_dialihkan(self):
        self.assertEqual(self._minta({**ENV_PROD, "VERCEL_ENV": "preview"}).status_code, 400)
        self.assertEqual(self._minta({"VERCEL_PROJECT_PRODUCTION_URL": "kredensialing.okem-bpjstk.tech"}).status_code, 400)

    def test_tanpa_domain_kustom_tidak_dialihkan(self):
        env = {**ENV_PROD, "VERCEL_PROJECT_PRODUCTION_URL": "formulir-kredensial-demo.vercel.app"}
        self.assertEqual(self._minta(env).status_code, 400)
        self.assertEqual(self._minta({"VERCEL": "1", "VERCEL_ENV": "production"}).status_code, 400)

    def test_nilai_env_dengan_skema_diterima_dan_nilai_aneh_ditolak(self):
        env = {**ENV_PROD, "VERCEL_PROJECT_PRODUCTION_URL": "https://kredensialing.okem-bpjstk.tech/"}
        self.assertEqual(self._minta(env)["Location"], "https://kredensialing.okem-bpjstk.tech/kredensial/baru/?a=1")
        env = {**ENV_PROD, "VERCEL_PROJECT_PRODUCTION_URL": "a.example/b@c"}
        self.assertEqual(self._minta(env).status_code, 400)

    def test_middleware_terpasang_sebelum_yang_memanggil_get_host(self):
        from django.conf import settings
        mw = list(settings.MIDDLEWARE)
        self.assertEqual(mw[0], "apps.core.alihkan_host.AlihkanHostVercelMiddleware")
