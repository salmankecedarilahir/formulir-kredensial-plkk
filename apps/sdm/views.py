"""Halaman Aspek SDM dan aksi daftar dokter. Semua URL bersarang di bawah kredensial:

    /kredensial/<pk>/sdm/                               halaman SDM + Simpan Draft / Simpan & Lanjutkan.
                                                        Credential baru: Rekap SIP Dokter + jumlah dokter + Ya/Tidak
                                                        (sdm_jumlah.html). Credential lama (punya daftar dokter):
                                                        daftar dokter + Verifikasi Tahap 1/2 (sdm.html)
    /kredensial/<pk>/sdm/rekap-sip/upload/              upload Rekap SIP Dokter: Template Excel diimpor ke tabel rekap,
                                                        PDF/gambar disimpan sebagai lampiran (RS; Pratama punya rute sendiri)
    /kredensial/<pk>/sdm/rekap-sip/template-excel/      unduh Template_Rekap_SIP_Dokter.xlsx (RS dan Pratama)
    /kredensial/<pk>/sdm/rekap-sip/<dok>/baca-teks/     ekstraksi teks opsional Rekap SIP (informasi pendukung)
    /kredensial/<pk>/sdm/review/                        Review Final (GET) + KONFIRMASI DAFTAR DOKTER FINAL (POST)
    /kredensial/<pk>/sdm/dokumen/upload/                upload daftar dokter (+ ekstraksi/OCR lokal)
    /kredensial/<pk>/sdm/dokumen/<dok>/proses/          jalankan ulang ekstraksi (dokumen tanpa kandidat)
    /kredensial/<pk>/sdm/dokumen/<dok>/keluarkan/       keluarkan dokumen dari daftar (file tetap disimpan)
    /kredensial/<pk>/sdm/kandidat/                      simpan perubahan tabel kandidat (+ konfirmasi Tahap 1)
    /kredensial/<pk>/sdm/kandidat/tambah/               tambah dokter manual
    /kredensial/<pk>/sdm/kandidat/<kandidat>/hapus/     tandai kandidat bukan dokter
    /kredensial/<pk>/sdm/kandidat/<kandidat>/pulihkan/  pulihkan kandidat yang dihapus/digabung
    /kredensial/<pk>/sdm/duplikat/gabung/               gabungkan pasangan duplikat
    /kredensial/<pk>/sdm/duplikat/pisah/                tetap pisah
    /kredensial/<pk>/sdm/kembali-tahap-1/               kembali ke Verifikasi Tahap 1

Kepemilikan selalu dari URL: kandidat/dokumen dicari dengan pk DAN kredensial di URL
(lain -> 404); id kandidat pada body POST hanya dicari di antara kandidat kredensial ini.
Nilai kredensial pada body POST tidak pernah dibaca. Tanpa autentikasi pengguna (aplikasi demo).
"""

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views import View

from apps.accounts.aktor import aktor_untuk
from apps.documents.forms import UploadDokumenForm
from apps.documents.models import SLUG_BUKTI, Dokumen, JenisDokumen, StatusEkstraksi, StatusProses, TipeFile
from apps.documents.services import PESAN_OCR_GAGAL, DokumenError, sedang_diproses
from apps.kredensial.steps import susun_langkah
from apps.kredensial.views import (
    AKSI_DRAFT,
    AKSI_LANJUT,
    AKSI_SIMPAN,
    _ambil_kredensial,
    simpan_otomatis,
    simpan_satu_tombol,
    tolak_bila_formulir_terkunci,
)
from apps.scoring import sdm as aturan

from . import excel_rekap, katalog, rekap, services
from .forms import (
    ID_FORM_KANDIDAT,
    ID_FORM_REKAP,
    ID_FORM_SDM,
    JUMLAH_BARIS_BARU,
    AspekSDMForm,
    AspekSDMJumlahForm,
    BarisRekapForm,
    KandidatForm,
)
from .models import DokterRekapSIP, JawabanSDM, KandidatDokter, LogDaftarDokter, StatusDaftarDokter, StatusKandidat

AKSI_SIMPAN_KANDIDAT = "simpan"
AKSI_KONFIRMASI_TAHAP_1 = "konfirmasi_tahap_1"
PREFIX_UPLOAD = "daftar"
PREFIX_UPLOAD_REKAP = "rekap"


def _kembali(kredensial, anchor="daftar-dokter"):
    return redirect(f"{reverse('sdm:sdm', args=[kredensial.pk])}#{anchor}")


def _ambil_kandidat(kredensial, pk):
    return get_object_or_404(KandidatDokter.objects.select_related("dokumen"), pk=pk, kredensial=kredensial)


def _ambil_dokumen(kredensial, dok):
    return get_object_or_404(
        kredensial.dokumen.select_related("kredensial"), pk=dok, jenis=JenisDokumen.DAFTAR_DOKTER_AKTIF
    )


def _jumlah_halaman_pdf(dokumen):
    """Jumlah halaman PDF di storage (untuk peringatan halaman yang tidak dibaca OCR), atau None."""
    if dokumen.tipe_file != "PDF":
        return 1
    try:
        from pypdf import PdfReader

        with dokumen.file.open("rb") as berkas:
            return len(PdfReader(berkas, strict=False).pages)
    except Exception:  # noqa: BLE001 - hanya informasi tampilan
        return None


def _panel_dokumen(dokumen, jumlah_kandidat, bisa_diedit):
    hasil = dokumen.ekstraksi_terakhir
    total = _jumlah_halaman_pdf(dokumen)
    dibaca = hasil.jumlah_halaman if hasil else None
    berhasil = hasil is not None and hasil.status == StatusEkstraksi.BERHASIL
    return {
        "dokumen": dokumen,
        "ekstraksi": hasil,
        "berhasil": berhasil,
        "gagal": hasil is not None and hasil.status == StatusEkstraksi.GAGAL,
        "catatan_parser": (hasil.field_terparsing.get("catatan") or []) if berhasil else [],
        "jumlah_kandidat": jumlah_kandidat.get(dokumen.pk, 0),
        "halaman_total": total,
        "halaman_terpotong": bool(total and dibaca and total > dibaca),
        "bisa_proses": bisa_diedit
        and not sedang_diproses(dokumen)  # PROCESSING yang terputus boleh diproses ulang
        and not jumlah_kandidat.get(dokumen.pk, 0),
    }


