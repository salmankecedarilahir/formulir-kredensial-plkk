"""Penyimpanan file dokumen kredensial.

Dokumen (izin operasional, SIP, dst.) bersifat sensitif: disimpan di MEDIA_ROOT
(folder storage/, tidak masuk Git) TANPA URL publik. File hanya dapat dibaca
lewat view unduh yang wajib login admin dan memeriksa kepemilikan kredensial.
Folder dibuat otomatis saat file pertama disimpan.
"""

import uuid

from django.core.files.storage import FileSystemStorage


class PenyimpananDokumenPrivat(FileSystemStorage):
    """FileSystemStorage di MEDIA_ROOT tanpa URL publik.

    Lokasi sengaja tidak di-hardcode agar mengikuti settings.MEDIA_ROOT (dan
    `override_settings(MEDIA_ROOT=...)` pada test). Izin file/folder dibatasi
    ke pemilik proses (diabaikan sebagian oleh Windows, tidak masalah).
    """

    def __init__(self):
        super().__init__(file_permissions_mode=0o600, directory_permissions_mode=0o700)

    def url(self, name):
        raise NotImplementedError("Dokumen tidak memiliki URL publik; unduh lewat view yang wajib login admin.")


_penyimpanan = PenyimpananDokumenPrivat()


def penyimpanan_dokumen():
    """Callable untuk FileField(storage=...) agar migrasi tidak menyimpan path absolut."""
    return _penyimpanan


def nama_file_internal(subfolder, ekstensi):
    """Nama file di storage: <subfolder>/<uuid>.<ekstensi>.

    Nama file dari user TIDAK PERNAH dipakai sebagai nama file di disk (hanya
    disimpan sebagai metadata tampilan), sehingga path traversal maupun nama
    berbahaya tidak mungkin terbawa ke storage. Ekstensi berasal dari tipe file
    hasil deteksi isi, bukan dari nama file.
    """
    return f"{subfolder}/{uuid.uuid4().hex}.{ekstensi}"
