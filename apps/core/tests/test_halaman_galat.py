"""Halaman galat (404/403/CSRF/500) berbahasa Indonesia dan tanpa detail internal."""

from django.template.loader import render_to_string
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.views.defaults import server_error
from django.test import RequestFactory


class HalamanGalatTests(TestCase):
    def test_404_indonesia_dengan_tautan_dashboard(self):
        response = self.client.get("/tidak-ada/")
        self.assertEqual(response.status_code, 404)
        self.assertContains(response, "Halaman tidak ditemukan", status_code=404)
        self.assertContains(response, reverse("kredensial:dashboard"), status_code=404)
        self.assertNotContains(response, "The requested resource", status_code=404)

    def test_kredensial_tidak_ada_404_indonesia(self):
        response = self.client.get("/kredensial/999999/")
        self.assertContains(response, "Halaman tidak ditemukan", status_code=404)

    def test_csrf_gagal_pesan_indonesia(self):
        response = Client(enforce_csrf_checks=True).post("/kredensial/baru/", {})
        self.assertContains(response, "Sesi formulir kedaluwarsa", status_code=403)
        self.assertNotContains(response, "CSRF token", status_code=403)

    def test_500_halaman_mandiri_tanpa_detail_internal(self):
        response = server_error(RequestFactory().get("/x/"))
        self.assertEqual(response.status_code, 500)
        isi = response.content.decode()
        self.assertIn("Terjadi kesalahan pada server", isi)
        self.assertNotIn("Traceback", isi)

    def test_403_template_dapat_dirender(self):
        self.assertIn("Akses ditolak", render_to_string("403.html"))


class ProteksiKlikGandaTests(TestCase):
    def test_skrip_dimuat_dan_form_pembuatan_ditandai(self):
        self.assertContains(self.client.get("/"), "js/sekali_klik.js")
        self.assertContains(self.client.get("/kredensial/baru/"), "data-sekali")