def _ringkasan_tampilan(ringkasan):
    """Pisahkan hitungan UI; data sumber, snapshot, dan aturan nilai tetap sama."""
    if ringkasan is None:
        return None
    resmi = sum(ringkasan["per_spesialisasi"].values())
    return {
        **ringkasan,
        "dokter_spesialis_resmi": resmi,
        "dokter_lainnya_tampilan": ringkasan["dokter_lainnya"] + ringkasan["dokter_spesialis"] - resmi,
    }


def _baris_spesialis(ringkasan):
    """17 baris dokter spesialis resmi: jumlah sebenarnya, Ada/Tidak, nilai."""
    baris = []
    for kode, label in katalog.SPESIALISASI_RESMI:
        jumlah = ringkasan["per_spesialisasi"][kode] if ringkasan else None
        nilai, status, keterangan = aturan.nilai_ada(jumlah)
        baris.append({"kode": kode, "label": label, "jumlah": jumlah, "nilai": nilai, "keterangan": keterangan})
    return baris


def _kelompok_nilai(hasil):
    """Subtotal per kelompok untuk ringkasan E (dihitung dari HasilNilaiSDM, bukan di template)."""
    nama_tk = {n for n, _ in katalog.TENAGA_KESEHATAN_MANUAL}
    nama_lain = {n for n, _ in katalog.TENAGA_LAINNYA}
    nama_sertifikasi = {n for n, _ in katalog.SERTIFIKASI}
    kelompok = [
        ("Jumlah dokter umum", lambda b: b.kode == "jumlah_dokter_umum", 2),
        ("Dokter spesialis (17 kategori resmi)", lambda b: b.kode.startswith("spesialis_"), len(katalog.SPESIALISASI_RESMI)),
        ("Tenaga kesehatan lain (butir 3-8)", lambda b: b.kode in nama_tk, len(nama_tk)),
        ("Tenaga lainnya", lambda b: b.kode in nama_lain, len(nama_lain)),
        ("Sertifikasi", lambda b: b.kode in nama_sertifikasi, len(nama_sertifikasi)),
    ]
    hasil_kelompok = []
    for label, cocok, maks in kelompok:
        butir = [b for b in hasil.butir if cocok(b)]
        final = all(b.final for b in butir)
        perlu = any(b.status == aturan.STATUS_PERLU_KONFIRMASI for b in butir)
        hasil_kelompok.append(
            {
                "label": label,
                "nilai": sum(b.nilai for b in butir) if final else None,
                "maks": maks,
                "status": aturan.STATUS_FINAL if final else (aturan.STATUS_PERLU_KONFIRMASI if perlu else aturan.STATUS_BELUM_LENGKAP),
                "keterangan": "; ".join(b.keterangan for b in butir if b.status == aturan.STATUS_PERLU_KONFIRMASI),
            }
        )
    return hasil_kelompok


