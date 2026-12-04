#!/usr/bin/env bash
# Backup PostgreSQL aplikasi PLKK: pg_dump format custom + SHA-256 + jumlah baris + uji baca (pg_restore --list).
#
# - Hanya MEMBACA database. Menulis hanya berkas baru di folder backup; TIDAK menimpa dan TIDAK PERNAH menghapus backup
#   (pemangkasan backup lama dilakukan manual dan sadar; lihat docs/DEPLOY-VPS.md, bagian Backup).
# - Koneksi lewat variabel libpq standar (PGHOST, PGPORT, PGUSER, ...). JANGAN menaruh password di argumen/skrip;
#   dengan peer auth lewat unix socket (jalankan sebagai user OS 'plkk') tidak ada password sama sekali.
# - Isi backup berisi data kredensial: berkas dibuat mode 0600. Simpan salinan DI LUAR server ini (docs/DEPLOY-VPS.md).
#
# Variabel: PLKK_DB_NAME (plkk_kredensial)  PLKK_BACKUP_DIR (/var/backups/plkk/pg)
#           PG_DUMP / PG_RESTORE / PSQL (path biner bila tidak ada di PATH)
set -euo pipefail
umask 077

DB_NAME="${PLKK_DB_NAME:-plkk_kredensial}"
TUJUAN="${PLKK_BACKUP_DIR:-/var/backups/plkk/pg}"
PG_DUMP="${PG_DUMP:-pg_dump}"
PG_RESTORE="${PG_RESTORE:-pg_restore}"
PSQL="${PSQL:-psql}"
SQL_BARIS="$(cd "$(dirname "${BASH_SOURCE[0]}")/../sql" && pwd)/jumlah-baris.sql"

[[ "$DB_NAME" =~ ^[A-Za-z0-9_]+$ ]] || { echo "PLKK_DB_NAME tidak valid." >&2; exit 2; }
mkdir -p "$TUJUAN"
[ -w "$TUJUAN" ] || { echo "Folder backup tidak dapat ditulis: $TUJUAN" >&2; exit 2; }

stempel="$(date +%Y%m%d-%H%M%S)"
berkas="$TUJUAN/${DB_NAME}-${stempel}.dump"
[ ! -e "$berkas" ] || { echo "Berkas backup sudah ada (tidak akan ditimpa): $berkas" >&2; exit 1; }

# 1) Dump ke berkas sementara; hanya diberi nama final bila lengkap dan terbaca.
"$PG_DUMP" --format=custom --no-owner --no-privileges --dbname="$DB_NAME" --file="$berkas.partial"
"$PG_RESTORE" --list "$berkas.partial" >/dev/null   # gagal bila dump rusak/terpotong (set -e menghentikan skrip)
mv -n "$berkas.partial" "$berkas"

# 2) Checksum (relatif terhadap folder, agar sha256sum -c bisa dijalankan di folder itu) dan jumlah baris saat dump.
( cd "$TUJUAN" && sha256sum "$(basename "$berkas")" > "$(basename "$berkas").sha256" )
"$PSQL" -X -A -t -q -v ON_ERROR_STOP=1 --dbname="$DB_NAME" -f "$SQL_BARIS" > "$berkas.baris.txt.partial"
# Hitungan kosong = pemeriksaan integritas tidak berjalan; jangan pernah dianggap "sama" (gagal-tertutup).
[ -s "$berkas.baris.txt.partial" ] || { echo "Jumlah baris tidak dapat dihitung (hasil kosong). Backup TIDAK dianggap lengkap." >&2; exit 1; }
mv -n "$berkas.baris.txt.partial" "$berkas.baris.txt"
chmod 600 "$berkas" "$berkas.sha256" "$berkas.baris.txt"

echo "BACKUP OK: $berkas ($(stat -c %s "$berkas") byte)"
echo "  sha256 : $(cut -d' ' -f1 "$berkas.sha256")"
echo "  tabel  : $(wc -l < "$berkas.baris.txt")"
