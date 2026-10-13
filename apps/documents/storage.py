"""Penyimpanan file dokumen kredensial.

Dokumen (izin operasional, SIP, dst.) bersifat sensitif: disimpan di MEDIA_ROOT
(folder storage/, tidak masuk Git) TANPA URL publik. File hanya dapat dibaca
lewat view unduh yang wajib login admin dan memeriksa kepemilikan kredensial.
Folder dibuat otomatis saat file pertama disimpan.
"""

import mimetypes
import uuid

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import FileSystemStorage, Storage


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


def _galat_tidak_ditemukan(exc):
    """True bila `exc` adalah BlobNotFoundError (dikenali dari nama kelas agar SDK tidak wajib diimport di sini)."""
    return any(kelas.__name__ == "BlobNotFoundError" for kelas in type(exc).__mro__)


class PenyimpananBlobPrivat(Storage):
    """Storage dokumen di Vercel Blob **PRIVATE** (deployment demo; filesystem Vercel tidak persisten).

    - Selalu `access="private"`: tidak ada URL publik (`url()` ditolak); unduhan hanya lewat view admin aplikasi
      yang membaca isi file dari storage lalu menyajikannya (`documents:unduh`, `export_pdf:unduh*`).
    - Nama logis tidak berubah: `generated_pdf/<uuid>.pdf`, `signed_pdf/<uuid>.pdf`, `legalitas/...`,
      `daftar_dokter/...` dipakai apa adanya sebagai pathname Blob (UUID, tanpa nama dari user).
    - Operasi yang dipakai proyek: save, open/read, delete, exists, size. `path()` tidak ada (NotImplementedError):
      pemanggil yang butuh path lokal (OCR) menyalin ke file sementara (documents.services.berkas_lokal).
    - Galat SDK dipetakan ke OSError / FileNotFoundError (jalur galat yang sudah ditangani service dan view),
      pesannya hanya memuat nama kelas galat: tidak pernah token, URL berotorisasi, atau isi file.
    - Autentikasi: SDK Python membaca token statis `BLOB_READ_WRITE_TOKEN` dari environment (SDK Python tidak
      mendukung OIDC). Token tidak pernah dibaca/ditulis oleh kelas ini.

    `pabrik_klien` (opsional) menyediakan klien pengganti (test); klien harus context manager dengan
    put/get/head/delete seperti `vercel.blob.BlobClient`.
    """

    def __init__(self, pabrik_klien=None):
        self._pabrik_klien = pabrik_klien

    def _klien(self):
        if self._pabrik_klien is not None:
            return self._pabrik_klien()
        from vercel.blob import BlobClient  # impor malas: paket hanya wajib bila DOKUMEN_STORAGE=blob

        return BlobClient()

    def get_available_name(self, name, max_length=None):
        # Nama selalu UUID unik dari nama_file_internal(); tidak perlu round-trip jaringan untuk mencari nama bebas.
        return str(name).replace("\\", "/")

    def _save(self, name, content):
        data = b"".join(content.chunks())  # gagal membaca sumber -> OSError apa adanya, belum ada yang terkirim
        tipe = mimetypes.guess_type(name)[0] or "application/octet-stream"
        try:
            with self._klien() as klien:
                klien.put(name, data, access="private", content_type=tipe, add_random_suffix=False, overwrite=False)
        except Exception as exc:  # noqa: BLE001 - dipetakan ke OSError agar jalur galat storage existing berlaku
            raise OSError(f"Penyimpanan Blob gagal menyimpan file ({type(exc).__name__}).") from None
        return name

    def _open(self, name, mode="rb"):
        if "w" in mode or "a" in mode or "+" in mode:
            raise ValueError("Penyimpanan Blob hanya-baca untuk open(); gunakan save().")
        try:
            with self._klien() as klien:
                hasil = klien.get(name, access="private", use_cache=False)
        except Exception as exc:  # noqa: BLE001
            if _galat_tidak_ditemukan(exc):
                raise FileNotFoundError(name) from None
            raise OSError(f"Penyimpanan Blob gagal membaca file ({type(exc).__name__}).") from None
        return ContentFile(hasil.content, name=name)

    def delete(self, name):
        try:
            with self._klien() as klien:
                klien.delete(name)
        except Exception as exc:  # noqa: BLE001
            if _galat_tidak_ditemukan(exc):
                return  # sudah tidak ada: hasil yang diinginkan tercapai
            raise OSError(f"Penyimpanan Blob gagal menghapus file ({type(exc).__name__}).") from None

    def _head(self, name):
        try:
            with self._klien() as klien:
                return klien.head(name)
        except Exception as exc:  # noqa: BLE001
            if _galat_tidak_ditemukan(exc):
                return None
            raise OSError(f"Penyimpanan Blob gagal memeriksa file ({type(exc).__name__}).") from None

    def exists(self, name):
        return self._head(name) is not None

    def size(self, name):
        hasil = self._head(name)
        if hasil is None:
            raise FileNotFoundError(name)
        return hasil.size

    def url(self, name):
        raise NotImplementedError("Dokumen tidak memiliki URL publik; unduh lewat view yang wajib login admin.")


def buat_penyimpanan(backend):
    """Instance storage untuk `backend` ("filesystem" default, atau "blob")."""
    if backend == "blob":
        return PenyimpananBlobPrivat()
    return PenyimpananDokumenPrivat()


_penyimpanan = buat_penyimpanan(getattr(settings, "DOKUMEN_STORAGE", "filesystem"))


def penyimpanan_dokumen():
    """Callable untuk FileField(storage=...) agar migrasi tidak menyimpan path absolut.

    Satu pintu untuk seluruh aplikasi: filesystem (localhost, default) atau Vercel Blob private (DOKUMEN_STORAGE=blob).
    """
    return _penyimpanan


def nama_file_internal(subfolder, ekstensi):
    """Nama file di storage: <subfolder>/<uuid>.<ekstensi>.

    Nama file dari user TIDAK PERNAH dipakai sebagai nama file di disk (hanya
    disimpan sebagai metadata tampilan), sehingga path traversal maupun nama
    berbahaya tidak mungkin terbawa ke storage. Ekstensi berasal dari tipe file
    hasil deteksi isi, bukan dari nama file.
    """
    return f"{subfolder}/{uuid.uuid4().hex}.{ekstensi}"