def render_sdm(
    request, kredensial, *, form=None, form_kandidat=None, form_tambah=None, form_upload=None, form_rekap=None, status=200
):
    """Render halaman Aspek SDM (dipakai juga oleh aksi agar error tampil tanpa kehilangan isian)."""
    aspek = services.aspek_sdm(kredensial)
    if not aspek.memakai_daftar_dokter:
        return render_sdm_jumlah(
            request, kredensial, aspek, form=form, form_upload=form_upload, form_rekap=form_rekap, status=status
        )
    status_daftar = aspek.status_daftar_dokter
    tahap_1_terbuka = kredensial.formulir_bisa_diedit and status_daftar == StatusDaftarDokter.TAHAP_1

    semua_kandidat = list(
        KandidatDokter.objects.filter(kredensial=kredensial).select_related("dokumen", "digabung_ke", "diubah_oleh")
    )
    dipakai = [k for k in semua_kandidat if k.dipakai]
    jumlah_per_dokumen = {}
    for k in dipakai:
        if k.dokumen_id:
            jumlah_per_dokumen[k.dokumen_id] = jumlah_per_dokumen.get(k.dokumen_id, 0) + 1
    dokumen = list(services.dokumen_daftar_dokter(kredensial))
    duplikat = services.duplikat_belum_diputuskan(kredensial, dipakai) if status_daftar == StatusDaftarDokter.TAHAP_1 else []
    id_duplikat = {k.pk for d in duplikat for k in (d.a, d.b)}

    form_kandidat = form_kandidat or {}
    baris_kandidat = [
        {
            "k": k,
            "form": form_kandidat.get(k.pk) or KandidatForm.untuk_kandidat(k),
            "duplikat": k.pk in id_duplikat,
        }
        for k in dipakai
    ]

    if form is None:
        form = AspekSDMForm(kredensial=kredensial, aspek=aspek)
    ringkasan_final = services.ringkasan_final(aspek)
    hasil = services.evaluasi_sdm(kredensial, aspek=aspek, ringkasan=ringkasan_final)
    nilai_butir = {b.kode: b for b in hasil.butir}

    def _manual(item, nomor_awal=1):
        return [(nomor, form[nama], nilai_butir[nama]) for nomor, (nama, _) in enumerate(item, start=nomor_awal)]

    sudah_diproses = bool(dokumen) and all(
        d.status_proses not in (StatusProses.UPLOADED, StatusProses.PROCESSING) for d in dokumen
    )
    lewat_tahap_1 = status_daftar != StatusDaftarDokter.TAHAP_1
    final = status_daftar == StatusDaftarDokter.FINAL
    alur = [
        ("Upload", bool(dokumen) or lewat_tahap_1),
        ("Status OCR", sudah_diproses or lewat_tahap_1),
        ("Kandidat", bool(semua_kandidat)),
        ("Verifikasi Tahap 1", lewat_tahap_1),
        ("Review Final", final),
        ("Konfirmasi Tahap 2", final),
    ]

    context = {
        "kredensial": kredensial,
        "aspek": aspek,
        "langkah": susun_langkah(kredensial, aktif="sdm"),
        "status_daftar": status_daftar,
        "StatusDaftarDokter": StatusDaftarDokter,
        "tahap_1_terbuka": tahap_1_terbuka,
        "dokumen": [_panel_dokumen(d, jumlah_per_dokumen, tahap_1_terbuka) for d in dokumen],
        "histori_dokumen": list(services.dokumen_daftar_dokter(kredensial, current=False)),
        "baris_kandidat": baris_kandidat,
        "kandidat_tidak_dipakai": [k for k in semua_kandidat if not k.dipakai],
        "duplikat": duplikat,
        "masalah_tahap_1": services.masalah_tahap_1(kredensial, kandidat=semua_kandidat, dokumen=dokumen, duplikat=duplikat)
        if tahap_1_terbuka
        else [],
        "ringkasan_kerja": _ringkasan_tampilan(services.hitung_ringkasan(k for k in dipakai if k.status_aktif)),
        "snapshot_tahap_1": aspek.verifikasi_tahap_1,
        "daftar_final": aspek.daftar_final,
        "ringkasan_final": _ringkasan_tampilan(ringkasan_final),
        "alur": alur,
        "nilai_umum": nilai_butir["jumlah_dokter_umum"],
        "baris_spesialis": _baris_spesialis(ringkasan_final),
        "form": form,
        "manual_tenaga_kesehatan": _manual(katalog.TENAGA_KESEHATAN_MANUAL, katalog.NOMOR_AWAL_TENAGA_KESEHATAN_MANUAL),
        "manual_tenaga_lainnya": _manual(katalog.TENAGA_LAINNYA),
        "manual_sertifikasi": _manual(katalog.SERTIFIKASI),
        "hasil_nilai": hasil,
        "kelompok_nilai": _kelompok_nilai(hasil),
        "LABEL_STATUS": aturan.LABEL_STATUS,
        "STATUS_FINAL": aturan.STATUS_FINAL,
        "STATUS_PERLU_KONFIRMASI": aturan.STATUS_PERLU_KONFIRMASI,
        "PESAN_UMUM_KONFIRMASI": services.PESAN_JUMLAH_UMUM_KONFIRMASI,
        "form_tambah": form_tambah or KandidatForm(prefix="baru"),
        "form_upload": form_upload or UploadDokumenForm(prefix=PREFIX_UPLOAD),
        "log": list(LogDaftarDokter.objects.filter(kredensial=kredensial).select_related("oleh")[:15]),
        "ID_FORM_SDM": ID_FORM_SDM,
        "ID_FORM_KANDIDAT": ID_FORM_KANDIDAT,
        "AKSI_SIMPAN": AKSI_SIMPAN,
        "AKSI_DRAFT": AKSI_DRAFT,
        "AKSI_SIMPAN_KANDIDAT": AKSI_SIMPAN_KANDIDAT,
        "AKSI_KONFIRMASI_TAHAP_1": AKSI_KONFIRMASI_TAHAP_1,
        "PESAN_OCR_GAGAL": PESAN_OCR_GAGAL,
        "KATEGORI_SPESIALIS": katalog.DOKTER_SPESIALIS,
        "SPESIALISASI_LAINNYA": katalog.SPESIALISASI_LAINNYA,
    }
    return render(request, "sdm/sdm.html", context, status=status)


def _panel_rekap(dokumen):
    """Tampilan satu dokumen Rekap SIP Dokter (status baca teks bersifat informasi pendukung)."""
    if dokumen is None:
        return None
    hasil = dokumen.ekstraksi_terakhir
    berhasil = hasil is not None and hasil.status == StatusEkstraksi.BERHASIL
    return {
        "dokumen": dokumen,
        "ekstraksi": hasil,
        "berhasil": berhasil,
        "gagal": hasil is not None and hasil.status == StatusEkstraksi.GAGAL,
        "catatan": (hasil.field_terparsing.get("catatan") or []) if berhasil else [],
        "halaman_total": _jumlah_halaman_pdf(dokumen),
        "bisa_baca": not sedang_diproses(dokumen),  # PROCESSING yang terputus boleh dibaca ulang
    }


LABEL_KELOMPOK_BARU = {
    "Dokter spesialis (17 kategori resmi)": "Dokter spesialis",
    "Tenaga kesehatan lain (butir 3-8)": "Tenaga kesehatan lain",
}


def _form_rekap(kredensial, baris, data=None):
    """Form tabel Rekap SIP Dokter: satu form per baris + JUMLAH_BARIS_BARU baris kosong untuk tambah manual."""
    return {
        "baris": [(b, BarisRekapForm.untuk_baris(b, data)) for b in baris],
        "baru": [BarisRekapForm(data, prefix=f"baru{i}") for i in range(JUMLAH_BARIS_BARU)],
    }


def _sertifikasi_dengan_bukti(kredensial, form, aspek):
    """(field, panel bukti) per butir sertifikasi: upload sertifikat tampil bila jawaban Ya (tanpa OCR)."""
    ada = services.bukti_sertifikasi(kredensial)
    hasil = []
    for nama, _ in katalog.SERTIFIKASI:
        jenis = services.JENIS_BUKTI_SERTIFIKASI[nama]
        if form.is_bound:
            ya = form.data.get(form.add_prefix(nama)) == JawabanSDM.YA
        else:
            ya = getattr(aspek, nama) == JawabanSDM.YA
        hasil.append((form[nama], {
            "label": JenisDokumen(jenis).label,
            "dokumen": ada.get(nama),
            "slug": SLUG_BUKTI[jenis],
            "url_upload": reverse("documents:upload_bukti", args=[kredensial.pk, SLUG_BUKTI[jenis]]),
            "tampil": ya or nama in ada,
        }))
    return hasil


