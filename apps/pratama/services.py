from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from apps.faskes import klasifikasi
from apps.faskes.models import Faskes, JenisFaskes
from apps.kredensial.models import Kredensial, StatusKredensial
from . import katalog
from .forms import FormulirPratamaForm
from .models import FormulirPratama


def aktif():
    return bool(settings.KLASIFIKASI_FASKES_AKTIF and settings.FORMULIR_PRATAMA_AKTIF)


def klasifikasi_konsisten(kredensial):
    """Klasifikasi master tidak bertentangan dengan jenis yang dipakai draft ini.

    Draft dari klasifikasi resmi: master harus tetap sama dengan snapshot. Draft dari nama faskes (dasar NAMA): master
    boleh masih BELUM_DIVERIFIKASI; begitu diklasifikasikan resmi, harus sama dengan jenis snapshot, bila tidak form dikunci.
    """
    master = kredensial.faskes.jenis_faskes
    if kredensial.dasar_formulir == klasifikasi.DASAR_NAMA:
        return master in (JenisFaskes.BELUM_DIVERIFIKASI, kredensial.jenis_faskes_snapshot)
    return master == kredensial.jenis_faskes_snapshot


def boleh_edit(kredensial):
    return (aktif() and kredensial.jenis_formulir == "PRATAMA"
            and kredensial.jenis_faskes_snapshot in katalog.JENIS
            and klasifikasi_konsisten(kredensial)
            and kredensial.formulir_bisa_diedit)


@transaction.atomic
def simpan(*, pk, data, lengkap, user):
    # Lock order follows creation/classification: master first, then credential/form.
    faskes_id = Kredensial.objects.values_list("faskes_id", flat=True).get(pk=pk)
    faskes = Faskes.objects.select_for_update().get(pk=faskes_id)
    kredensial = Kredensial.objects.select_for_update().get(pk=pk)
    kredensial.faskes = faskes
    if not boleh_edit(kredensial):
        raise PermissionDenied("Formulir tidak aktif, terkunci, atau klasifikasi berubah. Hasil historis tetap tersedia.")
    record = FormulirPratama.objects.select_for_update().get(kredensial=kredensial)
    if record.versi_katalog != katalog.VERSI:
        raise ValidationError("Versi katalog berubah; penyimpanan ditolak.")
    form = FormulirPratamaForm(data, kredensial=kredensial, lengkap=lengkap)
    if not form.is_valid():
        return form, False
    if form.cleaned_data["revisi"] != record.revisi:
        form.add_error(None, "Data telah disimpan pada tab lain. Muat ulang sebelum mengubah jawaban.")
        return form, False
    record.identitas, record.jawaban = form.data_simpan()
    record.selesai = lengkap
    record.revisi += 1
    record.disimpan_oleh = user
    record.full_clean()
    record.save()
    if kredensial.status == StatusKredensial.DRAFT:
        kredensial.status = StatusKredensial.IN_PROGRESS
        kredensial.save(update_fields=["status", "updated_at"])
    return form, True
