"""Halaman Aspek Lainnya: /kredensial/<pk>/aspek-lainnya/

Kepemilikan selalu dari URL (kredensial dicari dengan pk di URL; lain -> 404). Nilai
kredensial atau skor pada body POST tidak pernah dibaca; hanya kode jawaban per butir.
Tanpa autentikasi pengguna (aplikasi demo).
"""

from django.contrib import messages
from django.shortcuts import redirect, render
from django.views import View

from apps.accounts.aktor import aktor_untuk
from apps.kredensial.steps import susun_langkah
from apps.kredensial.views import (
    AKSI_LANJUT,
    AKSI_SIMPAN,
    _ambil_kredensial,
    simpan_satu_tombol,
    tolak_bila_formulir_terkunci,
)
from apps.scoring import aspek_lainnya as aturan

from . import katalog, services
from .forms import ID_FORM_ASPEK_LAINNYA, AspekLainnyaForm
from .models import LogAspekLainnya


def _baris_tampilan(form, hasil):
    """Satu baris per butir: field radio dipasangkan dengan pilihan katalog (label + nilai) dan nilai tersimpan."""
    nilai_butir = {b.kode: b for b in hasil.butir}
    return [
        {
            "butir": butir,
            "field": form[butir.kode],
            # urutan subwidget = urutan pilihan katalog (choices dibangun dari katalog)
            "pilihan": list(zip(form[butir.kode].subwidgets, butir.pilihan)),
            "nilai": nilai_butir[butir.kode],
        }
        for butir in katalog.SEMUA_BUTIR
    ]


def render_aspek_lainnya(request, kredensial, *, form=None, status=200):
    aspek = services.aspek_lainnya(kredensial)
    if form is None:
        form = AspekLainnyaForm(aspek=aspek)
    hasil = services.evaluasi_aspek_lainnya(aspek=aspek)  # dari jawaban TERSIMPAN, dihitung di server
    context = {
        "kredensial": kredensial,
        "aspek": aspek,
        "langkah": susun_langkah(kredensial, aktif="lainnya"),
        "form": form,
        "baris": _baris_tampilan(form, hasil),
        "hasil_nilai": hasil,
        "jumlah_belum_dijawab": len(aspek.belum_dijawab()),
        "jumlah_butir": len(katalog.ITEM),
        "log": list(LogAspekLainnya.objects.filter(kredensial=kredensial).select_related("oleh")[:10]),
        "STATUS_PERLU_KONFIRMASI": aturan.STATUS_PERLU_KONFIRMASI,
        "ID_FORM_ASPEK_LAINNYA": ID_FORM_ASPEK_LAINNYA,
        "AKSI_SIMPAN": AKSI_SIMPAN,
    }
    return render(request, "aspek_lainnya/aspek_lainnya.html", context, status=status)


class AspekLainnyaView(View):
    """Isi Aspek Lainnya.

      - "Simpan Draft"       : boleh belum lengkap; nilai c tidak dicatat.
      - "Simpan & Lanjutkan" : semua butir wajib dijawab; Nilai Aspek (c) dihitung ulang di server dan
                               dicatat; status kredensial tidak berubah; lanjut ke halaman Review.
    Aksi yang tidak dikenal dianggap Simpan Draft.
    """

    def get(self, request, pk):
        kredensial = _ambil_kredensial(pk)
        terkunci = tolak_bila_formulir_terkunci(request, kredensial)
        if terkunci:
            return terkunci
        return render_aspek_lainnya(request, kredensial)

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
                nama="Data Aspek Lainnya",
                render_halaman=lambda form: render_aspek_lainnya(request, kredensial, form=form),
            )
            if halaman is not None:
                return halaman
            messages.success(request, services.PESAN_LANJUT)
            return redirect("kredensial:review", pk=kredensial.pk)

        lanjut = aksi == AKSI_LANJUT
        form = self._simpan(request, kredensial, lanjut)
        if form.errors:
            messages.error(
                request,
                "Data Aspek Lainnya belum disimpan. Jawab semua butir dan periksa pesan yang bertanda salah."
                if lanjut
                else "Draft Aspek Lainnya belum disimpan. Periksa pesan yang bertanda salah.",
            )
            return render_aspek_lainnya(request, kredensial, form=form)

        if lanjut:
            messages.success(request, services.PESAN_LANJUT)
            return redirect("kredensial:review", pk=kredensial.pk)
        messages.success(request, "Draft Aspek Lainnya berhasil disimpan.")
        return redirect("aspek_lainnya:aspek_lainnya", pk=kredensial.pk)

    def _simpan(self, request, kredensial, lengkap):
        """Validasi lalu simpan jawaban bila valid. Tersimpan bila form tanpa error."""
        aspek = services.aspek_lainnya(kredensial)
        form = AspekLainnyaForm(request.POST, aspek=aspek, lengkap=lengkap)
        if form.is_valid():
            try:
                services.simpan_aspek_lainnya(kredensial, form.jawaban(), oleh=aktor_untuk(request), lengkap=lengkap)
            except services.AspekLainnyaTidakValid as exc:  # lapis kedua: aturan dicek ulang di service
                for kode, pesan in exc.errors.items():
                    form.add_error(kode if kode in form.fields else None, pesan)
            except services.AspekLainnyaError as exc:
                form.add_error(None, str(exc))
        return form