def render_sdm_jumlah(request, kredensial, aspek, *, form=None, form_upload=None, form_rekap=None, status=200):
    """Halaman Aspek SDM untuk credential baru: Rekap SIP Dokter + jumlah dokter + Ya/Tidak (tanpa daftar dokter)."""
    if form is None:
        form = AspekSDMJumlahForm(kredensial=kredensial, aspek=aspek)
    hasil = services.evaluasi_sdm(kredensial, aspek=aspek)
    nilai_butir = {b.kode: b for b in hasil.butir}
    kelompok = [{**g, "label": LABEL_KELOMPOK_BARU.get(g["label"], g["label"])} for g in _kelompok_nilai(hasil)]

    context = {
        "kredensial": kredensial,
        "aspek": aspek,
        "langkah": susun_langkah(kredensial, aktif="sdm"),
        "form": form,
        "bisa_diedit": kredensial.formulir_bisa_diedit,
        **konteks_rekap(
            request, kredensial, dikonfirmasi_pada=aspek.rekap_dikonfirmasi_pada, form_rekap=form_rekap,
            form_upload=form_upload,
        ),
        "field_dokter_umum": form[katalog.FIELD_JUMLAH_DOKTER_UMUM],
        "nilai_umum": nilai_butir["jumlah_dokter_umum"],
        "field_spesialis": [(label, form[katalog.FIELD_JUMLAH_SPESIALIS[kode]]) for kode, label in katalog.SPESIALISASI_RESMI],
        "manual_tenaga_kesehatan": [form[nama] for nama, _ in katalog.TENAGA_KESEHATAN_MANUAL],
        "manual_tenaga_lainnya": [form[nama] for nama, _ in katalog.TENAGA_LAINNYA],
        "manual_sertifikasi": _sertifikasi_dengan_bukti(kredensial, form, aspek),
        "maks_byte": settings.DOKUMEN_UKURAN_MAKS_BYTE,
        "hasil_nilai": hasil,
        "kelompok_nilai": kelompok,
        "LABEL_STATUS": aturan.LABEL_STATUS,
        "STATUS_FINAL": aturan.STATUS_FINAL,
        "STATUS_PERLU_KONFIRMASI": aturan.STATUS_PERLU_KONFIRMASI,
        "PESAN_UMUM_KONFIRMASI": services.PESAN_JUMLAH_UMUM_KONFIRMASI,
        "ID_FORM_SDM": ID_FORM_SDM,
        "AKSI_SIMPAN": AKSI_SIMPAN,
        "AKSI_DRAFT": AKSI_DRAFT,
    }
    return render(request, "sdm/sdm_jumlah.html", context, status=status)


def konteks_rekap(request, kredensial, *, dikonfirmasi_pada, form_rekap=None, form_upload=None):
    """Konteks template sdm/_rekap_sip.html (Aspek SDM RS dan Formulir Pratama)."""
    dokumen_rekap = services.rekap_sip_current(kredensial)
    baris = rekap.baris_rekap(kredensial)
    return {
        "rekap": _panel_rekap(dokumen_rekap),
        "rekap_excel": dokumen_rekap is not None and dokumen_rekap.tipe_file == TipeFile.XLSX,
        "histori_rekap": list(
            Dokumen.objects.filter(kredensial=kredensial, jenis=JenisDokumen.REKAP_SIP_DOKTER, is_current=False)
            .select_related("diupload_oleh")
            .order_by("-diganti_pada", "-pk")
        ),
        "form_upload": form_upload or UploadDokumenForm(prefix=PREFIX_UPLOAD_REKAP, izinkan_xlsx=True),
        # SIP pada Aspek Legalitas = lampiran bukti (tanpa OCR); ditampilkan sebagai tautan untuk pemeriksaan petugas.
        "sip_legalitas": list(
            Dokumen.objects.filter(kredensial=kredensial, jenis=JenisDokumen.SIP, is_current=True).order_by("diupload_pada", "pk")
        ),
        "baris_rekap": baris,
        "form_rekap": form_rekap or _form_rekap(kredensial, baris),
        "rekap_dikonfirmasi": bool(dikonfirmasi_pada and baris),
        "masalah_rekap": rekap.masalah_rekap(baris) if baris else [],
        "ringkasan_rekap": rekap.hitung_jumlah(baris) if baris else None,
        "ringkasan_jenis_rekap": excel_rekap.ringkasan(baris) if baris else None,
        "url_template_rekap": reverse("sdm:template_rekap_sip", args=[kredensial.pk]),
        "MAKS_DOKTER_EXCEL": excel_rekap.MAKS_DOKTER,
        "MAKS_MB_EXCEL": excel_rekap.UKURAN_MAKS_BYTE // (1024 * 1024),
        "MAKS_BYTE_EXCEL": excel_rekap.UKURAN_MAKS_BYTE,
        "MODE_TAMBAH": rekap.MODE_TAMBAH,
        "MODE_GANTI": rekap.MODE_GANTI,
        "ID_FORM_REKAP": ID_FORM_REKAP,
    }


