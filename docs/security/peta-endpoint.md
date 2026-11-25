# Peta endpoint dan matriks akses — Kredensialing PLKK

Dibangkitkan otomatis oleh `python scripts/security/peta_endpoint.py` (25 Nov 2026, branch `security-hardening`) dari URLconf aktual
(74 pola URL) dengan Django test client, database test sementara, dan data SINTETIS. Setiap sel = kode status `GET` nyata.

Profil: **ON-anon** pemeliharaan ON anonim · **ON-adm** pemeliharaan ON `plkkmonitor` (sesi sah, tanpa cookie pemilik) · **OFF-anon** /
**OFF-own** / **OFF-lain** pemeliharaan OFF, mode per browser (tanpa cookie / browser pemilik objek / browser lain) · **RBAC-KC** /
**RBAC-lain** / **RBAC-0** SSO + `RBAC_CABANG_AKTIF` (KC kantor objek / KC kantor lain / akun tanpa penugasan).

Catatan baca: 405 pada rute POST-saja (aksi simpan/upload/generate) berarti view tercapai untuk pemilik; untuk non-pemilik rute yang
sama menjawab 404 sebelum view (kepemilikan/RBAC diperiksa lebih dulu). Rute `kredensial/<pk>/pratama/*` 404 karena objek sampel
berformulir RS. `/akun/google/*` 503 = Google OAuth tidak dikonfigurasi di lingkungan uji.

