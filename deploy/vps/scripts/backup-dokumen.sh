#!/usr/bin/env bash
# Backup folder dokumen PLKK (DJANGO_MEDIA_ROOT) sebagai arsip tar.gz + manifest SHA-256 per berkas + checksum arsip.
#
# - Hanya MEMBACA folder dokumen. Menulis hanya berkas BARU di folder backup; TIDAK menimpa, TIDAK PERNAH menghapus.
# - Jalankan SETELAH backup-postgres.sh (plkk-backup.service melakukannya berurutan): unggahan menulis berkas lebih dulu
#   baru barisnya, jadi setiap berkas yang dirujuk dump database sudah ada saat arsip ini dibuat. Pengecualian: draft yang
#   dihapus di antara kedua langkah; untuk migrasi/cutover aplikasi dihentikan dulu sehingga keduanya konsisten.
# - Isi arsip = dokumen kredensial: mode 0600. Simpan salinan DI LUAR server ini (docs/DEPLOY-VPS.md, bagian Backup).
# - Verifikasi hasil restore: python manage.py salin_blob_ke_filesystem --mode verifikasi --tujuan <folder hasil ekstrak>
#
# Variabel: PLKK_MEDIA_ROOT (/var/lib/plkk/storage)  PLKK_BACKUP_DIR_DOKUMEN (/var/backups/plkk/dokumen)
set -euo pipefail
umask 077

SUMBER="${PLKK_MEDIA_ROOT:-/var/lib/plkk/storage}"
TUJUAN="${PLKK_BACKUP_DIR_DOKUMEN:-/var/backups/plkk/dokumen}"

[ -d "$SUMBER" ] || { echo "Folder dokumen tidak ada: $SUMBER" >&2; exit 2; }
mkdir -p "$TUJUAN"
[ -w "$TUJUAN" ] || { echo "Folder backup tidak dapat ditulis: $TUJUAN" >&2; exit 2; }
case "$(cd "$TUJUAN" && pwd)/" in "$(cd "$SUMBER" && pwd)/"*) echo "Folder backup tidak boleh di dalam folder dokumen." >&2; exit 2;; esac

stempel="$(date +%Y%m%d-%H%M%S)"
arsip="$TUJUAN/storage-${stempel}.tar.gz"
manifest="$TUJUAN/storage-${stempel}.sha256"
for b in "$arsip" "$manifest"; do [ ! -e "$b" ] || { echo "Berkas sudah ada (tidak akan ditimpa): $b" >&2; exit 1; }; done

# 1) Manifest SHA-256 per berkas (jalur relatif; berkas sementara .tmp-* dilewati). sha256sum -c dapat dijalankan di folder hasil ekstrak.
( cd "$SUMBER" && find . -type f ! -name '.tmp-*' -print0 | sort -z | xargs -0 -r sha256sum ) > "$manifest.partial"

# 2) Arsip ke berkas sementara; diberi nama final hanya bila lengkap dan terbaca ulang.
tar --create --gzip --file="$arsip.partial" --directory="$SUMBER" --exclude='.tmp-*' .
tar --list --gzip --file="$arsip.partial" >/dev/null
mv -n "$arsip.partial" "$arsip"
mv -n "$manifest.partial" "$manifest"
( cd "$TUJUAN" && sha256sum "$(basename "$arsip")" > "$(basename "$arsip").sha256" )
chmod 600 "$arsip" "$manifest" "$arsip.sha256"

echo "BACKUP DOKUMEN OK: $arsip ($(stat -c %s "$arsip") byte, $(wc -l < "$manifest") berkas)"
echo "  manifest per berkas: $manifest"
echo "  sha256 arsip       : $(cut -d' ' -f1 "$arsip.sha256")"