class SDMView(View):
    """Halaman Aspek SDM.

      - "Simpan Draft"       : pilihan manual boleh belum lengkap; daftar dokter boleh belum final.
      - "Simpan & Lanjutkan" : semua pilihan manual wajib, daftar dokter FINAL, jumlah dokter umum
                               memiliki aturan nilai (bukan 6 atau 0). Nilai Aspek (a) dihitung dan
                               dicatat; status kredensial tidak berubah; lanjut ke halaman Aspek
                               Sarana dan Prasarana.
    """

    def get(self, request, pk):
        kredensial = _ambil_kredensial(pk)
        terkunci = tolak_bila_formulir_terkunci(request, kredensial)
        if terkunci:
            return terkunci
        return render_sdm(request, kredensial)

    def post(self, request, pk):
        kredensial = _ambil_kredensial(pk)
        terkunci = tolak_bila_formulir_terkunci(request, kredensial)
        if terkunci:
            return terkunci

        aksi = request.POST.get("aksi")
        if aksi == AKSI_SIMPAN:
            halaman = simpan_satu_tombol(
                request,
                lambda lengkap: self._simpan(request, kredensial, lengkap),
                nama="Data SDM",
                render_halaman=lambda form: render_sdm(request, kredensial, form=form),
            )
            if halaman is not None:
                return halaman
            messages.success(request, services.PESAN_SDM_LANJUT)
            return redirect("sarpras:sarpras", pk=kredensial.pk)

        lanjut = aksi == AKSI_LANJUT
        form = self._simpan(request, kredensial, lanjut)
        if form.errors:
            messages.error(
                request,
                "Data SDM belum disimpan. Lengkapi semua isian dan periksa pesan yang bertanda salah."
                if lanjut
                else "Draft SDM belum disimpan. Periksa pesan yang bertanda salah.",
            )
            return render_sdm(request, kredensial, form=form)

        if lanjut:
            messages.success(request, services.PESAN_SDM_LANJUT)
            return redirect("sarpras:sarpras", pk=kredensial.pk)
        if not simpan_otomatis(request):
            messages.success(request, "Draft SDM berhasil disimpan.")
        return redirect("sdm:sdm", pk=kredensial.pk)

    def _simpan(self, request, kredensial, lengkap):
        """Validasi lalu simpan pilihan (dan jumlah dokter pada alur input jumlah). Tersimpan bila tanpa error."""
        aspek = services.aspek_sdm(kredensial)
        jumlah_baru = not aspek.memakai_daftar_dokter
        form_kelas = AspekSDMJumlahForm if jumlah_baru else AspekSDMForm
        form = form_kelas(request.POST, kredensial=kredensial, aspek=aspek, lengkap=lengkap)
        if form.is_valid():
            try:
                services.simpan_aspek_sdm(
                    kredensial,
                    form.jawaban(),
                    oleh=aktor_untuk(request),
                    lengkap=lengkap,
                    jumlah=form.jumlah() if jumlah_baru else None,
                )
            except services.SDMTidakValid as exc:  # lapis kedua: aturan dicek ulang di service
                for nama, pesan in exc.errors.items():
                    form.add_error(nama if nama in form.fields else None, pesan)
            except services.SDMError as exc:
                form.add_error(None, str(exc))
        return form


class ReviewFinalView(View):
    """Review Final (Verifikasi Tahap 2): ringkasan + tabel dokter dari snapshot Tahap 1, lalu
    KONFIRMASI DAFTAR DOKTER FINAL. Setelah final, halaman ini menampilkan daftar final."""

    def _render(self, request, kredensial, aspek):
        snapshot = aspek.daftar_final or aspek.verifikasi_tahap_1
        baris = list(snapshot.dokter.select_related("dokumen", "digabung_ke"))
        dihitung = [b for b in baris if b.dihitung]
        ringkasan = services.hitung_ringkasan(dihitung)
        nilai, status_nilai, keterangan = aturan.nilai_jumlah_dokter_umum(ringkasan["dokter_umum"])
        context = {
            "kredensial": kredensial,
            "langkah": susun_langkah(kredensial, aktif="sdm"),
            "aspek": aspek,
            "snapshot": snapshot,
            "final": aspek.daftar_final_id is not None,
            "dihitung": dihitung,
            "tidak_dihitung": [b for b in baris if not b.dihitung],
            "ringkasan": _ringkasan_tampilan(ringkasan),
            "baris_spesialis": _baris_spesialis(ringkasan),
            "nilai_umum": {"nilai": nilai, "status": status_nilai, "keterangan": keterangan},
            "LABEL_STATUS": aturan.LABEL_STATUS,
            "STATUS_PERLU_KONFIRMASI": aturan.STATUS_PERLU_KONFIRMASI,
            "PESAN_UMUM_KONFIRMASI": services.PESAN_JUMLAH_UMUM_KONFIRMASI,
            "bisa_diedit": kredensial.formulir_bisa_diedit,
        }
        return render(request, "sdm/review_final.html", context)

    def get(self, request, pk):
        kredensial = _ambil_kredensial(pk)
        aspek = services.aspek_sdm(kredensial)
        if not aspek.memakai_daftar_dokter:  # credential baru tidak memakai daftar dokter
            return redirect("sdm:sdm", pk=kredensial.pk)
        if aspek.status_daftar_dokter == StatusDaftarDokter.TAHAP_1:
            messages.warning(request, "Review Final tersedia setelah Verifikasi Tahap 1 dikonfirmasi.")
            return _kembali(kredensial)
        return self._render(request, kredensial, aspek)

    def post(self, request, pk):
        kredensial = _ambil_kredensial(pk)
        terkunci = tolak_bila_formulir_terkunci(request, kredensial)
        if terkunci:
            return terkunci
        try:
            services.konfirmasi_final(kredensial, tahap_1=request.POST.get("tahap_1", ""), oleh=aktor_untuk(request))
        except services.SDMError as exc:
            messages.error(request, str(exc))
            aspek = services.aspek_sdm(kredensial)
            if aspek.status_daftar_dokter == StatusDaftarDokter.TAHAP_1:
                return _kembali(kredensial)
            return redirect("sdm:review", pk=kredensial.pk)
        messages.success(
            request,
            "Daftar dokter FINAL berhasil dikonfirmasi. Jumlah dokter dihitung dari daftar ini. "
            "Lengkapi pilihan SDM lainnya lalu tekan Simpan.",
        )
        return _kembali(kredensial, "tenaga-kesehatan")


PESAN_BUKAN_ALUR_LAMA = (
    "Aksi daftar dokter hanya untuk kredensial lama yang sudah memakai daftar dokter. "
    "Kredensial ini memakai Rekap SIP Dokter dan input jumlah dokter."
)


class _AksiSDMView(View):
    http_method_names = ["post"]
    # Aksi daftar dokter/kandidat/verifikasi adalah alur LAMA: tidak boleh dipakai pada kredensial yang memakai alur
    # baru (Rekap SIP + jumlah), karena mode ditentukan dari data dan satu aksi saja akan memindahkan kredensial ke alur lama.
    hanya_alur_lama = True

    def dispatch(self, request, pk, **kwargs):
        self.kredensial = _ambil_kredensial(pk)
        terkunci = tolak_bila_formulir_terkunci(request, self.kredensial)
        if terkunci and request.method == "POST":
            return terkunci
        if request.method == "POST" and self.hanya_alur_lama and not services.aspek_sdm(self.kredensial).memakai_daftar_dokter:
            messages.error(request, PESAN_BUKAN_ALUR_LAMA)
            return redirect("sdm:sdm", pk=self.kredensial.pk)
        return super().dispatch(request, pk, **kwargs)