| # | Rute (pola URL) | Nama | Kebutuhan autentikasi / izin | ON-anon | ON-adm | OFF-anon | OFF-own | OFF-lain | RBAC-KC | RBAC-lain | RBAC-0 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | `/pemeliharaan/` | `pemeliharaan:halaman` | Publik (hanya saat pemeliharaan) | 503 | 503 | 404 | 404 | 404 | 404 | 404 | 404 |
| 2 | `/pemeliharaan/masuk/` | `pemeliharaan:masuk` | Publik (hanya saat pemeliharaan) | 200 | 302 | 404 | 404 | 404 | 404 | 404 | 404 |
| 3 | `/pemeliharaan/keluar/` | `pemeliharaan:keluar` | Publik (hanya saat pemeliharaan) | 405 | 405 | 405 | 405 | 405 | 405 | 405 | 405 |
| 4 | `/pemeliharaan/ganti-akun/` | `pemeliharaan:ganti_akun` | Publik (hanya saat pemeliharaan) | 405 | 405 | 405 | 405 | 405 | 405 | 405 | 405 |
| 5 | `/pemeliharaan/ping/` | `pemeliharaan:ping` | Publik (hanya saat pemeliharaan) | 405 | 405 | 405 | 405 | 405 | 405 | 405 | 405 |
| 6 | `/sehat/` | `sehat` | Publik (health check) | 200 | 200 | 200 | 200 | 200 | 200 | 200 | 200 |
| 7 | `/akun/masuk/` | `accounts:masuk` | Login Google (hanya AUTH_WAJIB) | 503 | 503 | 404 | 404 | 404 | 302 | 302 | 302 |
| 8 | `/akun/google/` | `accounts:google_mulai` | Login Google (hanya AUTH_WAJIB) | 503 | 503 | 404 | 404 | 404 | 503 | 503 | 503 |
| 9 | `/akun/google/callback/` | `accounts:google_callback` | Login Google (hanya AUTH_WAJIB) | 503 | 503 | 404 | 404 | 404 | 503 | 503 | 503 |
| 10 | `/akun/keluar/` | `accounts:keluar` | Login Google (hanya AUTH_WAJIB) | 503 | 503 | 405 | 405 | 405 | 405 | 405 | 405 |
| 11 | `/bpjstkoklokem/` | `monitoring:dashboard` | Login Monitoring + izin eksplisit (akses/ekspor/kelola_draft) | 503 | 200 | 302 | 302 | 302 | 302 | 302 | 302 |
| 12 | `/bpjstkoklokem/masuk/` | `monitoring:masuk` | Login Monitoring + izin eksplisit (akses/ekspor/kelola_draft) | 200 | 302 | 200 | 200 | 200 | 200 | 200 | 200 |
| 13 | `/bpjstkoklokem/keluar/` | `monitoring:keluar` | Login Monitoring + izin eksplisit (akses/ekspor/kelola_draft) | 405 | 405 | 405 | 405 | 405 | 405 | 405 | 405 |
| 14 | `/bpjstkoklokem/ekspor/` | `monitoring:ekspor` | Login Monitoring + izin eksplisit (akses/ekspor/kelola_draft) | 503 | 200 | 302 | 302 | 302 | 302 | 302 | 302 |
| 15 | `/bpjstkoklokem/download-semua-formulir/` | `monitoring:ekspor_semua` | Login Monitoring + izin eksplisit (akses/ekspor/kelola_draft) | 503 | 200 | 302 | 302 | 302 | 302 | 302 | 302 |
| 16 | `/bpjstkoklokem/download-semua-formulir/mulai/` | `monitoring:ekspor_semua_mulai` | Login Monitoring + izin eksplisit (akses/ekspor/kelola_draft) | 503 | 405 | 302 | 302 | 302 | 302 | 302 | 302 |
| 17 | `/bpjstkoklokem/ekspor/mulai/` | `monitoring:ekspor_mulai` | Login Monitoring + izin eksplisit (akses/ekspor/kelola_draft) | 503 | 405 | 302 | 302 | 302 | 302 | 302 | 302 |
| 18 | `/bpjstkoklokem/ekspor/data/` | `monitoring:ekspor_data` | Login Monitoring + izin eksplisit (akses/ekspor/kelola_draft) | 503 | 404 | 302 | 302 | 302 | 302 | 302 | 302 |
| 19 | `/bpjstkoklokem/ekspor/lapor/` | `monitoring:ekspor_lapor` | Login Monitoring + izin eksplisit (akses/ekspor/kelola_draft) | 503 | 405 | 302 | 302 | 302 | 302 | 302 | 302 |
| 20 | `/bpjstkoklokem/kanwil/<int:wilayah_id>/` | `monitoring:kanwil` | Login Monitoring + izin eksplisit (akses/ekspor/kelola_draft) | 503 | 200 | 302 | 302 | 302 | 302 | 302 | 302 |
| 21 | `/bpjstkoklokem/kanwil/<int:wilayah_id>/cabang/<int:kantor_id>/` | `monitoring:cabang` | Login Monitoring + izin eksplisit (akses/ekspor/kelola_draft) | 503 | 200 | 302 | 302 | 302 | 302 | 302 | 302 |
| 22 | `/bpjstkoklokem/kanwil/<int:wilayah_id>/belum-terpetakan/` | `monitoring:cabang_belum_terpetakan` | Login Monitoring + izin eksplisit (akses/ekspor/kelola_draft) | 503 | 200 | 302 | 302 | 302 | 302 | 302 | 302 |
| 23 | `/bpjstkoklokem/draft/<str:sumber>/<str:objek_id>/hapus/` | `monitoring:draft_hapus` | Login Monitoring + izin eksplisit (akses/ekspor/kelola_draft) | 503 | 404 | 302 | 302 | 302 | 302 | 302 | 302 |
| 24 | `/bpjstkoklokem/draft/<str:sumber>/<str:objek_id>/pulihkan/` | `monitoring:draft_pulihkan` | Login Monitoring + izin eksplisit (akses/ekspor/kelola_draft) | 503 | 404 | 302 | 302 | 302 | 302 | 302 | 302 |
| 25 | `/faskes/api/kantor/` | `faskes:api_kantor` | API pemilih (publik saat OFF) / klasifikasi: SSO + izin eksplisit | 503 | 400 | 400 | 400 | 400 | 400 | 400 | 403 |
| 26 | `/faskes/api/faskes/` | `faskes:api_faskes` | API pemilih (publik saat OFF) / klasifikasi: SSO + izin eksplisit | 503 | 400 | 400 | 400 | 400 | 400 | 400 | 403 |
| 27 | `/faskes/klasifikasi/` | `faskes:daftar_klasifikasi` | API pemilih (publik saat OFF) / klasifikasi: SSO + izin eksplisit | 503 | 503 | 404 | 404 | 404 | 404 | 404 | 403 |
| 28 | `/faskes/<int:pk>/klasifikasi/` | `faskes:klasifikasi` | API pemilih (publik saat OFF) / klasifikasi: SSO + izin eksplisit | 503 | 503 | 404 | 404 | 404 | 404 | 404 | 403 |
| 29 | `/plkb/baru/` | `plkb:baru` | PLKB: per browser / SSO + RBAC | 503 | 200 | 200 | 200 | 200 | 200 | 200 | 403 |
| 30 | `/plkb/api/kantor/` | `plkb:api_kantor` | PLKB: per browser / SSO + RBAC | 503 | 400 | 400 | 400 | 400 | 400 | 400 | 403 |
| 31 | `/plkb/<uuid:pk>/` | `plkb:detail` | PLKB: per browser / SSO + RBAC | 503 | 404 | 404 | 302 | 404 | 302 | 404 | 403 |
| 32 | `/plkb/<uuid:pk>/formulir/` | `plkb:formulir` | PLKB: per browser / SSO + RBAC | 503 | 404 | 404 | 200 | 404 | 200 | 404 | 403 |
| 33 | `/plkb/<uuid:pk>/hasil/` | `plkb:hasil` | PLKB: per browser / SSO + RBAC | 503 | 404 | 404 | 200 | 404 | 200 | 404 | 403 |
| 34 | `/plkb/<uuid:pk>/pdf/` | `plkb:pdf` | PLKB: per browser / SSO + RBAC | 503 | 404 | 404 | 302 | 404 | 302 | 404 | 403 |
| 35 | `/kredensial/<int:pk>/pratama/` | `pratama:formulir` | Pengajuan Pratama (sama) | 503 | 404 | 404 | 404 | 404 | 404 | 404 | 403 |
| 36 | `/kredensial/<int:pk>/pratama/hasil/` | `pratama:hasil` | Pengajuan Pratama (sama) | 503 | 404 | 404 | 404 | 404 | 404 | 404 | 403 |
| 37 | `/kredensial/<int:pk>/pratama/pdf/` | `pratama:pdf` | Pengajuan Pratama (sama) | 503 | 404 | 404 | 404 | 404 | 404 | 404 | 403 |
| 38 | `/kredensial/<int:pk>/pratama/rekap-sip/simpan/` | `pratama:simpan_rekap_sip` | Pengajuan Pratama (sama) | 503 | 404 | 404 | 404 | 404 | 404 | 404 | 403 |
| 39 | `/kredensial/<int:pk>/pratama/rekap-sip/upload/` | `pratama:upload_rekap_sip` | Pengajuan Pratama (sama) | 503 | 404 | 404 | 404 | 404 | 404 | 404 | 403 |
| 40 | `/kredensial/<int:pk>/legalitas/dokumen/bukti/<slug:jenis>/upload/` | `documents:upload_bukti` | Dokumen privat pengajuan (sama) | 503 | 404 | 404 | 405 | 404 | 405 | 404 | 403 |
| 41 | `/kredensial/<int:pk>/legalitas/dokumen/<int:dok>/baca-sip/` | `documents:baca_sip` | Dokumen privat pengajuan (sama) | 503 | 404 | 404 | 405 | 404 | 405 | 404 | 403 |
| 42 | `/kredensial/<int:pk>/legalitas/dokumen/<slug:jenis>/upload/` | `documents:upload` | Dokumen privat pengajuan (sama) | 503 | 404 | 404 | 405 | 404 | 405 | 404 | 403 |
| 43 | `/kredensial/<int:pk>/legalitas/dokumen/<int:dok>/ganti/` | `documents:ganti` | Dokumen privat pengajuan (sama) | 503 | 404 | 404 | 405 | 404 | 405 | 404 | 403 |
| 44 | `/kredensial/<int:pk>/legalitas/dokumen/<int:dok>/proses/` | `documents:proses` | Dokumen privat pengajuan (sama) | 503 | 404 | 404 | 405 | 404 | 405 | 404 | 403 |
| 45 | `/kredensial/<int:pk>/legalitas/dokumen/<int:dok>/konfirmasi/` | `documents:konfirmasi` | Dokumen privat pengajuan (sama) | 503 | 404 | 404 | 405 | 404 | 405 | 404 | 403 |
| 46 | `/kredensial/<int:pk>/legalitas/dokumen/<int:dok>/unduh/` | `documents:unduh` | Dokumen privat pengajuan (sama) | 503 | 404 | 404 | 404 | 404 | 404 | 404 | 403 |
| 47 | `/kredensial/<int:pk>/sdm/` | `sdm:sdm` | SDM pengajuan (sama) | 503 | 404 | 404 | 200 | 404 | 200 | 404 | 403 |
| 48 | `/kredensial/<int:pk>/sdm/review/` | `sdm:review` | SDM pengajuan (sama) | 503 | 404 | 404 | 302 | 404 | 302 | 404 | 403 |
| 49 | `/kredensial/<int:pk>/sdm/rekap-sip/upload/` | `sdm:upload_rekap_sip` | SDM pengajuan (sama) | 503 | 404 | 404 | 405 | 404 | 405 | 404 | 403 |
| 50 | `/kredensial/<int:pk>/sdm/rekap-sip/simpan/` | `sdm:simpan_rekap_sip` | SDM pengajuan (sama) | 503 | 404 | 404 | 405 | 404 | 405 | 404 | 403 |
| 51 | `/kredensial/<int:pk>/sdm/rekap-sip/<int:dok>/baca-teks/` | `sdm:baca_teks_rekap_sip` | SDM pengajuan (sama) | 503 | 404 | 404 | 405 | 404 | 405 | 404 | 403 |
| 52 | `/kredensial/<int:pk>/sdm/dokumen/upload/` | `sdm:upload` | SDM pengajuan (sama) | 503 | 404 | 404 | 405 | 404 | 405 | 404 | 403 |
| 53 | `/kredensial/<int:pk>/sdm/dokumen/<int:dok>/proses/` | `sdm:proses` | SDM pengajuan (sama) | 503 | 404 | 404 | 405 | 404 | 405 | 404 | 403 |
| 54 | `/kredensial/<int:pk>/sdm/dokumen/<int:dok>/keluarkan/` | `sdm:keluarkan` | SDM pengajuan (sama) | 503 | 404 | 404 | 405 | 404 | 405 | 404 | 403 |
| 55 | `/kredensial/<int:pk>/sdm/kandidat/` | `sdm:kandidat` | SDM pengajuan (sama) | 503 | 404 | 404 | 405 | 404 | 405 | 404 | 403 |
| 56 | `/kredensial/<int:pk>/sdm/kandidat/tambah/` | `sdm:tambah` | SDM pengajuan (sama) | 503 | 404 | 404 | 405 | 404 | 405 | 404 | 403 |
| 57 | `/kredensial/<int:pk>/sdm/kandidat/<int:kandidat>/hapus/` | `sdm:hapus` | SDM pengajuan (sama) | 503 | 404 | 404 | 405 | 404 | 405 | 404 | 403 |
| 58 | `/kredensial/<int:pk>/sdm/kandidat/<int:kandidat>/pulihkan/` | `sdm:pulihkan` | SDM pengajuan (sama) | 503 | 404 | 404 | 405 | 404 | 405 | 404 | 403 |
| 59 | `/kredensial/<int:pk>/sdm/duplikat/gabung/` | `sdm:gabung` | SDM pengajuan (sama) | 503 | 404 | 404 | 405 | 404 | 405 | 404 | 403 |
| 60 | `/kredensial/<int:pk>/sdm/duplikat/pisah/` | `sdm:pisah` | SDM pengajuan (sama) | 503 | 404 | 404 | 405 | 404 | 405 | 404 | 403 |
| 61 | `/kredensial/<int:pk>/sdm/kembali-tahap-1/` | `sdm:kembali_tahap_1` | SDM pengajuan (sama) | 503 | 404 | 404 | 405 | 404 | 405 | 404 | 403 |
| 62 | `/kredensial/<int:pk>/sarana-prasarana/` | `sarpras:sarpras` | Sarpras pengajuan (sama) | 503 | 404 | 404 | 200 | 404 | 200 | 404 | 403 |
| 63 | `/kredensial/<int:pk>/aspek-lainnya/` | `aspek_lainnya:aspek_lainnya` | Aspek lain pengajuan (sama) | 503 | 404 | 404 | 200 | 404 | 200 | 404 | 403 |
| 64 | `/kredensial/<int:pk>/dokumen-akhir/generate/` | `export_pdf:generate` | Export/PDF bertanda tangan (sama) | 503 | 404 | 404 | 405 | 404 | 405 | 404 | 403 |
| 65 | `/kredensial/<int:pk>/dokumen-akhir/v<int:versi>/unduh/` | `export_pdf:unduh` | Export/PDF bertanda tangan (sama) | 503 | 404 | 404 | 404 | 404 | 404 | 404 | 403 |
| 66 | `/kredensial/<int:pk>/dokumen-akhir/v<int:versi>/bertanda-tangan/upload/` | `export_pdf:upload_ttd` | Export/PDF bertanda tangan (sama) | 503 | 404 | 404 | 405 | 404 | 405 | 404 | 403 |
| 67 | `/kredensial/<int:pk>/dokumen-akhir/v<int:versi>/bertanda-tangan/r<int:revisi>/unduh/` | `export_pdf:unduh_ttd` | Export/PDF bertanda tangan (sama) | 503 | 404 | 404 | 404 | 404 | 404 | 404 | 403 |
| 68 | `/` | `kredensial:dashboard` | Pengajuan RS/Pratama: per browser (cookie plkk_pemilik) / SSO + RBAC KC | 503 | 200 | 200 | 200 | 200 | 200 | 200 | 403 |
| 69 | `/kredensial/baru/` | `kredensial:baru` | Pengajuan RS/Pratama: per browser (cookie plkk_pemilik) / SSO + RBAC KC | 503 | 200 | 200 | 200 | 200 | 200 | 200 | 403 |
| 70 | `/kredensial/<int:pk>/` | `kredensial:detail` | Pengajuan RS/Pratama: per browser (cookie plkk_pemilik) / SSO + RBAC KC | 503 | 404 | 404 | 200 | 404 | 200 | 404 | 403 |
| 71 | `/kredensial/<int:pk>/hapus/` | `kredensial:hapus` | Pengajuan RS/Pratama: per browser (cookie plkk_pemilik) / SSO + RBAC KC | 503 | 503 | 404 | 404 | 404 | 404 | 404 | 403 |
| 72 | `/kredensial/<int:pk>/identitas/` | `kredensial:identitas` | Pengajuan RS/Pratama: per browser (cookie plkk_pemilik) / SSO + RBAC KC | 503 | 404 | 404 | 200 | 404 | 200 | 404 | 403 |
| 73 | `/kredensial/<int:pk>/legalitas/` | `kredensial:legalitas` | Pengajuan RS/Pratama: per browser (cookie plkk_pemilik) / SSO + RBAC KC | 503 | 404 | 404 | 200 | 404 | 200 | 404 | 403 |
| 74 | `/kredensial/<int:pk>/review/` | `kredensial:review` | Pengajuan RS/Pratama: per browser (cookie plkk_pemilik) / SSO + RBAC KC | 503 | 404 | 404 | 200 | 404 | 200 | 404 | 403 |

Total pola URL: 74. Kode: 200 OK, 302 alih ke login/halaman lain, 403 ditolak izin, 404 tidak ditemukan/bukan milik, 405 metode GET tidak diizinkan (rute POST-saja), 503 pemeliharaan.
