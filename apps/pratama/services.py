from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from apps.faskes import klasifikasi
from apps.faskes.models import Faskes, JenisFaskes
from apps.kredensial import services as kredensial_services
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
    Draft faskes baru (dasar FASKES_BARU): entrinya selalu BELUM_DIVERIFIKASI (CHECK constraint), jenis dari pengguna.
    """
    master = kredensial.faskes.jenis_faskes
    if kredensial.dasar_formulir in (klasifikasi.DASAR_NAMA, klasifikasi.DASAR_FASKES_BARU):
        return master in (JenisFaskes.BELUM_DIVERIFIKASI, kredensial.jenis_faskes_snapshot)
    return master == kredensial.jenis_faskes_snapshot


def jenis_sah(kredensial):
    """Jenis snapshot dapat dipakai Formulir Pratama: empat jenis Pratama, atau faskes baru berjenis Rumah Sakit yang
    pengguna konfirmasi memakai Formulir Pratama (sama dengan CHECK constraint kredensial_pratama_jenis_valid)."""
    return kredensial.jenis_faskes_snapshot in katalog.JENIS or (
        kredensial.dasar_formulir == klasifikasi.DASAR_FASKES_BARU
        and kredensial.jenis_faskes_snapshot == JenisFaskes.RUMAH_SAKIT
    )


def label_jenis(kredensial):
    """Label jenis untuk tampilan/PDF: label pilihan formulir Pratama, atau "Rumah sakit" (faskes baru) yang tidak ada di
    pilihan Jenis formulir Pratama sehingga tidak pernah ditandai sebagai salah satu pilihan itu."""
    return katalog.JENIS.get(kredensial.jenis_faskes_snapshot) or JenisFaskes(kredensial.jenis_faskes_snapshot).label


def boleh_edit(kredensial):
    return (aktif() and kredensial.jenis_formulir == "PRATAMA"
            and jenis_sah(kredensial)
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
    sebelum = (record.identitas, record.jawaban, record.selesai)
    record.identitas, record.jawaban = form.data_simpan()
    record.selesai = lengkap
    record.revisi += 1
    record.disimpan_oleh = user
    record.full_clean()
    record.save()
    if kredensial.status == StatusKredensial.DRAFT:
        kredensial.status = StatusKredensial.IN_PROGRESS
        kredensial.save(update_fields=["status", "updated_at"])
    elif sebelum != (record.identitas, record.jawaban, record.selesai):
        # Sama dengan section RS: data berubah setelah PDF resmi dibuat -> kembali "Sedang diisi" (export ulang).
        kredensial_services.tandai_data_berubah(kredensial)
    return form, True