def _pesan_ekstraksi(request, hasil, kandidat):
    if hasil.status != StatusEkstraksi.BERHASIL:
        messages.warning(request, f"{hasil.pesan or PESAN_OCR_GAGAL} Tambahkan dokter secara manual dari dokumen asli.")
    elif kandidat:
        messages.success(
            request,
            f"{len(kandidat)} kandidat dokter terbaca. Hasil OCR belum final: periksa dan koreksi pada "
            "Verifikasi Tahap 1.",
        )
    else:
        messages.warning(request, "Teks terbaca, tetapi tidak ada baris dokter yang dikenali. Tambahkan dokter secara manual.")


def _kembali_rekap(kredensial):
    return redirect(f"{reverse('sdm:sdm', args=[kredensial.pk])}#rekap-sip")


MIME_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
MAKS_GALAT_TAMPIL = 50


class TemplateRekapExcelView(View):
    """Unduh Template_Rekap_SIP_Dokter.xlsx (kosong, tanpa contoh data) untuk RS dan Formulir Pratama."""

    http_method_names = ["get"]

    def get(self, request, pk):
        _ambil_kredensial(pk, semua_formulir=True)  # kredensial harus ada; akses tetap lewat middleware yang sama
        respons = HttpResponse(excel_rekap.template_bytes(), content_type=MIME_XLSX)
        respons["Content-Disposition"] = f'attachment; filename="{excel_rekap.NAMA_FILE_TEMPLATE}"'
        respons["Cache-Control"] = "no-store, private"
        respons["X-Content-Type-Options"] = "nosniff"
        return respons


class UploadRekapSipView(_AksiSDMView):
    """Upload Rekap SIP Dokter: Template Excel diimpor ke tabel rekap; PDF/gambar hanya lampiran (tanpa ekstraksi)."""

    hanya_alur_lama = False

    def post(self, request, pk):
        return upload_rekap(
            request, self.kredensial, kembali=lambda: _kembali_rekap(self.kredensial),
            render_halaman=lambda form: render_sdm(request, self.kredensial, form_upload=form),
            teks_konfirmasi="Konfirmasi rekap & isi jumlah dokter",
        )


def upload_rekap(request, kredensial, *, kembali, render_halaman, teks_konfirmasi):
    """Upload file rekap (RS dan Formulir Pratama). Excel (Template Rekap SIP Dokter) mengisi tabel rekap: bila tabel sudah
    berisi, `mode_impor` (tambah/ganti) wajib dipilih. Kesalahan isi ditampilkan per nomor baris Excel dan tidak ada yang
    disimpan. PDF/gambar disimpan sebagai lampiran. `kembali()` = redirect ke tabel rekap, `render_halaman(form)` =
    halaman dengan galat."""
    form = UploadDokumenForm(request.POST, request.FILES, prefix=PREFIX_UPLOAD_REKAP, izinkan_xlsx=True)
    if not form.is_valid():
        messages.error(request, "Rekap SIP Dokter belum diupload. Periksa pesan pada kolom upload.")
        return render_halaman(form)
    berkas = form.cleaned_data["berkas"]
    excel = form.info_file.tipe_file == TipeFile.XLSX
    try:
        if excel:
            mode = request.POST.get(f"{PREFIX_UPLOAD_REKAP}-mode_impor") or None
            dokumen, data, _ = rekap.impor_excel(kredensial, berkas, mode=mode, oleh=aktor_untuk(request))
        else:
            dokumen = services.upload_rekap_sip(kredensial=kredensial, berkas=berkas, oleh=aktor_untuk(request))
    except ValidationError as exc:  # lapis kedua validasi file
        form.add_error("berkas", exc)
        return render_halaman(form)
    except excel_rekap.ImporExcelTidakValid as exc:
        for pesan in exc.kesalahan[:MAKS_GALAT_TAMPIL]:
            form.add_error("berkas", pesan)
        if exc.total > MAKS_GALAT_TAMPIL:
            form.add_error("berkas", f"... dan {exc.total - MAKS_GALAT_TAMPIL} kesalahan lain.")
        messages.error(request, f"{exc} Tidak ada data yang disimpan. Perbaiki baris yang disebut lalu upload lagi.")
        return render_halaman(form)
    except rekap.PerluPilihanImpor as exc:
        form.add_error("berkas", str(exc))
        messages.error(request, str(exc))
        return render_halaman(form)
    except rekap.SudahDiimpor as exc:
        messages.info(request, str(exc))
        return kembali()
    except (services.SDMError, DokumenError) as exc:
        messages.error(request, str(exc))
        return kembali()
    if excel:
        hari_ini = timezone.localdate()
        kedaluwarsa = sum(1 for d in data if d.berlaku_sampai < hari_ini)
        info = f" {kedaluwarsa} SIP sudah kedaluwarsa (ditandai pada tabel)." if kedaluwarsa else ""
        messages.success(
            request,
            f"File {dokumen.nama_file_asli} diimpor: {len(data)} dokter (baris Excel {data[0].baris}-{data[-1].baris}).{info} "
            f"Periksa tabel terhadap dokumen SIP asli, lalu tekan {teks_konfirmasi}. Import Excel bukan verifikasi "
            "keaslian SIP.",
        )
    else:
        messages.success(request, f"Rekap SIP Dokter {dokumen.nama_file_asli} berhasil diupload sebagai lampiran.")
    return kembali()


class SimpanRekapView(_AksiSDMView):
    """Simpan koreksi tabel Rekap SIP Dokter; tombol kedua sekaligus Konfirmasi rekap & isi jumlah dokter."""

    hanya_alur_lama = False

    def post(self, request, pk):
        if services.aspek_sdm(self.kredensial).memakai_daftar_dokter:
            messages.error(request, services.PESAN_ALUR_DAFTAR_LAMA)
            return redirect("sdm:sdm", pk=self.kredensial.pk)
        hasil = simpan_rekap(request, self.kredensial, render_halaman=lambda form_rekap: render_sdm(
            request, self.kredensial, form_rekap=form_rekap))
        if hasil == REKAP_DIKONFIRMASI:
            messages.success(request, "Rekap SIP Dokter dikonfirmasi. Jumlah dokter terisi dari rekap.")
            return redirect(f"{reverse('sdm:sdm', args=[self.kredensial.pk])}#jumlah-dokter")
        return hasil or _kembali_rekap(self.kredensial)


REKAP_DIKONFIRMASI = "dikonfirmasi"


def simpan_rekap(request, kredensial, *, render_halaman):
    """Simpan koreksi tabel rekap dari POST (RS dan Formulir Pratama); aksi "konfirmasi" sekaligus mengonfirmasi.

    Mengembalikan REKAP_DIKONFIRMASI (pemanggil memberi pesan dan redirect), response halaman (`render_halaman(form)`
    untuk baris tidak valid), atau None (pesan sudah diberikan; pemanggil kembali ke tabel rekap).
    """
    konfirmasi = request.POST.get("aksi") == "konfirmasi"
    # Hanya baris milik kredensial ini yang dibaca dari POST; prefix baris lain diabaikan.
    baris = rekap.baris_rekap(kredensial)
    form_rekap = _form_rekap(kredensial, baris, request.POST)
    terkirim = [(b, f) for b, f in form_rekap["baris"] if f"r{b.pk}-nama" in request.POST]
    if not all(f.is_valid() for _, f in terkirim) or not all(f.is_valid() for f in form_rekap["baru"]):
        messages.error(request, "Rekap belum disimpan. Periksa baris yang bertanda salah.")
        return render_halaman(form_rekap)
    try:
        jumlah = rekap.simpan_baris(
            kredensial,
            ubah=[(b, f.data_baris()) for b, f in terkirim if not f.cleaned_data["hapus"]],
            hapus=[b for b, f in terkirim if f.cleaned_data["hapus"]],
            tambah=[f.data_baris() for f in form_rekap["baru"] if not f.kosong()],
            oleh=aktor_untuk(request),
        )
        if konfirmasi:
            rekap.konfirmasi(kredensial, oleh=aktor_untuk(request))
    except services.SDMTidakValid as exc:
        messages.error(request, "Rekap belum dapat dikonfirmasi: " + " ".join(exc.errors.get("__all__", [])))
        return None
    except services.SDMError as exc:
        messages.error(request, str(exc))
        return None
    if konfirmasi:
        return REKAP_DIKONFIRMASI
    messages.success(request, f"Perubahan rekap disimpan ({jumlah} baris berubah).")
    return None


class BacaTeksRekapSipView(_AksiSDMView):
    hanya_alur_lama = False

    """Ekstraksi teks opsional (informasi pendukung). Gagal/OCR nonaktif bukan masalah: rekap tetap sah."""

    def post(self, request, pk, dok):
        dokumen = get_object_or_404(
            self.kredensial.dokumen.select_related("kredensial"), pk=dok, jenis=JenisDokumen.REKAP_SIP_DOKTER
        )
        try:
            hasil = services.ekstrak_teks_rekap_sip(dokumen, paksa_ocr=request.POST.get("paksa_ocr") == "1")
        except (services.SDMError, DokumenError) as exc:
            messages.error(request, str(exc))
        else:
            if hasil.status == StatusEkstraksi.BERHASIL:
                catatan = f" {hasil.pesan}" if hasil.pesan else ""
                messages.info(request, f"Teks Rekap SIP Dokter terbaca (hanya informasi pendukung).{catatan}")
            else:
                messages.warning(
                    request,
                    f"Teks tidak terbaca otomatis: {hasil.pesan or PESAN_OCR_GAGAL} Tidak masalah: rekap tetap tersimpan "
                    "dan diperiksa manual dari dokumen asli.",
                )
        return _kembali_rekap(self.kredensial)


class UploadDaftarDokterView(_AksiSDMView):
    def post(self, request, pk):
        form = UploadDokumenForm(request.POST, request.FILES, prefix=PREFIX_UPLOAD)
        if not form.is_valid():
            messages.error(request, "File belum diupload. Periksa pesan pada kolom upload.")
            return render_sdm(request, self.kredensial, form_upload=form)
        try:
            dokumen = services.upload_daftar_dokter(
                kredensial=self.kredensial, berkas=form.cleaned_data["berkas"], oleh=aktor_untuk(request)
            )
            hasil, kandidat = services.proses_daftar_dokter(dokumen, oleh=aktor_untuk(request))
        except ValidationError as exc:  # lapis kedua validasi file
            form.add_error("berkas", exc)
            return render_sdm(request, self.kredensial, form_upload=form)
        except (services.SDMError, DokumenError) as exc:
            messages.error(request, str(exc))
            return _kembali(self.kredensial)
        messages.info(request, f"File {dokumen.nama_file_asli} berhasil diupload.")
        _pesan_ekstraksi(request, hasil, kandidat)
        return _kembali(self.kredensial)


class ProsesDaftarDokterView(_AksiSDMView):
    def post(self, request, pk, dok):
        dokumen = _ambil_dokumen(self.kredensial, dok)
        try:
            hasil, kandidat = services.proses_daftar_dokter(
                dokumen, oleh=aktor_untuk(request), paksa_ocr=request.POST.get("paksa_ocr") == "1"
            )
        except services.SDMError as exc:
            messages.error(request, str(exc))
            return _kembali(self.kredensial)
        _pesan_ekstraksi(request, hasil, kandidat)
        return _kembali(self.kredensial)


class KeluarkanDokumenView(_AksiSDMView):
    def post(self, request, pk, dok):
        dokumen = _ambil_dokumen(self.kredensial, dok)
        try:
            jumlah = services.keluarkan_dokumen(dokumen, oleh=aktor_untuk(request))
        except services.SDMError as exc:
            messages.error(request, str(exc))
            return _kembali(self.kredensial)
        messages.success(
            request,
            f"Dokumen {dokumen.nama_file_asli} dikeluarkan dari daftar ({jumlah} kandidat ditandai dihapus). "
            "File tetap tersimpan sebagai histori.",
        )
        return _kembali(self.kredensial)


class SimpanKandidatView(_AksiSDMView):
    """Simpan perubahan tabel kandidat; tombol kedua sekaligus Konfirmasi Verifikasi Tahap 1."""

    def post(self, request, pk):
        konfirmasi = request.POST.get("aksi") == AKSI_KONFIRMASI_TAHAP_1
        aspek = services.aspek_sdm(self.kredensial)
        if aspek.status_daftar_dokter != StatusDaftarDokter.TAHAP_1:
            messages.error(request, services.PESAN_TERKUNCI_TAHAP_1)
            return _kembali(self.kredensial)

        # Hanya kandidat milik kredensial ini yang dibaca dari POST; field kandidat lain diabaikan.
        kandidat = list(KandidatDokter.objects.filter(kredensial=self.kredensial, status=StatusKandidat.DIPAKAI))
        forms_ = {k.pk: KandidatForm.untuk_kandidat(k, request.POST) for k in kandidat}
        terkirim = {k.pk for k in kandidat if f"k{k.pk}-nama" in request.POST}
        tidak_valid = [pk_ for pk_ in terkirim if not forms_[pk_].is_valid()]
        if tidak_valid:
            messages.error(request, "Perubahan kandidat belum disimpan. Periksa baris yang bertanda salah.")
            return render_sdm(request, self.kredensial, form_kandidat=forms_)
        perubahan = [(k, forms_[k.pk].cleaned_data) for k in kandidat if k.pk in terkirim]
        try:
            jumlah = services.simpan_perubahan_kandidat(self.kredensial, perubahan, oleh=aktor_untuk(request))
        except services.SDMError as exc:
            messages.error(request, str(exc))
            return _kembali(self.kredensial)
        if not konfirmasi:
            messages.success(request, f"Perubahan kandidat disimpan ({jumlah} baris berubah).")
            return _kembali(self.kredensial, "kandidat")
        try:
            services.konfirmasi_tahap_1(self.kredensial, oleh=aktor_untuk(request))
        except services.SDMTidakValid as exc:
            messages.error(request, "Verifikasi Tahap 1 belum dapat dikonfirmasi: " + " ".join(exc.errors.get("__all__", [])))
            return _kembali(self.kredensial, "kandidat")
        except services.SDMError as exc:
            messages.error(request, str(exc))
            return _kembali(self.kredensial)
        messages.success(request, "Verifikasi Tahap 1 dikonfirmasi. Periksa Review Final lalu konfirmasi daftar dokter final.")
        return redirect("sdm:review", pk=self.kredensial.pk)


class TambahDokterView(_AksiSDMView):
    def post(self, request, pk):
        form = KandidatForm(request.POST, prefix="baru")
        if not form.is_valid():
            messages.error(request, "Dokter belum ditambahkan. Periksa isian.")
            return render_sdm(request, self.kredensial, form_tambah=form)
        try:
            kandidat = services.tambah_dokter_manual(self.kredensial, form.cleaned_data, oleh=aktor_untuk(request))
        except services.SDMError as exc:
            messages.error(request, str(exc))
            return _kembali(self.kredensial)
        messages.success(request, f"{kandidat.nama} ditambahkan secara manual.")
        return _kembali(self.kredensial, "kandidat")


class HapusKandidatView(_AksiSDMView):
    def post(self, request, pk, kandidat):
        obj = _ambil_kandidat(self.kredensial, kandidat)
        try:
            services.hapus_kandidat(self.kredensial, obj, oleh=aktor_untuk(request))
        except services.SDMError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, f"{obj.nama} ditandai bukan dokter / salah baca (dapat dipulihkan).")
        return _kembali(self.kredensial, "kandidat")


class PulihkanKandidatView(_AksiSDMView):
    def post(self, request, pk, kandidat):
        obj = _ambil_kandidat(self.kredensial, kandidat)
        try:
            services.pulihkan_kandidat(self.kredensial, obj, oleh=aktor_untuk(request))
        except services.SDMError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, f"{obj.nama} dipulihkan ke daftar kandidat.")
        return _kembali(self.kredensial, "kandidat")


def _pasangan_dari_post(request, kredensial):
    """Dua kandidat dari POST, hanya dicari di antara kandidat milik kredensial di URL (lain -> 404)."""
    try:
        a, b = int(request.POST.get("a", "")), int(request.POST.get("b", ""))
    except ValueError as exc:
        raise Http404("Kandidat tidak ditemukan.") from exc
    return _ambil_kandidat(kredensial, a), _ambil_kandidat(kredensial, b)


class GabungDuplikatView(_AksiSDMView):
    def post(self, request, pk):
        a, b = _pasangan_dari_post(request, self.kredensial)
        pertahankan = request.POST.get("pertahankan")
        if pertahankan not in (str(a.pk), str(b.pk)):
            messages.error(request, "Pilih data yang dipertahankan sebelum menggabungkan.")
            return _kembali(self.kredensial, "duplikat")
        dipertahankan, digabung = (a, b) if pertahankan == str(a.pk) else (b, a)
        try:
            services.gabungkan_duplikat(self.kredensial, dipertahankan=dipertahankan, digabung=digabung, oleh=aktor_untuk(request))
        except services.SDMError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, f"{digabung.nama} digabung ke {dipertahankan.nama} (tidak dihitung dua kali).")
        return _kembali(self.kredensial, "duplikat")


class TetapPisahView(_AksiSDMView):
    def post(self, request, pk):
        a, b = _pasangan_dari_post(request, self.kredensial)
        try:
            services.tetap_pisah(self.kredensial, a, b, oleh=aktor_untuk(request))
        except services.SDMError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, f"{a.nama} dan {b.nama} ditandai sebagai dokter berbeda.")
        return _kembali(self.kredensial, "duplikat")


class KembaliTahap1View(_AksiSDMView):
    def post(self, request, pk):
        try:
            services.kembali_ke_tahap_1(self.kredensial, oleh=aktor_untuk(request))
        except services.SDMError as exc:
            messages.error(request, str(exc))
        else:
            messages.warning(
                request,
                "Kembali ke Verifikasi Tahap 1. Snapshot sebelumnya tetap tersimpan; daftar dokter harus "
                "dikonfirmasi ulang (Tahap 1 dan Tahap 2) sebelum dipakai untuk perhitungan SDM.",
            )
        return _kembali(self.kredensial, "kandidat")

